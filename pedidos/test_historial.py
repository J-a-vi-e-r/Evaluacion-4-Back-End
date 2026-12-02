import uuid
from datetime import datetime, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import DetallePedido, HistorialPedido, Pedido, Producto
from .services import avanzar_pedido, cobrar_pedido, retirar_pedido


class HistorialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for nombre, rol in (('caja_uno', 'Caja'), ('caja_dos', 'Caja'), ('cocina_uno', 'Cocina'),
                            ('cocina_dos', 'Cocina'), ('gerencia', 'Gerencia'), ('sin_rol', None)):
            user = get_user_model().objects.create_user(username='historial_' + nombre)
            if rol:
                user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[nombre] = user
        cls.producto = Producto.objects.create(nombre='Completo', categoria='plato', precio=2000)

    def cobrar(self, codigo=None):
        return cobrar_pedido(self.usuarios['caja_uno'], codigo or uuid.uuid4(), {('producto', self.producto.pk): 2})

    def listo(self):
        pedido = self.cobrar()
        avanzar_pedido(self.usuarios['cocina_uno'], pedido, Pedido.Estado.EN_COCINA)
        avanzar_pedido(self.usuarios['cocina_dos'], pedido, Pedido.Estado.EN_PREPARACION)
        return pedido

    def test_recorrido_por_vistas_registra_actor_operacion_estados_y_hora(self):
        self.client.force_login(self.usuarios['caja_uno'])
        respuesta = self.client.post(reverse('inicio'), {
            'codigo': str(uuid.uuid4()), f'producto_{self.producto.pk}': '2'})
        pedido = Pedido.objects.get()
        self.assertRedirects(respuesta, reverse('comprobante', args=[pedido.pk]))
        for nombre, estado in (('cocina_uno', Pedido.Estado.EN_COCINA),
                               ('cocina_dos', Pedido.Estado.EN_PREPARACION)):
            self.client.force_login(self.usuarios[nombre])
            self.assertRedirects(self.client.post(reverse('cocina_avanzar_pedido', args=[pedido.pk]),
                {'estado_actual': estado}), reverse('inicio'))
        self.client.force_login(self.usuarios['caja_dos'])
        self.assertRedirects(self.client.post(reverse('caja_retirar_pedido', args=[pedido.pk])), reverse('caja_retiros'))
        registros = list(HistorialPedido.objects.order_by('pk'))
        self.assertEqual([r.pedido_id for r in registros], [pedido.pk] * 4)
        self.assertEqual([r.usuario_id for r in registros], [self.usuarios[n].pk for n in
            ('caja_uno', 'cocina_uno', 'cocina_dos', 'caja_dos')])
        self.assertEqual([r.operacion for r in registros], ['cobro', 'avance', 'avance', 'retiro'])
        self.assertEqual([(r.estado_anterior, r.estado_nuevo) for r in registros], [
            ('', 'en_cocina'), ('en_cocina', 'en_preparacion'),
            ('en_preparacion', 'listo'), ('listo', 'retirado')])
        self.assertTrue(all(timezone.is_aware(r.creado_en) for r in registros))
        self.assertEqual([r.creado_en for r in registros], sorted(r.creado_en for r in registros))

    def test_reenvios_y_formulario_desactualizado_no_duplican_historial(self):
        codigo = uuid.uuid4()
        pedido = self.cobrar(codigo)
        original = HistorialPedido.objects.values().get()
        self.assertEqual(self.cobrar(codigo).pk, pedido.pk)
        self.assertEqual(HistorialPedido.objects.values().get(), original)
        self.assertFalse(retirar_pedido(self.usuarios['caja_dos'], pedido))
        self.assertTrue(avanzar_pedido(self.usuarios['cocina_uno'], pedido, Pedido.Estado.EN_COCINA))
        self.assertFalse(avanzar_pedido(self.usuarios['cocina_dos'], pedido, Pedido.Estado.EN_COCINA))
        self.assertTrue(avanzar_pedido(self.usuarios['cocina_dos'], pedido, Pedido.Estado.EN_PREPARACION))
        self.assertFalse(avanzar_pedido(self.usuarios['cocina_uno'], pedido, Pedido.Estado.EN_PREPARACION))
        self.assertTrue(retirar_pedido(self.usuarios['caja_dos'], pedido))
        antes = list(HistorialPedido.objects.values())
        self.assertFalse(retirar_pedido(self.usuarios['caja_uno'], pedido))
        self.assertEqual(list(HistorialPedido.objects.values()), antes)
        self.assertEqual(len(antes), 4)

    def test_operaciones_invalidas_o_sin_permiso_no_dejan_entradas(self):
        pedido = self.cobrar()
        with self.assertRaises(ValidationError):
            cobrar_pedido(self.usuarios['caja_uno'], uuid.uuid4(), {('producto', self.producto.pk): 100})
        with self.assertRaises(ValidationError):
            avanzar_pedido(self.usuarios['cocina_uno'], pedido, 'retirado')
        self.assertFalse(avanzar_pedido(self.usuarios['cocina_uno'], pedido, Pedido.Estado.EN_PREPARACION))
        for nombre in ('gerencia', 'sin_rol'):
            with self.assertRaises(ValidationError):
                cobrar_pedido(self.usuarios[nombre], uuid.uuid4(), {('producto', self.producto.pk): 1})
            with self.assertRaises(PermissionDenied):
                avanzar_pedido(self.usuarios[nombre], pedido, Pedido.Estado.EN_COCINA)
            with self.assertRaises(PermissionDenied):
                retirar_pedido(self.usuarios[nombre], pedido)
        self.assertEqual(HistorialPedido.objects.count(), 1)
        self.assertEqual(Pedido.objects.count(), 1)

    def test_fallo_al_registrar_cobro_revierte_pedido_y_detalles(self):
        for error in (DatabaseError, IntegrityError):
            with self.subTest(error=error.__name__), patch('pedidos.services.HistorialPedido.objects.create',
                    side_effect=error('Fallo de escritura')):
                with self.assertRaises(error):
                    self.cobrar()
            self.assertFalse(Pedido.objects.exists())
            self.assertFalse(DetallePedido.objects.exists())
            self.assertFalse(HistorialPedido.objects.exists())

    def test_fallo_al_registrar_avance_revierte_estado_y_hora_listo(self):
        pedido = self.cobrar()
        avanzar_pedido(self.usuarios['cocina_uno'], pedido, Pedido.Estado.EN_COCINA)
        original = Pedido.objects.values().get()
        with patch('pedidos.services.HistorialPedido.objects.create', side_effect=DatabaseError('Fallo')):
            with self.assertRaises(DatabaseError):
                avanzar_pedido(self.usuarios['cocina_dos'], pedido, Pedido.Estado.EN_PREPARACION)
        self.assertEqual(Pedido.objects.values().get(), original)
        self.assertEqual(HistorialPedido.objects.count(), 2)

    def test_fallo_al_registrar_retiro_conserva_listo_y_su_hora(self):
        pedido = self.listo()
        original = Pedido.objects.values().get()
        with patch('pedidos.services.HistorialPedido.objects.create', side_effect=DatabaseError('Fallo')):
            with self.assertRaises(DatabaseError):
                retirar_pedido(self.usuarios['caja_dos'], pedido)
        self.assertEqual(Pedido.objects.values().get(), original)
        self.assertEqual(HistorialPedido.objects.count(), 3)

    def test_listado_reciente_primero_con_transiciones_escape_y_hora_chilena(self):
        instante = datetime(2026, 12, 2, 2, 30, tzinfo=datetime_timezone.utc)
        with patch('django.utils.timezone.now', return_value=instante):
            pedido = self.listo()
            retirar_pedido(self.usuarios['caja_dos'], pedido)
        self.usuarios['caja_dos'].username = '<b>Caja</b>'
        self.usuarios['caja_dos'].save(update_fields=['username'])
        self.client.force_login(self.usuarios['gerencia'])
        with timezone.override('UTC'):
            respuesta = self.client.get(reverse('historial'))
        self.assertContains(respuesta, f'#{pedido.pk:04d}')
        self.assertContains(respuesta, 'En preparación → Listo para retirar')
        self.assertContains(respuesta, 'Listo para retirar → Retirado')
        self.assertContains(respuesta, '&lt;b&gt;Caja&lt;/b&gt;')
        self.assertNotContains(respuesta, '<b>Caja</b>')
        self.assertContains(respuesta, '01/12/2026 23:30')
        self.assertEqual([r.pk for r in respuesta.context['operaciones']],
                         list(reversed(list(HistorialPedido.objects.order_by('pk').values_list('pk', flat=True)))))

    def test_historial_vacio_y_navegacion_de_gerencia(self):
        self.client.force_login(self.usuarios['gerencia'])
        respuesta = self.client.get(reverse('historial'))
        self.assertContains(respuesta, 'Todavía no hay operaciones registradas.')
        self.assertContains(respuesta, 'href="' + reverse('historial') + '" aria-current="page">Historial</a>')
        self.assertContains(self.client.get(reverse('inicio')), 'href="' + reverse('historial') + '"')

    def test_solo_gerencia_puede_consultar_y_no_acepta_post(self):
        url = reverse('historial')
        self.client.force_login(self.usuarios['gerencia'])
        self.assertEqual(self.client.post(url).status_code, 405)
        for nombre in ('caja_uno', 'cocina_uno', 'sin_rol'):
            self.client.force_login(self.usuarios[nombre])
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, 403)
            self.assertTemplateUsed(respuesta, '403.html')
            self.assertNotContains(self.client.get(reverse('inicio'), follow=True), 'href="' + url + '"')
        self.client.logout()
        self.assertRedirects(self.client.get(url), reverse('login') + '?next=' + url)


class HistorialMigrationTests(TransactionTestCase):
    def test_migracion_no_inventa_operaciones_y_pedido_anterior_sigue_funcionando(self):
        anterior = [('pedidos', '0007_pedido_observaciones')]
        executor = MigrationExecutor(connection)
        try:
            executor.migrate(anterior)
            apps = executor.loader.project_state(anterior).apps
            usuario = apps.get_model('auth', 'User').objects.create(username='historial_anterior')
            pedido = apps.get_model('pedidos', 'Pedido').objects.create(cajero=usuario, total=4000,
                estado='listo', observaciones='Nota anterior', listo_en=timezone.now())
            original = apps.get_model('pedidos', 'Pedido').objects.values().get(pk=pedido.pk)
            detalle = apps.get_model('pedidos', 'DetallePedido').objects.create(pedido=pedido,
                nombre='Oferta anterior', cantidad=2, precio_unitario=2000, composicion='2 sopas')
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            self.assertEqual(Pedido.objects.values().get(pk=pedido.pk), original)
            self.assertEqual(DetallePedido.objects.get(pk=detalle.pk).composicion, '2 sopas')
            self.assertFalse(HistorialPedido.objects.exists())
            cajero = get_user_model().objects.get(pk=usuario.pk)
            cajero.groups.add(Group.objects.get_or_create(name='Caja')[0])
            self.assertTrue(retirar_pedido(cajero, Pedido.objects.get(pk=pedido.pk)))
            registro = HistorialPedido.objects.get()
            self.assertEqual((registro.pedido_id, registro.usuario_id, registro.operacion),
                             (pedido.pk, usuario.pk, 'retiro'))
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
