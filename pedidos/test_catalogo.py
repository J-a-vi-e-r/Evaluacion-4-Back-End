from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from .forms import EmpleadoForm
from .models import Combo, ComboProducto, Producto


class CatalogoGerenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            usuario = get_user_model().objects.create_user(
                username='catalogo_' + rol.lower(), password='Bosque!72VelaNueva',
            )
            usuario.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = usuario
        cls.producto = Producto.objects.create(
            nombre='Completo italiano', categoria='plato', precio=1800,
        )
        cls.bebida = Producto.objects.create(nombre='Limonada', categoria='bebida', precio=1200)

    def setUp(self):
        self.client.force_login(self.usuarios['Gerencia'])

    def datos_combo(self, **cambios):
        datos = {
            'nombre': 'Dos completos', 'precio': '3000', 'disponible': 'on',
            'productos-TOTAL_FORMS': '1', 'productos-INITIAL_FORMS': '0',
            'productos-0-producto': str(self.producto.pk), 'productos-0-cantidad': '2',
        }
        datos.update(cambios)
        return datos

    def crear_combo(self):
        combo = Combo.objects.create(nombre='Oferta completa', precio=3000)
        ComboProducto.objects.create(combo=combo, producto=self.producto, cantidad=2)
        return combo

    def test_crear_producto_y_publicarlo_sin_sesion(self):
        response = self.client.post(reverse('producto_crear'), {
            'nombre': 'Jugo de naranja', 'categoria': 'bebida', 'precio': '2500', 'disponible': 'on',
        })
        self.assertRedirects(response, reverse('gerencia') + '#productos')
        producto = Producto.objects.get(nombre='Jugo de naranja')
        self.assertEqual(producto.precio, 2500)
        menu = Client().get(reverse('menu'))
        self.assertContains(menu, 'Jugo de naranja')
        self.assertContains(menu, '$2.500')
        self.assertContains(menu, 'Bebidas')

    def test_editar_producto_y_persistencia_del_precio_y_categoria(self):
        response = self.client.post(reverse('producto_editar', args=[self.producto.pk]), {
            'nombre': 'Chocolate caliente', 'categoria': 'bebida', 'precio': '2200', 'disponible': 'on',
        })
        self.assertRedirects(response, reverse('gerencia') + '#productos')
        self.producto.refresh_from_db()
        self.assertEqual((self.producto.nombre, self.producto.categoria, self.producto.precio),
                         ('Chocolate caliente', 'bebida', 2200))
        menu = Client().get(reverse('menu'))
        self.assertContains(menu, 'Chocolate caliente')
        self.assertContains(menu, '$2.200')

    def test_precio_de_producto_positivo_entero_y_categoria_valida(self):
        for cambios in ({'precio': '0'}, {'precio': '-2'}, {'precio': '12.5'}, {'categoria': 'combo'}):
            with self.subTest(cambios=cambios):
                datos = {'nombre': 'Producto inválido', 'categoria': 'plato', 'precio': '1000'}
                datos.update(cambios)
                response = self.client.post(reverse('producto_crear'), datos)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
                self.assertFalse(Producto.objects.filter(nombre='Producto inválido').exists())

    def test_desactivar_componente_oculta_producto_y_combo_y_activar_los_restaura(self):
        combo = self.crear_combo()
        ComboProducto.objects.create(combo=combo, producto=self.bebida, cantidad=1)
        self.client.post(reverse('producto_disponibilidad', args=[self.producto.pk]))
        menu = Client().get(reverse('menu'))
        self.assertNotContains(menu, 'Completo italiano')
        self.assertNotContains(menu, 'Oferta completa')
        self.assertContains(menu, 'Limonada')
        self.client.post(reverse('producto_disponibilidad', args=[self.producto.pk]))
        menu = Client().get(reverse('menu'))
        self.assertContains(menu, 'Completo italiano')
        self.assertContains(menu, 'Oferta completa')
        self.assertEqual(len(menu.context['combos']), 1)

    def test_crear_combo_de_precio_fijo_y_contenido_publico(self):
        response = self.client.post(reverse('combo_crear'), self.datos_combo())
        self.assertRedirects(response, reverse('gerencia') + '#combos')
        combo = Combo.objects.get(nombre='Dos completos')
        self.assertEqual(combo.precio, 3000)
        self.assertEqual(combo.detalles.get().cantidad, 2)
        menu = Client().get(reverse('menu'))
        self.assertContains(menu, 'Dos completos')
        self.assertContains(menu, '$3.000')
        self.assertContains(menu, '2 × Completo italiano')
        self.assertNotContains(menu, '$3.600')

    def test_editar_combo_agrega_producto_y_modifica_precio_y_cantidad(self):
        combo = self.crear_combo()
        detalle = combo.detalles.get()
        datos = self.datos_combo(**{
            'nombre': 'Completo y limonadas', 'precio': '4200',
            'productos-TOTAL_FORMS': '2', 'productos-INITIAL_FORMS': '1',
            'productos-0-id': str(detalle.pk), 'productos-0-cantidad': '1',
            'productos-1-producto': str(self.bebida.pk), 'productos-1-cantidad': '2',
        })
        response = self.client.post(reverse('combo_editar', args=[combo.pk]), datos)
        self.assertRedirects(response, reverse('gerencia') + '#combos')
        combo.refresh_from_db()
        self.assertEqual((combo.nombre, combo.precio), ('Completo y limonadas', 4200))
        self.assertEqual(combo.detalles.get(producto=self.bebida).cantidad, 2)
        self.assertContains(Client().get(reverse('menu')), '2 × Limonada')

    def test_desactivar_y_reactivar_combo(self):
        combo = self.crear_combo()
        self.client.post(reverse('combo_disponibilidad', args=[combo.pk]))
        self.assertNotContains(Client().get(reverse('menu')), 'Oferta completa')
        self.client.post(reverse('combo_disponibilidad', args=[combo.pk]))
        self.assertContains(Client().get(reverse('menu')), 'Oferta completa')

    def test_editar_combo_permite_intercambiar_productos(self):
        combo = self.crear_combo()
        primero = combo.detalles.get()
        segundo = ComboProducto.objects.create(combo=combo, producto=self.bebida, cantidad=1)
        response = self.client.post(reverse('combo_editar', args=[combo.pk]), self.datos_combo(**{
            'productos-TOTAL_FORMS': '2', 'productos-INITIAL_FORMS': '2',
            'productos-0-id': str(primero.pk), 'productos-0-producto': str(self.bebida.pk),
            'productos-0-cantidad': '3', 'productos-1-id': str(segundo.pk),
            'productos-1-producto': str(self.producto.pk), 'productos-1-cantidad': '1',
        }))
        self.assertRedirects(response, reverse('gerencia') + '#combos')
        self.assertEqual(combo.detalles.get(producto=self.bebida).cantidad, 3)
        self.assertEqual(combo.detalles.get(producto=self.producto).cantidad, 1)

    def test_editar_combo_permite_quitar_y_reemplazar_componentes(self):
        combo = self.crear_combo()
        primero = combo.detalles.get()
        segundo = ComboProducto.objects.create(combo=combo, producto=self.bebida, cantidad=1)
        response = self.client.post(reverse('combo_editar', args=[combo.pk]), self.datos_combo(**{
            'productos-TOTAL_FORMS': '2', 'productos-INITIAL_FORMS': '2',
            'productos-0-id': str(primero.pk), 'productos-0-DELETE': 'on',
            'productos-1-id': str(segundo.pk), 'productos-1-producto': str(self.producto.pk),
            'productos-1-cantidad': '4',
        }))
        self.assertRedirects(response, reverse('gerencia') + '#combos')
        self.assertEqual(combo.detalles.count(), 1)
        self.assertEqual(combo.detalles.get().producto, self.producto)
        self.assertEqual(combo.detalles.get().cantidad, 4)

    def test_combo_rechaza_precio_y_cantidades_no_positivas(self):
        for cambios in (
            {'precio': '0'}, {'precio': '-10'}, {'precio': '1500.5'},
            {'productos-0-cantidad': '0'}, {'productos-0-cantidad': '-1'},
            {'productos-0-cantidad': '1.5'},
        ):
            with self.subTest(cambios=cambios):
                response = self.client.post(reverse('combo_crear'), self.datos_combo(**cambios))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors or response.context['detalles'].errors)
                self.assertFalse(Combo.objects.exists())

    def test_combo_no_puede_quedar_vacio_ni_repetir_productos(self):
        casos = (
            {'productos-TOTAL_FORMS': '0'},
            {'productos-0-DELETE': 'on'},
            {
                'productos-TOTAL_FORMS': '2', 'productos-1-producto': str(self.producto.pk),
                'productos-1-cantidad': '1',
            },
        )
        for cambios in casos:
            with self.subTest(cambios=cambios):
                response = self.client.post(reverse('combo_crear'), self.datos_combo(**cambios))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['detalles'].non_form_errors())
                self.assertFalse(Combo.objects.exists())

    def test_edicion_invalida_no_guarda_parcialmente_el_combo(self):
        combo = self.crear_combo()
        detalle = combo.detalles.get()
        response = self.client.post(reverse('combo_editar', args=[combo.pk]), self.datos_combo(**{
            'nombre': 'Cambio inválido', 'precio': '4500', 'productos-INITIAL_FORMS': '1',
            'productos-0-id': str(detalle.pk), 'productos-0-cantidad': '0',
        }))
        self.assertEqual(response.status_code, 200)
        combo.refresh_from_db()
        self.assertEqual((combo.nombre, combo.precio), ('Oferta completa', 3000))
        self.assertEqual(combo.detalles.get().cantidad, 2)

    def test_combo_sin_componentes_no_aparece_en_menu(self):
        Combo.objects.create(nombre='Combo incompleto', precio=3000)
        self.assertNotContains(Client().get(reverse('menu')), 'Combo incompleto')

    def test_crear_cocinero_con_formulario_django_y_abrir_cocina(self):
        self.assertIsInstance(EmpleadoForm(), UserCreationForm)
        response = self.client.post(reverse('empleado_crear'), {
            'username': 'cocinero_nuevo', 'first_name': 'Elena', 'last_name': 'Soto',
            'email': 'elena@example.com', 'rol': 'Cocina',
            'password1': 'Vela!38MontanaAzul', 'password2': 'Vela!38MontanaAzul',
            'is_staff': '1', 'is_superuser': '1', 'groups': Group.objects.get(name='Gerencia').pk,
            'user_permissions': '1',
        })
        self.assertRedirects(response, reverse('gerencia') + '#empleados')
        user = get_user_model().objects.get(username='cocinero_nuevo')
        self.assertTrue(user.check_password('Vela!38MontanaAzul'))
        self.assertNotEqual(user.password, 'Vela!38MontanaAzul')
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.user_permissions.exists())
        self.assertEqual(list(user.groups.values_list('name', flat=True)), ['Cocina'])
        self.client.post(reverse('logout'))
        response = self.client.post(reverse('login'), {
            'username': 'cocinero_nuevo', 'password': 'Vela!38MontanaAzul',
        }, follow=True)
        self.assertRedirects(response, reverse('inicio'))
        self.assertContains(response, 'Panel de cocina')
        self.assertContains(self.client.get(reverse('cocina')), 'Panel de cocina')
        self.assertEqual(self.client.get(reverse('gerencia')).status_code, 403)

    def test_crear_cajero_y_rechazar_roles_no_permitidos(self):
        datos = {
            'username': 'cajero_nuevo', 'rol': 'Caja',
            'password1': 'Vela!38MontanaAzul', 'password2': 'Vela!38MontanaAzul',
        }
        self.client.post(reverse('empleado_crear'), datos)
        user = get_user_model().objects.get(username='cajero_nuevo')
        self.assertEqual(list(user.groups.values_list('name', flat=True)), ['Caja'])
        for rol in ('Gerencia', 'Administrador', ''):
            with self.subTest(rol=rol):
                datos.update(username='rol_no_permitido', rol=rol)
                response = self.client.post(reverse('empleado_crear'), datos)
                self.assertEqual(response.status_code, 200)
                self.assertIn('rol', response.context['form'].errors)
                self.assertFalse(get_user_model().objects.filter(username='rol_no_permitido').exists())

    def test_contrasenas_de_empleado_deben_ser_validas_y_coincidir(self):
        for clave, confirmacion in (('12345678', '12345678'), ('Vela!38MontanaAzul', 'Otra!78Clave')):
            with self.subTest(clave=clave):
                response = self.client.post(reverse('empleado_crear'), {
                    'username': 'clave_invalida', 'rol': 'Cocina',
                    'password1': clave, 'password2': confirmacion,
                })
                self.assertEqual(response.status_code, 200)
                self.assertIn('password2', response.context['form'].errors)
                self.assertFalse(get_user_model().objects.filter(username='clave_invalida').exists())

    def test_todas_las_urls_de_administracion_rechazan_caja_y_cocina(self):
        combo = self.crear_combo()
        urls = [
            reverse('gerencia'), reverse('producto_crear'), reverse('combo_crear'),
            reverse('empleado_crear'), reverse('producto_editar', args=[self.producto.pk]),
            reverse('combo_editar', args=[combo.pk]),
            reverse('producto_disponibilidad', args=[self.producto.pk]),
            reverse('combo_disponibilidad', args=[combo.pk]),
        ]
        for rol in ('Caja', 'Cocina'):
            self.client.force_login(self.usuarios[rol])
            for url in urls:
                for metodo in (self.client.get, self.client.post):
                    with self.subTest(rol=rol, url=url, metodo=metodo.__name__):
                        response = metodo(url)
                        self.assertEqual(response.status_code, 403)
                        self.assertTemplateUsed(response, '403.html')
        self.assertEqual(Producto.objects.count(), 2)
        self.assertEqual(Combo.objects.count(), 1)
        self.assertEqual(get_user_model().objects.count(), 3)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_cambios_de_disponibilidad_solo_por_post_y_con_csrf(self):
        combo = self.crear_combo()
        for nombre, pk in (('producto_disponibilidad', self.producto.pk), ('combo_disponibilidad', combo.pk)):
            self.assertEqual(self.client.get(reverse(nombre, args=[pk])).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuarios['Gerencia'])
        for url in (reverse('producto_crear'), reverse('combo_crear'), reverse('empleado_crear'),
                    reverse('producto_disponibilidad', args=[self.producto.pk])):
            self.assertEqual(client.post(url, {}).status_code, 403)
        self.producto.refresh_from_db()
        self.assertTrue(self.producto.disponible)

    def test_base_de_datos_rechaza_precio_y_cantidad_cero(self):
        combo = self.crear_combo()
        for accion in (
            lambda: Producto.objects.filter(pk=self.producto.pk).update(precio=0),
            lambda: Combo.objects.filter(pk=combo.pk).update(precio=0),
            lambda: combo.detalles.update(cantidad=0),
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                accion()
