import io
import getpass
import secrets
import tempfile
from datetime import datetime, timezone as datetime_timezone
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Combo, ComboProducto, DetallePedido, HistorialPedido, Pedido, PreparacionDemo, Producto
from .services import retirar_pedido


class PrepararDemoTests(TestCase):
    def setUp(self):
        self.password = secrets.token_urlsafe(24)
        self.ahora = datetime(2026, 12, 2, 15, tzinfo=datetime_timezone.utc)
        self.salida = io.StringIO()
        medios = tempfile.TemporaryDirectory(prefix='ai-paso-demo-test-')
        self.addCleanup(medios.cleanup)
        override = self.settings(MEDIA_ROOT=medios.name)
        override.enable()
        self.addCleanup(override.disable)
        self.medios = Path(medios.name)

    def preparar(self):
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass', return_value=self.password), \
                patch('django.utils.timezone.now', return_value=self.ahora):
            call_command('preparar_demo', stdout=self.salida)

    def test_crea_cuentas_roles_catalogo_y_pedidos_en_fechas_y_estados_distintos(self):
        self.preparar()
        self.assertEqual(get_user_model().objects.count(), 3)
        for nombre, rol, nombres, apellido in (('cajera', 'Caja', 'Camila', 'Vega'),
                ('cocinero', 'Cocina', 'José', 'Paredes'), ('gerente', 'Gerencia', 'David', 'Zúñiga')):
            user = get_user_model().objects.get(username=nombre)
            self.assertEqual((user.first_name, user.last_name, user.email), (nombres, apellido, ''))
            self.assertTrue(user.check_password(self.password))
            self.assertFalse(user.is_staff)
            self.assertFalse(user.is_superuser)
            self.assertEqual(list(user.groups.values_list('name', flat=True)), [rol])
        self.assertEqual(Producto.objects.count(), 4)
        self.assertEqual(Combo.objects.count(), 2)
        self.assertEqual(ComboProducto.objects.count(), 4)
        self.assertEqual(Pedido.objects.count(), 5)
        self.assertEqual(HistorialPedido.objects.count(), 14)
        self.assertEqual(DetallePedido.objects.count(), 8)
        self.assertEqual(Pedido.objects.filter(estado=Pedido.Estado.EN_COCINA).count(), 1)
        self.assertEqual(Pedido.objects.filter(estado=Pedido.Estado.EN_PREPARACION).count(), 1)
        self.assertEqual(Pedido.objects.filter(estado=Pedido.Estado.LISTO).count(), 1)
        self.assertEqual(Pedido.objects.filter(estado=Pedido.Estado.RETIRADO).count(), 2)
        self.assertEqual({timezone.localdate(p.creado_en).isoformat() for p in Pedido.objects.all()},
                         {'2026-12-02', '2026-12-01', '2026-11-29'})
        for pedido in Pedido.objects.all():
            self.assertEqual(pedido.total, sum(d.subtotal for d in pedido.detalles.all()))
        self.assertEqual(PreparacionDemo.objects.count(), 1)
        self.assertNotIn(self.password, self.salida.getvalue())

    def test_segunda_ejecucion_no_duplica_ni_restablece_cuentas_o_datos_editados(self):
        self.preparar()
        cajero = get_user_model().objects.get(username='cajera')
        cajero.first_name = 'Nombre editado'
        cajero.email = 'otro@example.invalid'
        nueva = secrets.token_urlsafe(24)
        cajero.set_password(nueva)
        cajero.save()
        Producto.objects.filter(pk=Producto.objects.first().pk).update(nombre='Producto editado', precio=9876, disponible=False)
        Combo.objects.update(nombre='Combo editado', disponible=False)
        retirar_pedido(cajero, Pedido.objects.get(estado=Pedido.Estado.LISTO))
        modelos = (get_user_model(), Producto, Combo, ComboProducto, Pedido, DetallePedido, HistorialPedido, PreparacionDemo)
        antes = [list(modelo.objects.order_by('pk').values()) for modelo in modelos]
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
            call_command('preparar_demo', stdout=self.salida)
        preguntar.assert_not_called()
        self.assertEqual([list(modelo.objects.order_by('pk').values()) for modelo in modelos], antes)
        cajero.refresh_from_db()
        self.assertTrue(cajero.check_password(nueva))

    def test_cuenta_ajena_con_nombre_demo_es_conflicto_sin_modificaciones(self):
        user = get_user_model().objects.create_user(username='cajera', password=self.password,
            email='cajera@example.invalid', first_name='Demo')
        user.groups.add(Group.objects.get(name='Caja'))
        antes = get_user_model().objects.values().get()
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
            with self.assertRaisesMessage(CommandError, 'cajera'):
                call_command('preparar_demo', stdout=self.salida)
        preguntar.assert_not_called()
        self.assertEqual(get_user_model().objects.values().get(), antes)
        self.assertFalse(PreparacionDemo.objects.exists())
        self.assertFalse(Producto.objects.exists())

    def test_no_modifica_cuentas_o_productos_ajenos_existentes(self):
        user = get_user_model().objects.create_user(username='cuenta_local', password=self.password)
        producto = Producto.objects.create(nombre='Plato local', categoria='plato', precio=7000)
        antes_user = get_user_model().objects.values().get(pk=user.pk)
        antes_producto = Producto.objects.values().get(pk=producto.pk)
        self.preparar()
        self.assertEqual(get_user_model().objects.values().get(pk=user.pk), antes_user)
        self.assertEqual(Producto.objects.values().get(pk=producto.pk), antes_producto)

    def test_catalogo_con_nombre_reservado_no_se_sobrescribe(self):
        producto = Producto.objects.create(nombre='Completo', categoria='plato', precio=7777)
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass'):
            with self.assertRaises(CommandError):
                call_command('preparar_demo', stdout=self.salida)
        self.assertEqual(Producto.objects.get(pk=producto.pk).precio, 7777)
        self.assertFalse(get_user_model().objects.exists())

    def test_conflicto_de_identidad_en_repeticion_no_adopta_usuario_ajeno(self):
        self.preparar()
        user = get_user_model().objects.get(username='gerente')
        user.username = 'gerencia_renombrada'
        user.save(update_fields=['username'])
        ajeno = get_user_model().objects.create_user(username='gerente', password=self.password)
        with self.assertRaisesMessage(CommandError, 'gerente'):
            call_command('preparar_demo', stdout=self.salida)
        self.assertFalse(ajeno.groups.exists())
        self.assertEqual(Pedido.objects.count(), 5)

    def test_contrasena_no_coincidente_o_debil_no_guarda_datos(self):
        for claves in ((self.password, secrets.token_urlsafe(24)), ('x', 'x')):
            with self.subTest(claves_coinciden=claves[0] == claves[1]), \
                    patch('pedidos.management.commands.preparar_demo.getpass.getpass', side_effect=claves):
                with self.assertRaises(CommandError):
                    call_command('preparar_demo', stdout=self.salida)
            self.assertFalse(get_user_model().objects.exists())
            self.assertFalse(Producto.objects.exists())
            self.assertFalse(PreparacionDemo.objects.exists())

    def test_no_pide_contrasena_con_eco_si_la_terminal_no_permite_ocultarla(self):
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass',
                   side_effect=getpass.GetPassWarning('Terminal sin entrada oculta')):
            with self.assertRaisesMessage(CommandError, 'ocultar la contraseña'):
                call_command('preparar_demo', stdout=self.salida)
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(PreparacionDemo.objects.exists())

    def test_fallo_de_servicio_revierte_toda_la_preparacion(self):
        with patch('pedidos.management.commands.preparar_demo.cobrar_pedido', side_effect=ValidationError('Fallo controlado')):
            with self.assertRaises(CommandError):
                self.preparar()
        for modelo in (get_user_model(), Producto, Combo, ComboProducto, Pedido, DetallePedido, HistorialPedido, PreparacionDemo):
            self.assertFalse(modelo.objects.exists())

    def test_tres_cuentas_inician_sesion_y_abren_sus_pantallas(self):
        self.preparar()
        for nombre, ruta, contenido, nombre_visible, rol in (('cajera', 'inicio', 'Confirmar pago', 'Camila Vega', 'Caja'),
                ('cocinero', 'cocina', 'Panel de cocina', 'José Paredes', 'Cocina'),
                ('gerente', 'inicio', 'Total cobrado', 'David Zúñiga', 'Gerencia')):
            self.client.logout()
            respuesta = self.client.post(reverse('login'), {'username': nombre, 'password': self.password})
            self.assertEqual(respuesta.status_code, 302)
            with patch('django.utils.timezone.now', return_value=self.ahora):
                self.assertContains(self.client.get(reverse(ruta)), contenido)
            perfil = self.client.get(reverse('perfil'))
            self.assertContains(perfil, nombre_visible)
            self.assertContains(perfil, rol)
            self.assertContains(perfil, 'Sin completar')
        with patch('django.utils.timezone.now', return_value=self.ahora):
            gerencia = self.client.get(reverse('inicio'))
        self.assertEqual(gerencia.context['total_cobrado'], 33840)
        self.assertEqual(gerencia.context['pedidos_cobrados'], 3)
        self.assertContains(self.client.get(reverse('historial')), 'cocinero')

    def test_carga_seis_fotos_y_repetir_no_duplica_archivos_ni_reemplaza_fotos(self):
        self.preparar()
        articulos = [*Producto.objects.all(), *Combo.objects.all()]
        self.assertEqual(len(articulos), 6)
        for articulo in articulos:
            self.assertTrue(articulo.foto)
            self.assertTrue(articulo.foto.storage.exists(articulo.foto.name))
        producto = Producto.objects.get(nombre='Completo')
        foto_propietario = 'productos/foto-elegida.png'
        (self.medios / foto_propietario).write_bytes(b'foto existente del propietario')
        Producto.objects.filter(pk=producto.pk).update(foto=foto_propietario)
        antes = {str(p.relative_to(self.medios)): p.read_bytes() for p in self.medios.rglob('*') if p.is_file()}
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
            call_command('preparar_demo', stdout=self.salida)
        preguntar.assert_not_called()
        producto.refresh_from_db()
        self.assertEqual(producto.foto.name, foto_propietario)
        self.assertEqual({str(p.relative_to(self.medios)): p.read_bytes() for p in self.medios.rglob('*') if p.is_file()}, antes)

    def test_si_faltan_recursos_informa_las_fotos_y_conserva_catalogo_sin_imagen(self):
        errores = io.StringIO()
        with tempfile.TemporaryDirectory() as vacio, \
                patch('pedidos.management.commands.preparar_demo.FOTOS_DIR', Path(vacio)), \
                patch('pedidos.management.commands.preparar_demo.getpass.getpass', return_value=self.password):
            call_command('preparar_demo', stdout=self.salida, stderr=errores)
        self.assertEqual(errores.getvalue().count('Falta la foto de demo'), 6)
        self.assertFalse(any(articulo.foto for articulo in [*Producto.objects.all(), *Combo.objects.all()]))
        self.assertEqual(Pedido.objects.count(), 5)
        self.assertContains(self.client.get(reverse('menu')), 'Sin foto', count=6)

    def cuentas_anteriores(self):
        self.preparar()
        referencias = {}
        for nuevo, anterior, rol in (('cajera', 'demo_caja', 'Caja'), ('cocinero', 'demo_cocina', 'Cocina'),
                                     ('gerente', 'demo_gerencia', 'Gerencia')):
            user = get_user_model().objects.get(username=nuevo)
            user.username, user.first_name, user.last_name = anterior, 'Demo', rol
            user.email = anterior + '@example.invalid'
            user.save(update_fields=['username', 'first_name', 'last_name', 'email'])
            referencias[anterior] = user.pk
        registro = PreparacionDemo.objects.get()
        registro.usuarios = referencias
        registro.save(update_fields=['usuarios'])
        return referencias

    def test_reutiliza_cuentas_anteriores_confirmadas_sin_cambiar_clave_pedidos_o_historial(self):
        referencias = self.cuentas_anteriores()
        modelos = (Producto, Combo, ComboProducto, Pedido, DetallePedido, HistorialPedido)
        antes = [list(m.objects.order_by('pk').values()) for m in modelos]
        hashes = dict(get_user_model().objects.values_list('pk', 'password'))
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
            call_command('preparar_demo', stdout=self.salida)
        preguntar.assert_not_called()
        self.assertEqual(get_user_model().objects.count(), 3)
        for nuevo, anterior, visible, rol in (('cajera', 'demo_caja', 'Camila Vega', 'Caja'),
                ('cocinero', 'demo_cocina', 'José Paredes', 'Cocina'), ('gerente', 'demo_gerencia', 'David Zúñiga', 'Gerencia')):
            user = get_user_model().objects.get(username=nuevo)
            self.assertEqual(user.pk, referencias[anterior])
            self.assertEqual(user.password, hashes[user.pk])
            self.assertEqual((user.get_full_name(), user.email), (visible, ''))
            self.assertEqual(list(user.groups.values_list('name', flat=True)), [rol])
            self.assertTrue(self.client.login(username=nuevo, password=self.password))
            self.assertContains(self.client.get(reverse('perfil')), visible)
            self.client.logout()
            self.assertFalse(get_user_model().objects.filter(username=anterior).exists())
        self.assertEqual([list(m.objects.order_by('pk').values()) for m in modelos], antes)
        self.assertEqual(set(PreparacionDemo.objects.get().usuarios), {'cajera', 'cocinero', 'gerente'})
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
            call_command('preparar_demo', stdout=self.salida)
        preguntar.assert_not_called()
        self.assertEqual(get_user_model().objects.count(), 3)

    def test_conflicto_con_nuevo_nombre_no_renombra_ninguna_cuenta_anterior(self):
        self.cuentas_anteriores()
        get_user_model().objects.create_user(username='gerente', password=secrets.token_urlsafe(24))
        modelos = (get_user_model(), PreparacionDemo, Pedido, HistorialPedido)
        antes = [list(m.objects.order_by('pk').values()) for m in modelos]
        with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
            with self.assertRaisesMessage(CommandError, 'gerente'):
                call_command('preparar_demo', stdout=self.salida)
        preguntar.assert_not_called()
        self.assertEqual([list(m.objects.order_by('pk').values()) for m in modelos], antes)

    def test_cuenta_anterior_sin_registro_de_origen_no_se_adopta(self):
        user = get_user_model().objects.create_user(username='demo_cocina', password=self.password)
        user.groups.add(Group.objects.get(name='Cocina'))
        antes = get_user_model().objects.values().get()
        with self.assertRaisesMessage(CommandError, 'demo_cocina'):
            call_command('preparar_demo', stdout=self.salida)
        self.assertEqual(get_user_model().objects.values().get(), antes)
        self.assertFalse(PreparacionDemo.objects.exists())
        self.assertFalse(Producto.objects.exists())

    def test_id_de_cuenta_anterior_no_confirmado_impide_toda_la_actualizacion(self):
        self.cuentas_anteriores()
        registro = PreparacionDemo.objects.get()
        registro.usuarios['demo_caja'] = 999999
        registro.save(update_fields=['usuarios'])
        antes = list(get_user_model().objects.order_by('pk').values())
        with self.assertRaisesMessage(CommandError, 'demo_caja'):
            call_command('preparar_demo', stdout=self.salida)
        self.assertEqual(list(get_user_model().objects.order_by('pk').values()), antes)


class PrepararDemoMigracionesTests(TransactionTestCase):
    def test_exige_migraciones_antes_de_pedir_contrasena(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([('pedidos', '0008_historial_pedido')])
            with patch('pedidos.management.commands.preparar_demo.getpass.getpass') as preguntar:
                with self.assertRaisesMessage(CommandError, 'migrate'):
                    call_command('preparar_demo', stdout=io.StringIO())
            preguntar.assert_not_called()
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
