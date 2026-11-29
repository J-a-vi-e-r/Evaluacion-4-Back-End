import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Combo, ComboProducto, Pedido, Producto
from .services import avanzar_pedido, cobrar_pedido


class CocinaEstadoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Caja', 'Cocina', 'Gerencia'):
            user = get_user_model().objects.create_user(username='flujo_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user
        cls.producto = Producto.objects.create(nombre='Completo guardado', categoria='plato', precio=2500)
        cls.combo = Combo.objects.create(nombre='Oferta guardada', precio=5000)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.producto, cantidad=2)

    def setUp(self):
        self.client.force_login(self.usuarios['Cocina'])

    def crear_pedido(self):
        return cobrar_pedido(self.usuarios['Caja'], uuid.uuid4(), {
            ('producto', self.producto.pk): 2,
            ('combo', self.combo.pk): 1,
        })

    def avanzar(self, pedido, estado):
        return self.client.post(reverse('cocina_avanzar_pedido', args=[pedido.pk]), {'estado_actual': estado})

    def test_recorrido_caja_cocina_listo_y_comprobante(self):
        caja = Client()
        caja.force_login(self.usuarios['Caja'])
        codigo = uuid.uuid4()
        respuesta = caja.post(reverse('caja'), {
            'codigo': str(codigo), f'producto_{self.producto.pk}': '2', f'combo_{self.combo.pk}': '1',
        })
        pedido = Pedido.objects.get(codigo=codigo)
        self.assertRedirects(respuesta, reverse('comprobante', args=[pedido.pk]))
        cocina = self.client.get(reverse('cocina'))
        self.assertEqual([p.pk for p in cocina.context['secciones'][0]['pedidos']], [pedido.pk])
        for texto in (f'Pedido #{pedido.pk:04d}', 'Completo guardado', 'Oferta guardada', 'Cantidad: 2', 'Iniciar preparación'):
            self.assertContains(cocina, texto)
        publico = Client()
        estado = publico.get(reverse('estado'))
        self.assertEqual(list(estado.context['pedidos_en_preparacion']), [pedido])
        self.assertContains(estado, f'#{pedido.pk:04d}')
        self.assertRedirects(self.avanzar(pedido, Pedido.Estado.EN_COCINA), reverse('cocina'))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)
        cocina = self.client.get(reverse('cocina'))
        self.assertEqual([p.pk for p in cocina.context['secciones'][1]['pedidos']], [pedido.pk])
        self.assertContains(cocina, 'Marcar listo')
        self.assertRedirects(self.avanzar(pedido, Pedido.Estado.EN_PREPARACION), reverse('cocina'))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)
        self.assertNotContains(self.client.get(reverse('cocina')), f'Pedido #{pedido.pk:04d}')
        estado = publico.get(reverse('estado'))
        self.assertEqual(list(estado.context['pedidos_listos']), [pedido])
        self.assertFalse(estado.context['pedidos_en_preparacion'].exists())
        comprobante = caja.get(reverse('comprobante', args=[pedido.pk]))
        self.assertContains(comprobante, '$10.000')
        self.assertContains(comprobante, 'Listo para retirar')
        self.assertEqual(Pedido.objects.count(), 1)

    def test_lee_nombres_y_cantidades_guardadas_no_el_catalogo_actual(self):
        pedido = self.crear_pedido()
        datos_originales = (pedido.codigo, pedido.cajero_id, pedido.creado_en, pedido.total)
        detalles_originales = list(pedido.detalles.values_list('pk', 'nombre', 'cantidad', 'precio_unitario'))
        Producto.objects.filter(pk=self.producto.pk).update(nombre='Plato nuevo', precio=9999, disponible=False)
        Combo.objects.filter(pk=self.combo.pk).update(nombre='Oferta nueva', precio=17000, disponible=False)
        cocina = self.client.get(reverse('cocina'))
        self.assertContains(cocina, 'Completo guardado')
        self.assertContains(cocina, 'Oferta guardada')
        self.assertNotContains(cocina, 'Plato nuevo')
        self.assertNotContains(cocina, 'Oferta nueva')
        self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
        pedido.refresh_from_db()
        self.assertEqual((pedido.codigo, pedido.cajero_id, pedido.creado_en, pedido.total), datos_originales)
        self.assertEqual(list(pedido.detalles.values_list('pk', 'nombre', 'cantidad', 'precio_unitario')), detalles_originales)

    def test_estado_publico_no_expone_productos_importes_cajero_o_codigo_privado(self):
        pedido = self.crear_pedido()
        publico = Client()
        response = publico.get(reverse('estado'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertContains(response, 'Navegación pública')
        for privado in ('Completo guardado', 'Oferta guardada', 'flujo_caja', str(pedido.codigo), '$10.000', '/comprobante/'):
            self.assertNotContains(response, privado)
        self.assertNotContains(response, '<form')
        self.assertEqual(publico.post(reverse('estado')).status_code, 405)

    def test_orden_de_llegada_en_cocina_y_estado(self):
        antiguo = self.crear_pedido()
        reciente = self.crear_pedido()
        Pedido.objects.filter(pk=antiguo.pk).update(creado_en=timezone.now() - timedelta(days=1))
        response = self.client.get(reverse('cocina'))
        self.assertEqual([p.pk for p in response.context['secciones'][0]['pedidos']], [antiguo.pk, reciente.pk])
        response = Client().get(reverse('estado'))
        self.assertEqual(list(response.context['pedidos_en_preparacion'].values_list('pk', flat=True)), [antiguo.pk, reciente.pk])

    def test_reintento_del_mismo_formulario_no_salta_de_etapa(self):
        pedido = self.crear_pedido()
        self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        response = self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        self.assertRedirects(response, reverse('cocina'), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('cocina')), 'El pedido ya cambió de estado')
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)
        self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
        self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)

    def test_formulario_desactualizado_de_otro_cocinero_no_salta_estado(self):
        pedido = self.crear_pedido()
        otro = get_user_model().objects.create_user(username='otro_cocinero_flujo')
        otro.groups.add(Group.objects.get(name='Cocina'))
        client = Client()
        client.force_login(otro)
        self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        client.post(reverse('cocina_avanzar_pedido', args=[pedido.pk]), {'estado_actual': Pedido.Estado.EN_COCINA})
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)

    def test_no_permite_saltar_etapas_ni_reescribir_el_cobro(self):
        pedido = self.crear_pedido()
        self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)
        self.client.post(reverse('cocina_avanzar_pedido', args=[pedido.pk]), {
            'estado_actual': Pedido.Estado.EN_COCINA, 'estado': Pedido.Estado.LISTO,
            'total': '1', 'cajero_id': self.usuarios['Cocina'].pk,
        })
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)
        self.assertEqual(pedido.total, 10000)
        self.assertEqual(pedido.cajero, self.usuarios['Caja'])

    def test_estados_invalidos_y_pedido_inexistente(self):
        pedido = self.crear_pedido()
        url = reverse('cocina_avanzar_pedido', args=[pedido.pk])
        for datos in ({}, {'estado_actual': 'listo'}, {'estado_actual': 'inventado'}):
            with self.subTest(datos=datos):
                self.assertEqual(self.client.post(url, datos).status_code, 400)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)
        self.assertEqual(self.client.post(reverse('cocina_avanzar_pedido', args=[pedido.pk + 999]), {
            'estado_actual': Pedido.Estado.EN_COCINA,
        }).status_code, 404)

    def test_caja_gerencia_y_superusuario_sin_grupo_no_pueden_avanzar(self):
        pedido = self.crear_pedido()
        superusuario = get_user_model().objects.create_user(username='super_sin_cocina', is_staff=True, is_superuser=True)
        for user in (self.usuarios['Caja'], self.usuarios['Gerencia'], superusuario):
            with self.subTest(usuario=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(reverse('cocina')).status_code, 403)
                response = self.avanzar(pedido, Pedido.Estado.EN_COCINA)
                self.assertEqual(response.status_code, 403)
                self.assertTemplateUsed(response, '403.html')
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('cocina')).status_code, 302)
        self.assertEqual(self.avanzar(pedido, Pedido.Estado.EN_COCINA).status_code, 302)

    def test_avanzar_requiere_post_y_csrf(self):
        pedido = self.crear_pedido()
        url = reverse('cocina_avanzar_pedido', args=[pedido.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuarios['Cocina'])
        client.get(reverse('cocina'))
        datos = {'estado_actual': Pedido.Estado.EN_COCINA}
        self.assertEqual(client.post(url, datos).status_code, 403)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)
        datos['csrfmiddlewaretoken'] = client.cookies['csrftoken'].value
        self.assertEqual(client.post(url, datos).status_code, 302)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)

    def test_servicio_revalida_rol_usuario_activo_y_estado(self):
        pedido = self.crear_pedido()
        with self.assertRaises(PermissionDenied):
            avanzar_pedido(self.usuarios['Caja'], pedido, Pedido.Estado.EN_COCINA)
        cocina = self.usuarios['Cocina']
        cocina.is_active = False
        with self.assertRaises(PermissionDenied):
            avanzar_pedido(cocina, pedido, Pedido.Estado.EN_COCINA)
        cocina.is_active = True
        with self.assertRaises(ValidationError):
            avanzar_pedido(cocina, pedido, Pedido.Estado.LISTO)

    def test_sin_pedidos_conserva_los_mensajes_vacios(self):
        cocina = self.client.get(reverse('cocina'))
        estado = Client().get(reverse('estado'))
        for response in (cocina, estado):
            self.assertContains(response, 'No hay pedidos en preparación')
            self.assertNotContains(response, '<article')
        self.assertContains(cocina, 'No hay pedidos en cocina')
        self.assertContains(estado, 'No hay pedidos listos para retirar')

    def test_fecha_listo_distinta_del_cobro_y_comprobante_con_hora_original(self):
        hora_cobro = timezone.make_aware(datetime(2026, 11, 29, 12, 10))
        hora_listo = timezone.make_aware(datetime(2026, 11, 29, 12, 45))
        caja = Client()
        caja.force_login(self.usuarios['Caja'])
        codigo = uuid.uuid4()
        with patch('pedidos.services.timezone.now', return_value=hora_cobro):
            response = caja.post(reverse('caja'), {
                'codigo': str(codigo), f'producto_{self.producto.pk}': '2',
            })
        pedido = Pedido.objects.get(codigo=codigo)
        self.assertEqual(pedido.creado_en, hora_cobro)
        self.assertIsNone(pedido.listo_en)
        self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        pedido.refresh_from_db()
        self.assertIsNone(pedido.listo_en)
        with patch('pedidos.services.timezone.now', return_value=hora_listo):
            self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)
        self.assertEqual(pedido.listo_en, hora_listo)
        self.assertEqual(pedido.creado_en, hora_cobro)
        estado = Client().get(reverse('estado'))
        self.assertContains(estado, 'Listo desde las 12:45')
        self.assertNotContains(estado, '12:10')
        comprobante = caja.get(response.url)
        self.assertContains(comprobante, '29/11/2026 12:10')
        self.assertNotContains(comprobante, '12:45')
        self.assertContains(comprobante, '$5.000')

    def test_reenvios_tardios_no_cambian_la_primera_fecha_listo(self):
        pedido = self.crear_pedido()
        self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        hora_listo = timezone.make_aware(datetime(2026, 11, 29, 13, 20))
        with patch('pedidos.services.timezone.now', return_value=hora_listo):
            self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
        hora_reenvio = hora_listo + timedelta(hours=2)
        with patch('pedidos.services.timezone.now', return_value=hora_reenvio):
            self.avanzar(pedido, Pedido.Estado.EN_PREPARACION)
            self.avanzar(pedido, Pedido.Estado.EN_COCINA)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)
        self.assertEqual(pedido.listo_en, hora_listo)
        self.assertContains(Client().get(reverse('estado')), 'Listo desde las 13:20')

    def test_listo_antiguo_sin_fecha_no_muestra_hora_de_cobro_como_hora_listo(self):
        pedido = self.crear_pedido()
        Pedido.objects.filter(pk=pedido.pk).update(estado=Pedido.Estado.LISTO)
        pedido.refresh_from_db()
        self.assertIsNone(pedido.listo_en)
        response = Client().get(reverse('estado'))
        self.assertContains(response, f'#{pedido.pk:04d}')
        self.assertContains(response, 'Listo para retirar')
        self.assertNotContains(response, 'Listo desde las')
        self.assertNotContains(response, '<time')
