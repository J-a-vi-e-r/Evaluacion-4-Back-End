import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Combo, ComboProducto, DetallePedido, Pedido, Producto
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

    def test_inicio_y_ruta_cocina_comparten_pedidos_notas_y_composicion(self):
        pedido = cobrar_pedido(self.usuarios['Caja'], uuid.uuid4(), {
            ('producto', self.producto.pk): 1, ('combo', self.combo.pk): 2,
        }, observaciones='Sin sal <b>por favor</b>')
        for ruta in ('inicio', 'cocina'):
            with self.subTest(ruta=ruta):
                response = self.client.get(reverse(ruta))
                self.assertTemplateUsed(response, 'pedidos/cocina.html')
                self.assertEqual([p.pk for p in response.context['secciones'][0]['pedidos']], [pedido.pk])
                self.assertContains(response, 'Cantidad: 2')
                self.assertContains(response, 'Por combo: 2 × Completo guardado')
                self.assertContains(response, 'Sin sal &lt;b&gt;por favor&lt;/b&gt;')
                self.assertContains(response, 'pedidos/js/actualizar_pedidos.js')
                self.assertContains(response, 'id="pedidos-vivos"')
                self.assertNotContains(response, 'Ver pedidos de cocina')
                self.assertNotContains(response, 'href="' + reverse('cocina') + '"')
                self.assertContains(response, '<a class="nav-link fw-medium" href="/" aria-current="page">Inicio</a>', html=True)

    def test_avances_desde_inicio_exigen_csrf_conservan_datos_y_vuelven_a_inicio(self):
        pedido = cobrar_pedido(self.usuarios['Caja'], uuid.uuid4(), {
            ('combo', self.combo.pk): 2,
        }, observaciones='Sin sal')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuarios['Cocina'])
        client.get(reverse('inicio'))
        url = reverse('cocina_avanzar_pedido', args=[pedido.pk])
        self.assertEqual(client.post(url, {'estado_actual': Pedido.Estado.EN_COCINA}).status_code, 403)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_COCINA)
        datos = {'estado_actual': Pedido.Estado.EN_COCINA,
                 'csrfmiddlewaretoken': client.cookies['csrftoken'].value}
        response = client.post(url, datos, follow=True)
        self.assertRedirects(response, reverse('inicio'))
        self.assertContains(response, 'Sin sal')
        self.assertContains(response, 'Por combo: 2 × Completo guardado')
        self.assertEqual([p.pk for p in response.context['secciones'][1]['pedidos']], [pedido.pk])
        client.post(url, datos)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)
        response = client.post(url, {**datos, 'estado_actual': Pedido.Estado.EN_PREPARACION}, follow=True)
        self.assertRedirects(response, reverse('inicio'))
        self.assertNotContains(response, f'aria-label="Pedido #{pedido.pk:04d}"')
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.LISTO)
        self.assertEqual(pedido.total, 10000)
        self.assertEqual(pedido.observaciones, 'Sin sal')
        self.assertEqual(list(Client().get(reverse('estado')).context['pedidos_listos']), [pedido])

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
        self.assertRedirects(self.avanzar(pedido, Pedido.Estado.EN_COCINA), reverse('inicio'))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)
        cocina = self.client.get(reverse('cocina'))
        self.assertEqual([p.pk for p in cocina.context['secciones'][1]['pedidos']], [pedido.pk])
        self.assertContains(cocina, 'Marcar listo')
        self.assertRedirects(self.avanzar(pedido, Pedido.Estado.EN_PREPARACION), reverse('inicio'))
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

    def test_dos_combos_distinguen_cantidad_comprada_de_composicion_por_unidad(self):
        pedido = cobrar_pedido(self.usuarios['Caja'], uuid.uuid4(), {
            ('combo', self.combo.pk): 2, ('producto', self.producto.pk): 1,
        })
        self.assertEqual(pedido.total, 12500)
        self.assertEqual(pedido.detalles.get(combo=self.combo).cantidad, 2)
        cocina = self.client.get(reverse('cocina'))
        self.assertContains(cocina, 'Oferta guardada')
        self.assertContains(cocina, 'aria-label="Cantidad: 2"', count=1)
        self.assertContains(cocina, 'aria-label="Cantidad: 1"', count=1)
        self.assertContains(cocina, 'Por combo: 2 × Completo guardado', count=1)
        self.assertNotContains(cocina, 'Por combo: 4 ×')

    def test_composicion_persiste_al_modificar_y_eliminar_combo(self):
        pedido = self.crear_pedido()
        detalle = pedido.detalles.get(combo=self.combo)
        self.combo.detalles.update(cantidad=7)
        Producto.objects.filter(pk=self.producto.pk).update(nombre='Receta nueva')
        Combo.objects.filter(pk=self.combo.pk).update(nombre='Oferta nueva', precio=9000)
        cocina = self.client.get(reverse('cocina'))
        self.assertContains(cocina, 'Por combo: 2 × Completo guardado')
        self.assertNotContains(cocina, 'Receta nueva')
        self.assertNotContains(cocina, 'Oferta nueva')
        self.combo.delete()
        detalle.refresh_from_db()
        self.assertIsNone(detalle.combo_id)
        self.assertEqual(detalle.composicion, '2 × Completo guardado')
        self.assertContains(self.client.get(reverse('cocina')), 'Por combo: 2 × Completo guardado')
        pedido.refresh_from_db()
        self.assertEqual(pedido.total, 10000)

    def test_detalles_anteriores_y_productos_sueltos_sin_composicion(self):
        pedido = Pedido.objects.create(cajero=self.usuarios['Caja'], total=7500)
        DetallePedido.objects.create(pedido=pedido, combo=self.combo,
            nombre='Oferta anterior', cantidad=1, precio_unitario=5000)
        producto = DetallePedido.objects.create(pedido=pedido, producto=self.producto,
            nombre=self.producto.nombre, cantidad=1, precio_unitario=2500)
        self.assertEqual(producto.composicion, '')
        cocina = self.client.get(reverse('cocina'))
        self.assertContains(cocina, 'Oferta anterior')
        self.assertContains(cocina, 'Completo guardado')
        self.assertNotContains(cocina, 'Por combo:')

    def test_html_de_composicion_se_guarda_como_texto_y_se_muestra_escapado(self):
        self.producto.nombre = '<img src=x onerror=alert(1)>'
        self.producto.save()
        pedido = self.crear_pedido()
        self.assertEqual(pedido.detalles.get(combo=self.combo).composicion,
                         '2 × <img src=x onerror=alert(1)>')
        cocina = self.client.get(reverse('cocina'))
        self.assertContains(cocina, 'Por combo: 2 × &lt;img src=x onerror=alert(1)&gt;')
        self.assertNotContains(cocina, '<img')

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

    def test_actualizacion_reutiliza_paneles_y_conserva_post_con_csrf(self):
        pedido = self.crear_pedido()
        cocina = Client(enforce_csrf_checks=True)
        cocina.force_login(self.usuarios['Cocina'])
        publico = Client()
        for cliente, ruta in ((cocina, 'cocina'), (publico, 'estado')):
            response = cliente.get(reverse(ruta))
            self.assertContains(response, 'id="pedidos-vivos"', count=1)
            self.assertContains(response, 'pedidos/js/actualizar_pedidos.js', count=1)
            self.assertIn('no-store', response['Cache-Control'])
        url = reverse('cocina_avanzar_pedido', args=[pedido.pk])
        datos = {'estado_actual': Pedido.Estado.EN_COCINA}
        self.assertEqual(cocina.post(url, datos).status_code, 403)
        cocina.get(reverse('cocina'))
        datos['csrfmiddlewaretoken'] = cocina.cookies['csrftoken'].value
        self.assertRedirects(cocina.post(url, datos), reverse('inicio'))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.EN_PREPARACION)
        self.assertContains(cocina.get(reverse('cocina')), 'Por combo: 2 × Completo guardado')
        response = publico.get(reverse('estado'))
        self.assertContains(response, 'En preparación')
        self.assertNotContains(response, 'Por combo:')
        self.assertNotContains(response, 'Completo guardado')
        self.assertEqual(Pedido.objects.count(), 1)

    def test_busqueda_publica_esta_fuera_del_panel_que_se_actualiza(self):
        response = Client().get(reverse('estado'))
        self.assertContains(response, 'pedidos/js/actualizar_pedidos.js?v=busqueda-estado-1', count=1)
        self.assertContains(response, '<label class="form-label" for="buscar-pedido">Buscar por número de pedido</label>', html=True)
        self.assertContains(response, 'placeholder="Ej. 0011"')
        self.assertContains(response, 'type="search"')
        self.assertContains(response, 'No hay pedidos visibles con ese número')
        html = response.content.decode()
        self.assertLess(html.index('id="buscar-pedido"'), html.index('id="pedidos-vivos"'))
        self.assertContains(response, 'data-intervalo="5000"')

    def test_busqueda_identifica_solo_pedidos_publicos_de_ambas_columnas(self):
        preparando, listo, retirado = [self.crear_pedido() for _ in range(3)]
        Pedido.objects.filter(pk=listo.pk).update(estado=Pedido.Estado.LISTO)
        Pedido.objects.filter(pk=retirado.pk).update(estado=Pedido.Estado.RETIRADO)
        response = Client().get(reverse('estado'), {'pedido': retirado.pk})
        self.assertContains(response, f'data-numero-pedido="{preparando.pk}"', count=1)
        self.assertContains(response, f'data-numero-pedido="{listo.pk}"', count=1)
        self.assertNotContains(response, f'data-numero-pedido="{retirado.pk}"')
        self.assertNotContains(response, str(retirado.codigo))
        self.assertNotContains(response, 'Oferta guardada')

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
        self.assertRedirects(response, reverse('inicio'), fetch_redirect_response=False)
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


class ComposicionMigrationTests(TransactionTestCase):
    def test_pedido_anterior_sigue_legible_con_composicion_vacia(self):
        anterior = [('pedidos', '0004_pedido_listo_en')]
        nueva = [('pedidos', '0005_detallepedido_composicion')]
        executor = MigrationExecutor(connection)
        try:
            executor.migrate(anterior)
            anteriores = executor.loader.project_state(anterior).apps
            usuario = anteriores.get_model('auth', 'User').objects.create(username='caja_anterior')
            producto = anteriores.get_model('pedidos', 'Producto').objects.create(
                nombre='Sopa anterior', categoria='plato', precio=2000)
            combo = anteriores.get_model('pedidos', 'Combo').objects.create(nombre='Oferta anterior', precio=3000)
            anteriores.get_model('pedidos', 'ComboProducto').objects.create(combo=combo, producto=producto, cantidad=2)
            pedido = anteriores.get_model('pedidos', 'Pedido').objects.create(cajero=usuario, total=6000)
            modelo_detalle = anteriores.get_model('pedidos', 'DetallePedido')
            self.assertNotIn('composicion', [campo.name for campo in modelo_detalle._meta.fields])
            detalle = modelo_detalle.objects.create(pedido=pedido, combo=combo,
                nombre='Oferta anterior', cantidad=2, precio_unitario=3000)

            MigrationExecutor(connection).migrate(nueva)
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            actual = DetallePedido.objects.get(pk=detalle.pk)
            self.assertEqual(actual.composicion, '')
            self.assertEqual((actual.nombre, actual.cantidad, actual.precio_unitario, actual.combo_id),
                             ('Oferta anterior', 2, 3000, combo.pk))
            actual_pedido = Pedido.objects.get(pk=pedido.pk)
            self.assertEqual((actual_pedido.total, actual_pedido.creado_en, actual_pedido.estado, actual_pedido.codigo),
                             (6000, pedido.creado_en, pedido.estado, pedido.codigo))
            cocinero = get_user_model().objects.create_user(username='cocina_migracion')
            cocinero.groups.add(Group.objects.get_or_create(name='Cocina')[0])
            self.client.force_login(cocinero)
            cocina = self.client.get(reverse('cocina'))
            self.assertContains(cocina, 'Oferta anterior')
            self.assertContains(cocina, 'aria-label="Cantidad: 2"')
            self.assertNotContains(cocina, 'Por combo:')
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
