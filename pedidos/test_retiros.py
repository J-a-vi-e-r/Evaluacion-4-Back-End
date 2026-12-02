import uuid
from datetime import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Combo, ComboProducto, DetallePedido, Pedido, Producto


class RetiroTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for nombre, rol in (('caja_uno', 'Caja'), ('caja_dos', 'Caja'),
                            ('cocina', 'Cocina'), ('gerencia', 'Gerencia'), ('sin_rol', None)):
            user = get_user_model().objects.create_user(username='retiro_' + nombre)
            if rol:
                user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[nombre] = user
        cls.producto = Producto.objects.create(nombre='Sopa', categoria='plato', precio=2500)
        cls.combo = Combo.objects.create(nombre='Oferta', precio=3000)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.producto, cantidad=2)
        cls.hora_listo = timezone.make_aware(datetime(2026, 12, 1, 12, 45))

    def setUp(self):
        self.client.force_login(self.usuarios['caja_dos'])

    def crear_pedido(self, listo=True):
        pedido = services.cobrar_pedido(self.usuarios['caja_uno'], uuid.uuid4(), {
            ('producto', self.producto.pk): 2, ('combo', self.combo.pk): 1,
        })
        if listo:
            services.avanzar_pedido(self.usuarios['cocina'], pedido, Pedido.Estado.EN_COCINA)
            with patch('pedidos.services.timezone.now', return_value=self.hora_listo):
                services.avanzar_pedido(self.usuarios['cocina'], pedido, Pedido.Estado.EN_PREPARACION)
            pedido.refresh_from_db()
        return pedido

    def test_otro_cajero_retira_y_conserva_pedido_detalles_y_hora_listo(self):
        pedido = self.crear_pedido()
        original = Pedido.objects.values().get(pk=pedido.pk)
        detalles = list(pedido.detalles.values())
        url = reverse('caja_retirar_pedido', args=[pedido.pk])
        self.assertRedirects(self.client.post(url), reverse('caja_retiros'))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.RETIRADO)
        original['estado'] = Pedido.Estado.RETIRADO
        self.assertEqual(Pedido.objects.values().get(pk=pedido.pk), original)
        self.assertEqual(list(pedido.detalles.values()), detalles)
        self.assertEqual(pedido.listo_en, self.hora_listo)
        publico = Client().get(reverse('estado'))
        self.assertNotContains(publico, f'#{pedido.pk:04d}')
        self.assertFalse(publico.context['pedidos_listos'].exists())
        self.assertFalse(publico.context['pedidos_en_preparacion'].exists())
        self.client.force_login(self.usuarios['caja_uno'])
        comprobante = self.client.get(reverse('comprobante', args=[pedido.pk]))
        self.assertContains(comprobante, '$8.000')
        self.assertContains(comprobante, 'Retirado')

    def test_servicio_solo_cambia_listo_y_un_reenvio_no_modifica_nada(self):
        pedido = self.crear_pedido(listo=False)
        cajero = self.usuarios['caja_dos']
        self.assertFalse(services.retirar_pedido(cajero, pedido))
        services.avanzar_pedido(self.usuarios['cocina'], pedido, Pedido.Estado.EN_COCINA)
        self.assertFalse(services.retirar_pedido(cajero, pedido))
        listo = self.crear_pedido()
        self.assertTrue(services.retirar_pedido(cajero, listo))
        original = Pedido.objects.values().get(pk=listo.pk)
        # El objeto conserva el estado anterior, como un formulario de otra Caja.
        self.assertEqual(listo.estado, Pedido.Estado.LISTO)
        self.assertFalse(services.retirar_pedido(cajero, listo))
        url = reverse('caja_retirar_pedido', args=[listo.pk])
        self.assertRedirects(self.client.post(url), reverse('caja_retiros'))
        self.assertEqual(Pedido.objects.values().get(pk=listo.pk), original)
        self.assertEqual(Pedido.objects.count(), 2)

    def test_vista_no_retira_pedido_que_aun_no_esta_listo(self):
        pedido = self.crear_pedido(listo=False)
        url = reverse('caja_retirar_pedido', args=[pedido.pk])
        for estado in (Pedido.Estado.EN_COCINA, Pedido.Estado.EN_PREPARACION):
            Pedido.objects.filter(pk=pedido.pk).update(estado=estado)
            self.assertRedirects(self.client.post(url), reverse('caja_retiros'))
            pedido.refresh_from_db()
            self.assertEqual(pedido.estado, estado)
            self.assertIsNone(pedido.listo_en)
        self.assertEqual(self.client.post(reverse('caja_retirar_pedido', args=[999999])).status_code, 404)

    def test_retirar_requiere_caja_y_servicio_rechaza_caja_inactiva(self):
        pedido = self.crear_pedido()
        url = reverse('caja_retirar_pedido', args=[pedido.pk])
        for nombre in ('cocina', 'gerencia', 'sin_rol'):
            user = self.usuarios[nombre]
            self.client.force_login(user)
            response = self.client.post(url)
            self.assertEqual(response.status_code, 403)
            self.assertTemplateUsed(response, '403.html')
            with self.assertRaises(PermissionDenied):
                services.retirar_pedido(user, pedido)
        self.client.logout()
        self.assertRedirects(self.client.post(url), reverse('login') + '?next=' + url)
        cajero = self.usuarios['caja_dos']
        cajero.is_active = False
        with self.assertRaises(PermissionDenied):
            services.retirar_pedido(cajero, pedido)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)

    def test_retiro_exige_post_y_csrf(self):
        pedido = self.crear_pedido()
        url = reverse('caja_retirar_pedido', args=[pedido.pk])
        caja = Client(enforce_csrf_checks=True)
        caja.force_login(self.usuarios['caja_dos'])
        self.assertEqual(caja.get(url).status_code, 405)
        self.assertEqual(caja.post(url).status_code, 403)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)
        caja.get(reverse('caja_retiros'))
        self.assertRedirects(caja.post(url, {'csrfmiddlewaretoken': caja.cookies['csrftoken'].value}), reverse('caja_retiros'))

    def test_caja_lista_solo_listos_y_separa_retiros_del_formulario_de_cobro(self):
        listo = self.crear_pedido()
        self.crear_pedido(listo=False)
        response = self.client.get(reverse('caja_retiros'))
        self.assertEqual(list(response.context['pedidos_listos']), [listo])
        self.assertContains(response, 'Listos para retirar')
        self.assertContains(response, 'Marcar como retirado', count=1)
        self.assertContains(response, reverse('caja_retirar_pedido', args=[listo.pk]))
        self.assertNotContains(response, 'id="form-caja"')
        self.assertNotContains(self.client.get(reverse('inicio')), 'id="pedidos-listos-caja"')
        self.assertContains(Client().get(reverse('estado')), 'data-intervalo="5000"')
        self.client.force_login(self.usuarios['cocina'])
        self.assertNotContains(self.client.get(reverse('cocina')), 'data-intervalo="5000"')

    def test_pantalla_de_retiros_es_solo_lectura_y_exclusiva_de_caja(self):
        url = reverse('caja_retiros')
        self.assertEqual(self.client.post(url).status_code, 405)
        for nombre in ('cocina', 'gerencia', 'sin_rol'):
            self.client.force_login(self.usuarios[nombre])
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.client.get(url), reverse('login') + '?next=' + url)

    def test_cocina_no_reabre_un_pedido_retirado(self):
        pedido = self.crear_pedido()
        services.retirar_pedido(self.usuarios['caja_dos'], pedido)
        self.client.force_login(self.usuarios['cocina'])
        self.assertRedirects(self.client.post(reverse('cocina_avanzar_pedido', args=[pedido.pk]),
            {'estado_actual': Pedido.Estado.EN_PREPARACION}), reverse('inicio'))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.RETIRADO)
        self.assertEqual(pedido.listo_en, self.hora_listo)


class RetiroMigrationTests(TransactionTestCase):
    def test_migracion_conserva_pedido_listo_y_sus_detalles(self):
        anterior = [('pedidos', '0005_detallepedido_composicion')]
        nueva = [('pedidos', '0006_pedido_retirado')]
        executor = MigrationExecutor(connection)
        try:
            executor.migrate(anterior)
            anteriores = executor.loader.project_state(anterior).apps
            usuario = anteriores.get_model('auth', 'User').objects.create(username='retiro_anterior')
            hora = timezone.make_aware(datetime(2026, 12, 1, 12, 45))
            pedido = anteriores.get_model('pedidos', 'Pedido').objects.create(
                cajero=usuario, estado='listo', listo_en=hora, total=6000)
            detalle = anteriores.get_model('pedidos', 'DetallePedido').objects.create(
                pedido=pedido, nombre='Oferta anterior', cantidad=2, precio_unitario=3000,
                composicion='2 × Sopa')
            MigrationExecutor(connection).migrate(nueva)
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            actual = Pedido.objects.get(pk=pedido.pk)
            self.assertEqual((actual.estado, actual.listo_en, actual.creado_en, actual.total, actual.codigo),
                             ('listo', hora, pedido.creado_en, 6000, pedido.codigo))
            actual_detalle = DetallePedido.objects.get(pk=detalle.pk)
            self.assertEqual((actual_detalle.nombre, actual_detalle.cantidad, actual_detalle.composicion),
                             ('Oferta anterior', 2, '2 × Sopa'))
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
