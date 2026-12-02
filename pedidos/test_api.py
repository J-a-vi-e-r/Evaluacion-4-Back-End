from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse

from .models import Producto


class ProductosAPITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            usuario = get_user_model().objects.create_user(username='api_' + rol.lower())
            usuario.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = usuario
        cls.usuarios['SinRol'] = get_user_model().objects.create_user(
            username='api_sin_rol', is_staff=True, is_superuser=True)
        cls.producto = Producto.objects.create(nombre='Completo italiano', categoria='plato', precio=1800)
        cls.inactivo = Producto.objects.create(nombre='Agua', categoria='bebida', precio=1000, disponible=False)

    def setUp(self):
        self.client.force_login(self.usuarios['Gerencia'])
        self.url = reverse('api_productos')

    def datos(self, **cambios):
        return {'nombre': 'Jugo de naranja', 'categoria': 'bebida', 'precio': 2500,
                'disponible': True, **cambios}

    def crear(self, datos):
        return self.client.post(self.url, datos, content_type='application/json')

    def test_get_lista_productos_del_catalogo_con_campos_explicitos(self):
        respuesta = self.client.get(self.url, HTTP_ACCEPT='application/json')
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'application/json')
        self.assertEqual(respuesta.json(), [
            {'id': self.inactivo.pk, 'nombre': 'Agua', 'categoria': 'bebida', 'precio': 1000, 'disponible': False},
            {'id': self.producto.pk, 'nombre': 'Completo italiano', 'categoria': 'plato', 'precio': 1800, 'disponible': True},
        ])
        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_post_json_crea_producto_y_aparece_en_catalogo_web(self):
        respuesta = self.crear(self.datos())
        self.assertEqual(respuesta.status_code, 201)
        producto = Producto.objects.get(nombre='Jugo de naranja')
        self.assertEqual(respuesta.json(), {'id': producto.pk, **self.datos()})
        catalogo = self.client.get(reverse('gerencia'))
        self.assertContains(catalogo, 'Jugo de naranja')
        self.assertContains(catalogo, '$2.500')
        self.assertContains(Client().get(reverse('menu')), 'Jugo de naranja')
        self.assertEqual(Producto.objects.count(), 3)

    def test_post_conserva_disponibilidad_predeterminada_y_limpia_nombre(self):
        datos = self.datos(nombre='  Jugo de naranja  ')
        del datos['disponible']
        respuesta = self.crear(datos)
        self.assertEqual(respuesta.status_code, 201)
        producto = Producto.objects.get(pk=respuesta.json()['id'])
        self.assertEqual(producto.nombre, 'Jugo de naranja')
        self.assertTrue(producto.disponible)

    def test_precio_no_positivo_o_no_entero_devuelve_400_sin_guardar(self):
        for precio in (0, -1, 12.5, 'texto', None):
            with self.subTest(precio=precio):
                respuesta = self.crear(self.datos(precio=precio))
                self.assertEqual(respuesta.status_code, 400)
                self.assertIn('precio', respuesta.json())
        self.assertEqual(Producto.objects.count(), 2)

    def test_validaciones_de_nombre_categoria_y_campos_obligatorios(self):
        casos = [self.datos(nombre=''), self.datos(nombre='   '), self.datos(nombre='x' * 151),
                 self.datos(categoria='combo'), self.datos(disponible='valor-invalido')]
        for campo in ('nombre', 'categoria', 'precio'):
            datos = self.datos()
            del datos[campo]
            casos.append(datos)
        for datos in casos:
            with self.subTest(datos=datos):
                self.assertEqual(self.crear(datos).status_code, 400)
        self.assertEqual(Producto.objects.count(), 2)

    def test_id_es_de_solo_lectura_y_no_asigna_campos_ajenos(self):
        respuesta = self.crear(self.datos(id=self.producto.pk, estado='retirado'))
        self.assertEqual(respuesta.status_code, 201)
        self.assertNotEqual(respuesta.json()['id'], self.producto.pk)
        self.assertEqual(set(respuesta.json()), {'id', 'nombre', 'categoria', 'precio', 'disponible'})
        self.producto.refresh_from_db()
        self.assertEqual((self.producto.nombre, self.producto.precio), ('Completo italiano', 1800))

    def test_caja_cocina_sin_rol_y_visitantes_no_consultan_ni_crean(self):
        for rol in ('Caja', 'Cocina', 'SinRol', None):
            self.client.logout()
            if rol:
                self.client.force_login(self.usuarios[rol])
            with self.subTest(rol=rol):
                for respuesta in (self.client.get(self.url), self.crear(self.datos())):
                    self.assertEqual(respuesta.status_code, 403)
                    self.assertIn('detail', respuesta.json())
                    self.assertNotContains(respuesta, 'Completo italiano', status_code=403)
        self.assertEqual(Producto.objects.count(), 2)

    def test_cuenta_de_gerencia_inactiva_no_consulta_ni_crea(self):
        usuario = self.usuarios['Gerencia']
        usuario.is_active = False
        usuario.save(update_fields=['is_active'])
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.crear(self.datos()).status_code, 403)
        self.assertEqual(Producto.objects.count(), 2)

    def test_post_con_sesion_exige_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuarios['Gerencia'])
        respuesta = cliente.post(self.url, self.datos(), content_type='application/json')
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(Producto.objects.count(), 2)
        cliente.get(reverse('gerencia'))
        respuesta = cliente.post(self.url, self.datos(), content_type='application/json',
            HTTP_X_CSRFTOKEN=cliente.cookies['csrftoken'].value)
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(Producto.objects.count(), 3)

    def test_put_patch_y_delete_no_estan_habilitados(self):
        for metodo in ('PUT', 'PATCH', 'DELETE'):
            with self.subTest(metodo=metodo):
                self.assertEqual(self.client.generic(metodo, self.url).status_code, 405)
        self.assertEqual(Producto.objects.count(), 2)

    def test_interfaz_navegable_ofrece_post_json(self):
        respuesta = self.client.get(self.url, HTTP_ACCEPT='text/html')
        self.assertContains(respuesta, 'application/json')
        self.assertContains(respuesta, 'name="_content"')

    def test_json_malformado_devuelve_400_sin_guardar(self):
        respuesta = self.client.post(self.url, '{invalido', content_type='application/json')
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(Producto.objects.count(), 2)
