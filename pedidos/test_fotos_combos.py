import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from .models import Combo, ComboProducto, DetallePedido, Pedido, Producto
from .test_fotos import imagen


class FotosComboTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            user = get_user_model().objects.create_user(username='foto_combo_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user
        cls.producto = Producto.objects.create(nombre='Completo', categoria='plato', precio=2000)

    def setUp(self):
        self.medios = tempfile.TemporaryDirectory(prefix='ai-paso-combos-test-')
        self.addCleanup(self.medios.cleanup)
        override = self.settings(MEDIA_ROOT=self.medios.name)
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(self.usuarios['Gerencia'])

    def datos(self, combo=None, **cambios):
        datos = {
            'nombre': 'Dos completos', 'precio': '3000', 'disponible': 'on',
            'productos-TOTAL_FORMS': '1', 'productos-INITIAL_FORMS': '1' if combo else '0',
            'productos-0-producto': str(self.producto.pk), 'productos-0-cantidad': '2',
        }
        if combo:
            datos['productos-0-id'] = str(combo.detalles.get().pk)
        return {**datos, **cambios}

    def crear(self, **cambios):
        respuesta = self.client.post(reverse('combo_crear'), self.datos(**cambios))
        self.assertRedirects(respuesta, reverse('gerencia') + '#combos')
        return Combo.objects.latest('pk')

    def editar(self, combo, **cambios):
        return self.client.post(reverse('combo_editar', args=[combo.pk]), self.datos(combo, **cambios))

    def test_crear_sin_foto_conserva_precio_componentes_y_menu_publico(self):
        combo = self.crear()
        self.assertFalse(combo.foto)
        self.assertEqual(combo.precio, 3000)
        self.assertEqual(combo.detalles.get().cantidad, 2)
        menu = Client().get(reverse('menu'))
        for texto in ('Dos completos', '$3.000', '2 × Completo', 'Sin foto'):
            self.assertContains(menu, texto)

    def test_crear_fotos_validas_y_menu_con_el_mismo_encuadre(self):
        for formato in ('JPEG', 'PNG', 'WEBP'):
            with self.subTest(formato=formato):
                combo = self.crear(foto=imagen(formato))
                self.assertTrue(combo.foto.name.startswith('combos/'))
                self.assertTrue(combo.foto.storage.exists(combo.foto.name))
                self.assertContains(Client().get(reverse('menu')), combo.foto.url)
        pagina = self.client.get(reverse('combo_editar', args=[combo.pk]))
        self.assertContains(pagina, 'multipart/form-data')
        self.assertContains(pagina, 'foto_producto.js')
        self.assertContains(pagina, 'data-foto-actual="' + combo.foto.url + '"')
        self.assertContains(pagina, 'Quitar foto')

    def test_conservar_reemplazar_y_quitar_sin_cambiar_precio_ni_componentes(self):
        combo = self.crear(foto=imagen())
        anterior = combo.foto.name
        self.assertEqual(self.editar(combo, nombre='Oferta editada').status_code, 302)
        combo.refresh_from_db()
        self.assertEqual(combo.foto.name, anterior)
        self.assertEqual(self.editar(combo, foto=imagen('WEBP')).status_code, 302)
        combo.refresh_from_db()
        self.assertNotEqual(combo.foto.name, anterior)
        self.assertTrue(combo.foto.name.endswith('.webp'))
        reemplazo = combo.foto.name
        self.assertEqual(self.editar(combo, **{'foto-clear': 'on'}).status_code, 302)
        combo.refresh_from_db()
        self.assertFalse(combo.foto)
        self.assertTrue(combo.foto.storage.exists(anterior))
        self.assertTrue(combo.foto.storage.exists(reemplazo))
        self.assertEqual((combo.precio, combo.detalles.get().cantidad), (3000, 2))

    def test_error_de_imagen_conserva_foto_anterior_y_borrador(self):
        combo = self.crear(foto=imagen())
        anterior = combo.foto.name
        for archivo in (imagen('GIF', 'falsa.jpg'), SimpleUploadedFile('falsa.png', b'no es imagen'),
                        SimpleUploadedFile('rota.jpg', imagen('JPEG').read()[:-20])):
            with self.subTest(nombre=archivo.name):
                respuesta = self.editar(combo, nombre='Borrador', foto=archivo)
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn('foto', respuesta.context['form'].errors)
                self.assertContains(respuesta, 'Borrador')
                self.assertContains(respuesta, combo.foto.url)
                combo.refresh_from_db()
                self.assertEqual((combo.nombre, combo.foto.name), ('Dos completos', anterior))

    def test_limite_de_cinco_mb_y_un_byte_mas(self):
        contenido = imagen('JPEG').read()
        limite = 5 * 1024 * 1024
        self.crear(foto=SimpleUploadedFile('limite.jpg', contenido + b'\0' * (limite - len(contenido))))
        respuesta = self.client.post(reverse('combo_crear'), self.datos(
            foto=SimpleUploadedFile('grande.jpg', contenido + b'\0' * (limite + 1 - len(contenido)))))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('foto', respuesta.context['form'].errors)
        self.assertContains(respuesta, '5 MB')
        self.assertEqual(Combo.objects.count(), 1)

    def test_errores_de_precio_o_componentes_no_quitan_ni_reemplazan_foto(self):
        combo = self.crear(foto=imagen())
        anterior = combo.foto.name
        archivos = sorted(str(p) for p in Path(self.medios.name).rglob('*'))
        for datos in ({'precio': '0'}, {'productos-0-cantidad': '0'}):
            for cambio in ({'foto': imagen('JPEG')}, {'foto-clear': 'on'}):
                respuesta = self.editar(combo, **datos, **cambio)
                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, combo.foto.url)
                combo.refresh_from_db()
                self.assertEqual((combo.foto.name, combo.precio, combo.detalles.get().cantidad), (anterior, 3000, 2))
                self.assertEqual(sorted(str(p) for p in Path(self.medios.name).rglob('*')), archivos)

    def test_quitar_y_subir_juntos_es_invalido(self):
        combo = self.crear(foto=imagen())
        anterior = combo.foto.name
        respuesta = self.editar(combo, foto=imagen('JPEG'), **{'foto-clear': 'on'})
        self.assertIn('foto', respuesta.context['form'].errors)
        combo.refresh_from_db()
        self.assertEqual(combo.foto.name, anterior)

    def test_solo_gerencia_y_con_csrf_puede_subir_fotos(self):
        for rol in ('Caja', 'Cocina'):
            self.client.force_login(self.usuarios[rol])
            self.assertEqual(self.client.post(reverse('combo_crear'), self.datos(foto=imagen())).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('combo_crear'), self.datos(foto=imagen())).status_code, 302)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuarios['Gerencia'])
        self.assertEqual(cliente.post(reverse('combo_crear'), self.datos(foto=imagen())).status_code, 403)
        self.assertFalse(Combo.objects.exists())


class FotoComboMigracionTests(TransactionTestCase):
    def test_combo_anterior_con_venta_conserva_datos_y_producto_con_foto(self):
        anterior = [('pedidos', '0010_producto_foto')]
        try:
            executor = MigrationExecutor(connection)
            executor.migrate(anterior)
            apps = executor.loader.project_state(anterior).apps
            usuario = apps.get_model('auth', 'User').objects.create(username='venta_anterior')
            producto = apps.get_model('pedidos', 'Producto').objects.create(
                nombre='Completo anterior', categoria='plato', precio=2000, foto='productos/anterior.png')
            combo = apps.get_model('pedidos', 'Combo').objects.create(nombre='Combo anterior', precio=3000)
            apps.get_model('pedidos', 'ComboProducto').objects.create(combo=combo, producto=producto, cantidad=2)
            pedido = apps.get_model('pedidos', 'Pedido').objects.create(cajero=usuario, total=6000)
            detalle = apps.get_model('pedidos', 'DetallePedido').objects.create(
                pedido=pedido, combo=combo, nombre=combo.nombre, cantidad=2, precio_unitario=3000,
                composicion='2 × Completo anterior')
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            actual = Combo.objects.get(pk=combo.pk)
            self.assertEqual((actual.nombre, actual.precio, actual.foto.name), ('Combo anterior', 3000, ''))
            self.assertEqual(ComboProducto.objects.get(combo=actual).cantidad, 2)
            self.assertEqual(Producto.objects.get(pk=producto.pk).foto.name, 'productos/anterior.png')
            self.assertEqual(Pedido.objects.get(pk=pedido.pk).total, 6000)
            linea = DetallePedido.objects.get(pk=detalle.pk)
            self.assertEqual((linea.nombre, linea.cantidad, linea.precio_unitario, linea.composicion),
                             ('Combo anterior', 2, 3000, '2 × Completo anterior'))
            self.assertContains(Client().get(reverse('menu')), 'Combo anterior')
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
