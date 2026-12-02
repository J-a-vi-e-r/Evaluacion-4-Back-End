import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import Client, TestCase
from django.urls import reverse

from .models import Combo, ComboProducto, DetallePedido, Pedido, Producto
from .services import cobrar_pedido


class CajaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cajero = get_user_model().objects.create_user(username='caja_prueba', password='Cobro!72NubeNueva')
        cls.cajero.groups.add(Group.objects.get(name='Caja'))
        cls.producto = Producto.objects.create(nombre='Completo', categoria='plato', precio=2500)
        cls.bebida = Producto.objects.create(nombre='Bebida', categoria='bebida', precio=1500)
        cls.combo = Combo.objects.create(nombre='Combo completo', precio=5000)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.producto, cantidad=2)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.bebida, cantidad=1)

    def setUp(self):
        self.client.force_login(self.cajero)

    def datos(self, **extra):
        datos = {'codigo': str(uuid.uuid4()), f'producto_{self.producto.pk}': '2',
                 f'producto_{self.bebida.pk}': '1', f'combo_{self.combo.pk}': '2'}
        datos.update(extra)
        return datos

    def test_cuenta_caja_inicia_sesion_cobra_y_recarga_mismo_comprobante(self):
        self.client.logout()
        respuesta = self.client.post(reverse('login'), {'username': 'caja_prueba',
            'password': 'Cobro!72NubeNueva', 'next': reverse('caja')})
        self.assertRedirects(respuesta, reverse('caja'))
        caja = self.client.get(reverse('caja'))
        self.assertContains(caja, 'Confirmar pago')
        self.assertContains(caja, 'href="' + reverse('inicio') + '"')
        datos = self.datos(codigo=str(caja.context['form']['codigo'].value()))
        respuesta = self.client.post(reverse('caja'), datos)
        pedido = Pedido.objects.get()
        self.assertRedirects(respuesta, reverse('comprobante', args=[pedido.pk]))
        self.assertEqual(pedido.total, 16500)
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)
        self.assertEqual(pedido.cajero, self.cajero)
        self.assertEqual(pedido.detalles.count(), 3)
        self.assertEqual(sum(d.subtotal for d in pedido.detalles.all()), pedido.total)
        for _ in range(2):
            comprobante = self.client.get(respuesta.url)
            self.assertContains(comprobante, '$16.500')
            self.assertContains(comprobante, 'En cocina')
            self.assertIn('no-store', comprobante['Cache-Control'])
        self.assertEqual(Pedido.objects.count(), 1)

    def test_comprobante_conserva_nombre_precio_y_cantidad_historicos(self):
        respuesta = self.client.post(reverse('caja'), self.datos())
        Producto.objects.filter(pk=self.producto.pk).update(nombre='Nombre cambiado', precio=9000, disponible=False)
        Combo.objects.filter(pk=self.combo.pk).update(nombre='Combo cambiado', precio=19000)
        comprobante = self.client.get(respuesta.url)
        self.assertContains(comprobante, '$16.500')
        self.assertContains(comprobante, 'Completo')
        self.assertNotContains(comprobante, 'Nombre cambiado')
        self.assertNotContains(comprobante, '$19.000')
        self.assertEqual(Pedido.objects.get().detalles.get(producto=self.producto).cantidad, 2)

    def test_inicio_cobra_y_abre_comprobante_con_enlace_para_nueva_compra(self):
        inicio = self.client.get(reverse('inicio'))
        self.assertContains(inicio, 'action="' + reverse('inicio') + '"')
        datos = self.datos(codigo=str(inicio.context['form']['codigo'].value()), observaciones='Sin sal')
        respuesta = self.client.post(reverse('inicio'), datos)
        pedido = Pedido.objects.get()
        self.assertRedirects(respuesta, reverse('comprobante', args=[pedido.pk]))
        self.assertEqual((pedido.total, pedido.observaciones, pedido.detalles.count()), (16500, 'Sin sal', 3))
        self.assertContains(self.client.get(respuesta.url),
                            'href="' + reverse('inicio') + '">← Nuevo pedido')

    def test_inicio_conserva_compra_y_errores_de_validacion(self):
        datos = self.datos(observaciones='x' * 251)
        respuesta = self.client.post(reverse('inicio'), datos)
        self.assertContains(respuesta, 'id="observaciones-errores"')
        self.assertEqual(respuesta.wsgi_request.resolver_match.url_name, 'inicio')
        self.assertEqual(respuesta.context['form']['observaciones'].value(), datos['observaciones'])
        for nombre, valor in datos.items():
            self.assertEqual(str(respuesta.context['form'][nombre].value()), valor)
        self.assertFalse(Pedido.objects.exists())

    def test_inicio_conserva_compra_si_el_catalogo_cambia_al_cobrar(self):
        datos = self.datos(observaciones='Sin sal')
        with patch('pedidos.views.cobrar_pedido', side_effect=ValidationError('Revisa el catálogo.')):
            respuesta = self.client.post(reverse('inicio'), datos)
        self.assertContains(respuesta, 'Revisa el catálogo.')
        self.assertEqual(respuesta.context['form']['observaciones'].value(), 'Sin sal')
        self.assertEqual(respuesta.context['form'][f'combo_{self.combo.pk}'].value(), '2')
        self.assertFalse(Pedido.objects.exists())

    def test_reenvio_entre_inicio_y_caja_conserva_el_mismo_pedido(self):
        datos = self.datos(observaciones='Original')
        primera = self.client.post(reverse('inicio'), datos)
        segunda = self.client.post(reverse('caja'), {**datos, 'observaciones': 'Reenvío'})
        self.assertEqual(primera.url, segunda.url)
        self.assertEqual(Pedido.objects.count(), 1)
        self.assertEqual(Pedido.objects.get().observaciones, 'Original')

    def test_inicio_exige_csrf_para_cobrar_y_rechaza_otros_roles(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.cajero)
        self.assertEqual(cliente.post(reverse('inicio'), self.datos()).status_code, 403)
        cliente.get(reverse('inicio'))
        datos = self.datos(csrfmiddlewaretoken=cliente.cookies['csrftoken'].value)
        self.assertRedirects(cliente.post(reverse('inicio'), datos),
                             reverse('comprobante', args=[Pedido.objects.get().pk]))
        self.client.logout()
        self.assertEqual(self.client.post(reverse('inicio'), self.datos()).status_code, 302)
        for rol in ('Gerencia', 'Cocina', None):
            user = get_user_model().objects.create_user(username='inicio_ajeno_' + str(rol))
            if rol:
                user.groups.add(Group.objects.get(name=rol))
            self.client.force_login(user)
            self.assertIn(self.client.post(reverse('inicio'), self.datos()).status_code, (403, 405))
        self.assertEqual(Pedido.objects.count(), 1)

    def test_precios_y_total_enviados_por_navegador_no_se_utilizan(self):
        self.client.post(reverse('caja'), self.datos(total='1', precio='1', estado='listo', cajero_id='999'))
        pedido = Pedido.objects.get()
        self.assertEqual(pedido.total, 16500)
        self.assertEqual(pedido.cajero, self.cajero)
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)

    def test_cambio_de_precio_desde_gerencia_se_aplica_al_confirmar(self):
        self.client.get(reverse('caja'))
        Producto.objects.filter(pk=self.producto.pk).update(precio=3000)
        self.client.post(reverse('caja'), self.datos())
        self.assertEqual(Pedido.objects.get().total, 17500)

    def test_catalogo_excluye_inactivos_combos_incompletos_y_componentes_no_disponibles(self):
        Producto.objects.create(nombre='Producto oculto', categoria='plato', precio=1000, disponible=False)
        Combo.objects.create(nombre='Combo incompleto', precio=1000)
        self.bebida.disponible = False
        self.bebida.save()
        respuesta = self.client.get(reverse('caja'))
        for nombre in ('Producto oculto', 'Combo incompleto', 'Combo completo', 'Bebida'):
            self.assertNotContains(respuesta, nombre)
        self.assertContains(respuesta, 'Completo')
        self.assertEqual(self.client.post(reverse('caja'), self.datos()).status_code, 200)
        self.assertFalse(Pedido.objects.exists())

    def test_cantidades_invalidas_conservan_formulario_sin_crear_pedidos(self):
        for cantidad in ('-1', '1.5', '100', 'texto'):
            with self.subTest(cantidad=cantidad):
                respuesta = self.client.post(reverse('caja'), self.datos(**{f'producto_{self.producto.pk}': cantidad}))
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn(f'producto_{self.producto.pk}', respuesta.context['form'].errors)
                self.assertEqual(respuesta.context['form'][f'producto_{self.bebida.pk}'].value(), '1')
        self.assertFalse(Pedido.objects.exists())

    def test_pedido_vacio_identificador_falso_y_codigo_invalido_se_rechazan(self):
        for datos in ({'codigo': str(uuid.uuid4())}, self.datos(producto_99999='1'), self.datos(codigo='invalido')):
            with self.subTest(datos=datos):
                respuesta = self.client.post(reverse('caja'), datos)
                self.assertTrue(respuesta.context['form'].errors)
        self.assertFalse(Pedido.objects.exists())

    def test_cantidad_repetida_en_la_peticion_se_rechaza(self):
        datos = self.datos(**{f'producto_{self.producto.pk}': ['1', '2']})
        respuesta = self.client.post(reverse('caja'), datos)
        self.assertTrue(respuesta.context['form'].non_field_errors())
        self.assertFalse(Pedido.objects.exists())

    def test_reintentar_mismo_codigo_no_crea_otro_pedido(self):
        datos = self.datos()
        primera = self.client.post(reverse('caja'), datos)
        composicion = Pedido.objects.get().detalles.get(combo=self.combo).composicion
        self.assertEqual(composicion, '2 × Completo · 1 × Bebida')
        self.combo.detalles.filter(producto=self.producto).update(cantidad=3)
        segunda = self.client.post(reverse('caja'), datos)
        self.assertEqual(primera.url, segunda.url)
        self.assertEqual(Pedido.objects.count(), 1)
        self.assertEqual(DetallePedido.objects.count(), 3)
        self.assertEqual(Pedido.objects.get().total, 16500)
        self.assertEqual(Pedido.objects.get().detalles.get(combo=self.combo).composicion, composicion)

    def test_guarda_composicion_por_unidad_desde_catalogo(self):
        self.client.post(reverse('caja'), self.datos(composicion='Contenido enviado por el navegador'))
        pedido = Pedido.objects.get()
        detalle = pedido.detalles.get(combo=self.combo)
        self.assertEqual(detalle.cantidad, 2)
        self.assertEqual(detalle.composicion, '2 × Completo · 1 × Bebida')
        self.assertEqual(detalle.precio_unitario, 5000)
        self.assertEqual(detalle.subtotal, 10000)
        self.assertEqual(pedido.total, 16500)
        self.assertTrue(all(d.composicion == '' for d in pedido.detalles.filter(combo__isnull=True)))

    def test_codigo_nuevo_permite_otro_pedido_con_el_mismo_contenido(self):
        self.client.post(reverse('caja'), self.datos())
        self.client.post(reverse('caja'), self.datos())
        self.assertEqual(Pedido.objects.count(), 2)

    def test_anonimos_y_roles_ajenos_no_pueden_cobrar_ni_leer_comprobante(self):
        self.client.post(reverse('caja'), self.datos())
        url = reverse('comprobante', args=[Pedido.objects.get().pk])
        self.client.logout()
        self.assertEqual(self.client.get(reverse('caja')).status_code, 302)
        self.assertEqual(self.client.get(url).status_code, 302)
        for rol in ('Gerencia', 'Cocina', None):
            usuario = get_user_model().objects.create_user(username='ajeno_' + str(rol), is_staff=True)
            if rol:
                usuario.groups.add(Group.objects.get(name=rol))
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('caja')).status_code, 403)
            self.assertEqual(self.client.post(reverse('caja'), self.datos()).status_code, 403)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(Pedido.objects.count(), 1)

    def test_otro_cajero_no_lee_ni_reutiliza_operacion_ajena(self):
        datos = self.datos()
        self.client.post(reverse('caja'), datos)
        pedido = Pedido.objects.get()
        otro = get_user_model().objects.create_user(username='otra_caja')
        otro.groups.add(Group.objects.get(name='Caja'))
        self.client.force_login(otro)
        self.assertEqual(self.client.get(reverse('comprobante', args=[pedido.pk])).status_code, 404)
        respuesta = self.client.post(reverse('caja'), datos)
        self.assertTrue(respuesta.context['form'].non_field_errors())
        self.assertEqual(Pedido.objects.count(), 1)

    def test_csrf_obligatorio_y_comprobante_no_acepta_post(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.cajero)
        self.assertEqual(cliente.post(reverse('caja'), self.datos()).status_code, 403)
        self.assertFalse(Pedido.objects.exists())
        pagina = cliente.get(reverse('caja'))
        datos = self.datos(csrfmiddlewaretoken=cliente.cookies['csrftoken'].value)
        respuesta = cliente.post(reverse('caja'), datos)
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(cliente.post(respuesta.url, datos).status_code, 405)
        self.assertEqual(Pedido.objects.count(), 1)

    def test_fallo_al_guardar_detalles_revierte_pedido(self):
        with patch('pedidos.services.DetallePedido.objects.bulk_create', side_effect=DatabaseError('fallo controlado')):
            with self.assertRaises(DatabaseError):
                cobrar_pedido(self.cajero, uuid.uuid4(), {('producto', self.producto.pk): 1})
        self.assertFalse(Pedido.objects.exists())
        self.assertFalse(DetallePedido.objects.exists())

    def test_servicio_revalida_disponibilidad_y_cantidades(self):
        self.producto.disponible = False
        self.producto.save()
        for seleccion in ({('producto', self.producto.pk): 1}, {('producto', self.bebida.pk): 1.5}, {}):
            with self.assertRaises(ValidationError):
                cobrar_pedido(self.cajero, uuid.uuid4(), seleccion)
        self.assertFalse(Pedido.objects.exists())

    def test_catalogo_vacio_y_nombres_se_escapan(self):
        Producto.objects.update(disponible=False)
        self.assertContains(self.client.get(reverse('caja')), 'No hay productos ni combos disponibles')
        self.producto.nombre = '<script>alert(1)</script>'
        self.producto.disponible = True
        self.producto.save()
        respuesta = self.client.get(reverse('caja'))
        self.assertNotContains(respuesta, self.producto.nombre)
        self.assertContains(respuesta, '&lt;script&gt;')

    def test_eliminar_combo_del_catalogo_no_borra_linea_del_comprobante(self):
        respuesta = self.client.post(reverse('caja'), self.datos())
        self.combo.delete()
        self.assertContains(self.client.get(respuesta.url), 'Combo completo')
        self.assertContains(self.client.get(respuesta.url), '$16.500')
        self.assertEqual(DetallePedido.objects.count(), 3)
