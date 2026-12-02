import io
import tempfile
from pathlib import Path

from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from .models import Producto


def imagen(formato='PNG', nombre=None):
    contenido = io.BytesIO()
    Image.new('RGB', (24, 18), '#0f766e').save(contenido, formato)
    extension = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp', 'GIF': 'gif'}[formato]
    return SimpleUploadedFile(nombre or 'foto.' + extension, contenido.getvalue(), content_type='image/' + extension)


class FotosProductoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            user = get_user_model().objects.create_user(username='foto_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user

    def setUp(self):
        self.medios = tempfile.TemporaryDirectory(prefix='ai-paso-fotos-test-')
        self.addCleanup(self.medios.cleanup)
        override = self.settings(MEDIA_ROOT=self.medios.name)
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(self.usuarios['Gerencia'])

    def datos(self, **cambios):
        return {'nombre': 'Plato con foto', 'categoria': 'plato', 'precio': '2500', 'disponible': 'on', **cambios}

    def crear(self, foto=None):
        respuesta = self.client.post(reverse('producto_crear'), self.datos(**({'foto': foto} if foto else {})))
        self.assertRedirects(respuesta, reverse('gerencia') + '#productos')
        return Producto.objects.latest('pk')

    def editar(self, producto, **cambios):
        return self.client.post(reverse('producto_editar', args=[producto.pk]), self.datos(**cambios))

    def test_crear_sin_foto_y_menu_con_espacio_neutro(self):
        producto = self.crear()
        self.assertFalse(producto.foto)
        self.assertContains(Client().get(reverse('menu')), 'Sin foto')

    def test_subir_formatos_validos_y_mostrarlos_en_el_menu(self):
        for formato in ('JPEG', 'PNG', 'WEBP'):
            with self.subTest(formato=formato):
                producto = self.crear(imagen(formato))
                self.assertTrue(producto.foto.storage.exists(producto.foto.name))
                with producto.foto.open('rb') as archivo:
                    with Image.open(archivo) as foto:
                        self.assertEqual(foto.format, formato)
                        foto.load()
                self.assertContains(Client().get(reverse('menu')), producto.foto.url)

    def test_conservar_reemplazar_y_quitar_foto(self):
        producto = self.crear(imagen())
        anterior = producto.foto.name
        self.assertEqual(self.editar(producto, nombre='Nombre editado').status_code, 302)
        producto.refresh_from_db()
        self.assertEqual(producto.foto.name, anterior)
        self.assertEqual(self.editar(producto, foto=imagen('WEBP')).status_code, 302)
        producto.refresh_from_db()
        self.assertNotEqual(producto.foto.name, anterior)
        self.assertTrue(producto.foto.name.endswith('.webp'))
        self.assertEqual(self.editar(producto, **{'foto-clear': 'on'}).status_code, 302)
        producto.refresh_from_db()
        self.assertFalse(producto.foto)
        self.assertContains(Client().get(reverse('menu')), 'Sin foto')

    def test_formato_real_invalido_y_archivo_ilegible_no_se_guardan(self):
        for archivo in (imagen('GIF', 'falsa.jpg'), SimpleUploadedFile('falsa.png', b'no es imagen', content_type='image/png'),
                        SimpleUploadedFile('rota.jpg', imagen('JPEG').read()[:-20], content_type='image/jpeg')):
            with self.subTest(nombre=archivo.name):
                respuesta = self.client.post(reverse('producto_crear'), self.datos(foto=archivo))
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn('foto', respuesta.context['form'].errors)
                self.assertFalse(Producto.objects.exists())
                self.assertEqual(list(Path(self.medios.name).rglob('*')), [])

    def test_limite_de_cinco_mb_y_un_byte_mas(self):
        contenido = imagen('JPEG').read()
        limite = 5 * 1024 * 1024
        valido = SimpleUploadedFile('limite.jpg', contenido + b'\0' * (limite - len(contenido)), content_type='image/jpeg')
        self.crear(valido)
        invalido = SimpleUploadedFile('grande.jpg', contenido + b'\0' * (limite + 1 - len(contenido)), content_type='image/jpeg')
        respuesta = self.client.post(reverse('producto_crear'), self.datos(foto=invalido))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('foto', respuesta.context['form'].errors)
        self.assertContains(respuesta, '5 MB')
        self.assertEqual(Producto.objects.count(), 1)

    def test_error_de_imagen_conserva_foto_anterior_y_datos_guardados(self):
        producto = self.crear(imagen())
        nombre, url = producto.foto.name, producto.foto.url
        with producto.foto.open('rb') as archivo:
            contenido = archivo.read()
        respuesta = self.editar(producto, nombre='Borrador', foto=imagen('GIF', 'falsa.png'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('foto', respuesta.context['form'].errors)
        self.assertContains(respuesta, 'Borrador')
        self.assertContains(respuesta, url)
        producto.refresh_from_db()
        self.assertEqual((producto.nombre, producto.foto.name), ('Plato con foto', nombre))
        with producto.foto.open('rb') as archivo:
            self.assertEqual(archivo.read(), contenido)

    def test_otro_error_no_reemplaza_ni_quita_la_foto(self):
        producto = self.crear(imagen())
        nombre = producto.foto.name
        archivos = sorted(str(p) for p in Path(self.medios.name).rglob('*'))
        for cambios in ({'foto': imagen('JPEG')}, {'foto-clear': 'on'}):
            respuesta = self.editar(producto, precio='0', **cambios)
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn('precio', respuesta.context['form'].errors)
            producto.refresh_from_db()
            self.assertEqual(producto.foto.name, nombre)
            self.assertEqual(sorted(str(p) for p in Path(self.medios.name).rglob('*')), archivos)

    def test_no_se_puede_quitar_y_subir_a_la_vez(self):
        producto = self.crear(imagen())
        anterior = producto.foto.name
        respuesta = self.editar(producto, foto=imagen('JPEG'), **{'foto-clear': 'on'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('foto', respuesta.context['form'].errors)
        producto.refresh_from_db()
        self.assertEqual(producto.foto.name, anterior)

    def test_api_json_sigue_creando_productos_sin_foto(self):
        respuesta = self.client.post(reverse('api_productos'), {
            'nombre': 'Desde JSON', 'categoria': 'bebida', 'precio': 1500, 'disponible': True,
        }, content_type='application/json')
        self.assertEqual(respuesta.status_code, 201)
        self.assertFalse(Producto.objects.get(pk=respuesta.json()['id']).foto)
        self.assertEqual(set(respuesta.json()), {'id', 'nombre', 'categoria', 'precio', 'disponible'})

    def test_permisos_y_csrf_para_subir_foto(self):
        for rol in ('Caja', 'Cocina'):
            self.client.force_login(self.usuarios[rol])
            self.assertEqual(self.client.post(reverse('producto_crear'), self.datos(foto=imagen())).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('producto_crear'), self.datos(foto=imagen())).status_code, 302)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuarios['Gerencia'])
        self.assertEqual(cliente.post(reverse('producto_crear'), self.datos(foto=imagen())).status_code, 403)
        self.assertFalse(Producto.objects.exists())


class FotoProductoMigracionTests(TransactionTestCase):
    def test_producto_del_esquema_anterior_migra_sin_foto(self):
        anterior = [('pedidos', '0009_preparacion_demo')]
        try:
            executor = MigrationExecutor(connection)
            executor.migrate(anterior)
            apps = executor.loader.project_state(anterior).apps
            producto = apps.get_model('pedidos', 'Producto').objects.create(nombre='Producto anterior', categoria='plato', precio=1800)
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            actual = Producto.objects.get(pk=producto.pk)
            self.assertEqual((actual.nombre, actual.precio, actual.foto.name), ('Producto anterior', 1800, ''))
            self.assertContains(Client().get(reverse('menu')), 'Producto anterior')
            self.assertContains(Client().get(reverse('menu')), 'Sin foto')
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
