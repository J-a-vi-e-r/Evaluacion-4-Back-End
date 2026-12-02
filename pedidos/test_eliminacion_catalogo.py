import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from .models import Combo, ComboProducto, DetallePedido, HistorialPedido, Pedido, Producto
from .services import cobrar_pedido


class EliminacionCatalogoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            user = get_user_model().objects.create_user(username='eliminar_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user
        cls.producto = Producto.objects.create(nombre='Producto libre', categoria='plato', precio=2000)
        cls.componente = Producto.objects.create(nombre='Componente', categoria='bebida', precio=1000)
        cls.combo = Combo.objects.create(nombre='Combo libre', precio=2500)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.componente, cantidad=2)

    def setUp(self):
        self.client.force_login(self.usuarios['Gerencia'])

    def url(self, tipo, articulo):
        return reverse(tipo + '_eliminar', args=[articulo.pk])

    def cobrar(self, seleccion):
        return cobrar_pedido(self.usuarios['Caja'], uuid.uuid4(), seleccion)

    def test_confirmacion_get_muestra_nombre_y_cancelar_sin_borrar(self):
        for tipo, articulo in (('producto', self.producto), ('combo', self.combo)):
            with self.subTest(tipo=tipo):
                respuesta = self.client.get(self.url(tipo, articulo))
                self.assertContains(respuesta, articulo.nombre)
                self.assertContains(respuesta, 'Cancelar')
                self.assertContains(respuesta, 'method="post"')
                self.assertContains(respuesta, 'csrfmiddlewaretoken')
                self.assertTrue(type(articulo).objects.filter(pk=articulo.pk).exists())

    def test_eliminar_producto_sin_ventas_lo_quita_de_catalogo_menu_y_api(self):
        url = self.url('producto', self.producto)
        respuesta = self.client.post(url, follow=True)
        self.assertRedirects(respuesta, reverse('gerencia') + '#productos')
        self.assertContains(respuesta, 'eliminado correctamente')
        self.assertFalse(Producto.objects.filter(pk=self.producto.pk).exists())
        self.assertNotContains(respuesta, 'Producto libre')
        self.assertNotContains(Client().get(reverse('menu')), 'Producto libre')
        ids = [p['id'] for p in self.client.get(reverse('api_productos')).json()]
        self.assertNotIn(self.producto.pk, ids)
        self.assertTrue(Producto.objects.filter(pk=self.componente.pk).exists())

    def test_eliminar_combo_sin_ventas_conserva_sus_productos(self):
        respuesta = self.client.post(self.url('combo', self.combo), follow=True)
        self.assertRedirects(respuesta, reverse('gerencia') + '#combos')
        self.assertContains(respuesta, 'eliminado correctamente')
        self.assertFalse(Combo.objects.filter(pk=self.combo.pk).exists())
        self.assertFalse(ComboProducto.objects.filter(combo_id=self.combo.pk).exists())
        self.assertTrue(Producto.objects.filter(pk=self.componente.pk).exists())
        self.assertNotContains(Client().get(reverse('menu')), 'Combo libre')
        self.assertNotContains(respuesta, 'Combo libre')
        ids = [p['id'] for p in self.client.get(reverse('api_productos')).json()]
        self.assertIn(self.componente.pk, ids)

    def test_producto_de_combo_se_rechaza_y_explicacion_indica_como_liberarlo(self):
        respuesta = self.client.post(self.url('producto', self.componente), follow=True)
        self.assertContains(respuesta, 'forma parte de un combo')
        self.assertContains(respuesta, f'«{self.combo.nombre}» (#{self.combo.pk})')
        self.assertContains(respuesta, 'Edita')
        self.assertContains(respuesta, 'alert-danger')
        self.assertTrue(Producto.objects.filter(pk=self.componente.pk).exists())
        self.assertTrue(ComboProducto.objects.filter(producto=self.componente).exists())

    def test_producto_vendido_se_elimina_conservando_detalles_comprobante_cocina_e_historial(self):
        pedido = self.cobrar({('producto', self.producto.pk): 2, ('combo', self.combo.pk): 1})
        antes = Pedido.objects.values().get()
        detalles = list(DetallePedido.objects.order_by('pk').values())
        historial = list(HistorialPedido.objects.order_by('pk').values())
        caja = Client()
        caja.force_login(self.usuarios['Caja'])
        url_comprobante = reverse('comprobante', args=[pedido.pk])
        def tabla_comprobante():
            return caja.get(url_comprobante).content.decode().split('<table class="caja-tabla">')[1].split('</table>')[0]
        tabla_antes = tabla_comprobante()
        Producto.objects.filter(pk=self.producto.pk).update(nombre='Producto renombrado', precio=9000)
        respuesta = self.client.post(self.url('producto', self.producto), follow=True)
        self.assertContains(respuesta, 'Producto eliminado correctamente')
        self.assertFalse(Producto.objects.filter(pk=self.producto.pk).exists())
        self.assertNotContains(respuesta, 'Producto renombrado')
        self.assertNotContains(Client().get(reverse('menu')), 'Producto renombrado')
        self.assertNotIn(self.producto.pk, [p['id'] for p in self.client.get(reverse('api_productos')).json()])
        self.assertNotContains(caja.get(reverse('inicio')), f'name="producto_{self.producto.pk}"')
        self.assertNotContains(caja.get(reverse('caja')), f'name="producto_{self.producto.pk}"')
        for detalle in detalles:
            if detalle['producto_id'] == self.producto.pk:
                detalle['producto_id'] = None
        self.assertEqual(Pedido.objects.values().get(), antes)
        self.assertEqual(list(DetallePedido.objects.order_by('pk').values()), detalles)
        self.assertEqual(list(HistorialPedido.objects.order_by('pk').values()), historial)
        self.assertEqual(tabla_comprobante(), tabla_antes)
        cocina = Client()
        cocina.force_login(self.usuarios['Cocina'])
        for ruta in ('inicio', 'cocina'):
            pantalla = cocina.get(reverse(ruta))
            self.assertContains(pantalla, 'Producto libre')
            self.assertContains(pantalla, 'Cantidad: 2')
            self.assertNotContains(pantalla, 'Producto renombrado')
        comprobante = caja.get(url_comprobante)
        self.assertContains(comprobante, '$6.500')
        self.assertContains(comprobante, 'Producto libre')
        self.assertContains(comprobante, 'Combo libre')

    def test_combo_vendido_y_producto_se_eliminan_conservando_ventas_composicion_y_comprobante(self):
        pedido = self.cobrar({('combo', self.combo.pk): 2, ('producto', self.componente.pk): 1})
        antes = Pedido.objects.values().get(pk=pedido.pk)
        detalles = list(DetallePedido.objects.order_by('pk').values())
        historial = list(HistorialPedido.objects.order_by('pk').values())
        caja = Client()
        caja.force_login(self.usuarios['Caja'])
        url = reverse('comprobante', args=[pedido.pk])
        def tabla_comprobante():
            return caja.get(url).content.decode().split('<table class="caja-tabla">')[1].split('</table>')[0]
        tabla_antes = tabla_comprobante()
        Combo.objects.filter(pk=self.combo.pk).update(nombre='Combo renombrado', precio=9000)
        Producto.objects.filter(pk=self.componente.pk).update(nombre='Componente actual', precio=7000)
        productos_antes = list(Producto.objects.order_by('pk').values())
        respuesta = self.client.post(self.url('combo', self.combo), follow=True)
        self.assertContains(respuesta, 'Combo eliminado correctamente')
        self.assertFalse(Combo.objects.filter(pk=self.combo.pk).exists())
        self.assertFalse(ComboProducto.objects.filter(combo_id=self.combo.pk).exists())
        self.assertEqual(list(Producto.objects.order_by('pk').values()), productos_antes)
        self.assertNotContains(respuesta, 'Combo renombrado')
        self.assertNotContains(Client().get(reverse('menu')), 'Combo renombrado')
        self.assertNotContains(caja.get(reverse('inicio')), f'name="combo_{self.combo.pk}"')
        for detalle in detalles:
            if detalle['combo_id'] == self.combo.pk:
                detalle['combo_id'] = None
        self.assertEqual(list(DetallePedido.objects.order_by('pk').values()), detalles)
        self.assertEqual(tabla_comprobante(), tabla_antes)
        self.assertContains(self.client.post(self.url('producto', self.componente), follow=True), 'Producto eliminado correctamente')
        self.assertFalse(Producto.objects.filter(pk=self.componente.pk).exists())
        for detalle in detalles:
            if detalle['producto_id'] == self.componente.pk:
                detalle['producto_id'] = None
        self.assertEqual(list(DetallePedido.objects.order_by('pk').values()), detalles)
        self.assertEqual(Pedido.objects.values().get(pk=pedido.pk), antes)
        self.assertEqual(list(HistorialPedido.objects.order_by('pk').values()), historial)
        self.assertEqual(tabla_comprobante(), tabla_antes)
        self.assertEqual(pedido.total, 6000)
        cocina = Client()
        cocina.force_login(self.usuarios['Cocina'])
        pantalla = cocina.get(reverse('inicio'))
        self.assertContains(pantalla, 'Combo libre')
        self.assertContains(pantalla, 'Cantidad: 2')
        self.assertContains(pantalla, 'Por combo: 2 × Componente')
        self.assertNotContains(pantalla, 'Componente actual')
        self.assertNotIn(self.componente.pk, [p['id'] for p in self.client.get(reverse('api_productos')).json()])

    def test_editar_combo_vendido_permite_un_componente_pero_no_cero(self):
        ComboProducto.objects.create(combo=self.combo, producto=self.producto, cantidad=1)
        pedido = self.cobrar({('combo', self.combo.pk): 1})
        antes = list(pedido.detalles.values())
        lineas = list(self.combo.detalles.order_by('pk'))
        datos = {'nombre': self.combo.nombre, 'precio': str(self.combo.precio), 'disponible': 'on',
                 'productos-TOTAL_FORMS': '2', 'productos-INITIAL_FORMS': '2'}
        for i, linea in enumerate(lineas):
            datos.update({f'productos-{i}-id': str(linea.pk), f'productos-{i}-producto': str(linea.producto_id),
                          f'productos-{i}-cantidad': str(linea.cantidad)})
        datos['productos-1-DELETE'] = 'on'
        editar = reverse('combo_editar', args=[self.combo.pk])
        respuesta = self.client.post(editar, datos)
        self.assertRedirects(respuesta, reverse('gerencia') + '#combos')
        self.assertEqual(list(self.combo.detalles.values_list('producto_id', 'cantidad')), [(self.componente.pk, 2)])
        self.assertEqual(list(pedido.detalles.values()), antes)
        restante = self.combo.detalles.get()
        respuesta = self.client.post(editar, {
            'nombre': self.combo.nombre, 'precio': str(self.combo.precio), 'disponible': 'on',
            'productos-TOTAL_FORMS': '1', 'productos-INITIAL_FORMS': '1',
            'productos-0-id': str(restante.pk), 'productos-0-producto': str(restante.producto_id),
            'productos-0-cantidad': '2', 'productos-0-DELETE': 'on',
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context['detalles'].non_form_errors())
        self.assertEqual(self.combo.detalles.count(), 1)
        self.assertEqual(list(pedido.detalles.values()), antes)

    def test_al_eliminar_un_combo_el_producto_sigue_protegido_si_pertenece_a_otro(self):
        otro = Combo.objects.create(nombre='Otro combo', precio=2000)
        ComboProducto.objects.create(combo=otro, producto=self.componente, cantidad=1)
        pedido = self.cobrar({('combo', self.combo.pk): 1})
        self.assertContains(self.client.post(self.url('combo', self.combo), follow=True), 'Combo eliminado correctamente')
        respuesta = self.client.post(self.url('producto', self.componente), follow=True)
        self.assertContains(respuesta, f'«Otro combo» (#{otro.pk})')
        self.assertTrue(Producto.objects.filter(pk=self.componente.pk).exists())
        self.assertIsNone(pedido.detalles.get().combo_id)

    def test_articulo_distinto_con_el_mismo_nombre_no_se_confunde_con_el_vendido(self):
        self.cobrar({('producto', self.producto.pk): 1})
        otro = Producto.objects.create(nombre=self.producto.nombre, categoria='plato', precio=2000)
        self.assertRedirects(self.client.post(self.url('producto', otro)), reverse('gerencia') + '#productos')
        self.assertFalse(Producto.objects.filter(pk=otro.pk).exists())
        self.assertTrue(Producto.objects.filter(pk=self.producto.pk).exists())

    def test_venta_antigua_sin_referencias_no_se_identifica_por_el_nombre(self):
        pedido = Pedido.objects.create(cajero=self.usuarios['Caja'], total=1000)
        detalle = DetallePedido.objects.create(pedido=pedido, nombre='Nombre anterior diferente',
            cantidad=1, precio_unitario=1000)
        antes = DetallePedido.objects.values().get(pk=detalle.pk)
        respuesta = self.client.post(self.url('producto', self.producto), follow=True)
        self.assertContains(respuesta, 'eliminado correctamente')
        self.assertFalse(Producto.objects.filter(pk=self.producto.pk).exists())
        self.assertEqual(DetallePedido.objects.values().get(pk=detalle.pk), antes)
        respuesta = self.client.post(self.url('combo', self.combo), follow=True)
        self.assertContains(respuesta, 'Combo eliminado correctamente')
        self.assertFalse(Combo.objects.filter(pk=self.combo.pk).exists())
        self.assertEqual(DetallePedido.objects.values().get(pk=detalle.pk), antes)

    def test_ventas_posteriores_a_confirmacion_se_conservan_y_combos_se_revalidan(self):
        self.client.get(self.url('producto', self.producto))
        pedido = self.cobrar({('producto', self.producto.pk): 1})
        self.assertContains(self.client.post(self.url('producto', self.producto), follow=True), 'eliminado correctamente')
        self.assertIsNone(pedido.detalles.get().producto_id)
        nuevo = Producto.objects.create(nombre='Agregado luego', categoria='bebida', precio=1500)
        self.client.get(self.url('producto', nuevo))
        ComboProducto.objects.create(combo=self.combo, producto=nuevo, cantidad=1)
        self.assertContains(self.client.post(self.url('producto', nuevo), follow=True), 'forma parte de un combo')

    def test_eliminar_dos_productos_vendidos_no_se_bloquea_por_detalles_ya_desvinculados(self):
        otro = Producto.objects.create(nombre='Segundo vendido', categoria='plato', precio=1000)
        pedido = self.cobrar({('producto', self.producto.pk): 1, ('producto', otro.pk): 1})
        for producto in (self.producto, otro):
            self.assertContains(self.client.post(self.url('producto', producto), follow=True), 'eliminado correctamente')
        self.assertEqual(pedido.detalles.count(), 2)
        self.assertTrue(all(d.producto_id is None for d in pedido.detalles.all()))
        pedido.refresh_from_db()
        self.assertEqual(pedido.total, 3000)
        self.assertEqual(HistorialPedido.objects.filter(pedido=pedido).count(), 1)

    def test_producto_vendido_en_combos_inactivos_enumera_nombres_ids_y_escapa_html(self):
        self.cobrar({('producto', self.componente.pk): 1})
        Combo.objects.filter(pk=self.combo.pk).update(disponible=False)
        otro = Combo.objects.create(nombre='<b>Segundo combo</b>', precio=2000, disponible=False)
        ComboProducto.objects.create(combo=otro, producto=self.componente, cantidad=1)
        antes = list(DetallePedido.objects.values())
        respuesta = self.client.post(self.url('producto', self.componente), follow=True)
        self.assertContains(respuesta, f'«{self.combo.nombre}» (#{self.combo.pk})')
        self.assertContains(respuesta, f'«&lt;b&gt;Segundo combo&lt;/b&gt;» (#{otro.pk})')
        self.assertNotContains(respuesta, '<b>Segundo combo</b>')
        self.assertContains(respuesta, 'Desactivar')
        self.assertTrue(Producto.objects.filter(pk=self.componente.pk).exists())
        self.assertEqual(list(DetallePedido.objects.values()), antes)

    def test_confirmacion_escapa_el_nombre_del_articulo(self):
        Producto.objects.filter(pk=self.producto.pk).update(nombre='<script>alert(1)</script>')
        respuesta = self.client.get(self.url('producto', self.producto))
        self.assertContains(respuesta, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(respuesta, '<script>alert(1)</script>')

    def test_permisos_y_csrf_protegen_confirmacion_y_post(self):
        for tipo, articulo in (('producto', self.producto), ('combo', self.combo)):
            url = self.url(tipo, articulo)
            for rol in ('Caja', 'Cocina'):
                self.client.force_login(self.usuarios[rol])
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url).status_code, 403)
            self.client.logout()
            self.assertRedirects(self.client.get(url), reverse('login') + '?next=' + url)
            self.assertRedirects(self.client.post(url), reverse('login') + '?next=' + url)
            cliente = Client(enforce_csrf_checks=True)
            cliente.force_login(self.usuarios['Gerencia'])
            self.assertEqual(cliente.post(url).status_code, 403)
            self.assertTrue(type(articulo).objects.filter(pk=articulo.pk).exists())
            cliente.get(url)
            self.assertEqual(cliente.post(url, {'csrfmiddlewaretoken': cliente.cookies['csrftoken'].value}).status_code, 302)

    def test_articulo_inexistente_devuelve_404_y_otros_metodos_no_borran(self):
        for tipo in ('producto', 'combo'):
            self.assertEqual(self.client.post(reverse(tipo + '_eliminar', args=[999999])).status_code, 404)
        self.assertEqual(self.client.delete(self.url('producto', self.producto)).status_code, 405)
        self.assertTrue(Producto.objects.filter(pk=self.producto.pk).exists())


class EliminacionProductoAnteriorTests(TransactionTestCase):
    def test_detalles_del_esquema_0003_siguen_legibles_tras_eliminar_combo_y_producto(self):
        destino = [('pedidos', '0003_pedidos_caja')]
        try:
            executor = MigrationExecutor(connection)
            executor.migrate(destino)
            antiguas = executor.loader.project_state(destino).apps
            Usuario = antiguas.get_model('auth', 'User')
            Grupo = antiguas.get_model('auth', 'Group')
            gerente = Usuario.objects.create(username='gerente_anterior')
            gerente.groups.add(Grupo.objects.get_or_create(name='Gerencia')[0])
            cajero = Usuario.objects.create(username='cajero_anterior')
            cajero.groups.add(Grupo.objects.get_or_create(name='Caja')[0])
            producto = antiguas.get_model('pedidos', 'Producto').objects.create(
                nombre='Nombre actual del catalogo', categoria='plato', precio=9000)
            combo = antiguas.get_model('pedidos', 'Combo').objects.create(nombre='Combo actual', precio=9000)
            antiguas.get_model('pedidos', 'ComboProducto').objects.create(combo_id=combo.pk, producto_id=producto.pk, cantidad=2)
            pedido = antiguas.get_model('pedidos', 'Pedido').objects.create(cajero_id=cajero.pk, total=9500)
            detalle = antiguas.get_model('pedidos', 'DetallePedido').objects.create(
                pedido_id=pedido.pk, producto_id=producto.pk, nombre='Nombre cobrado antes', cantidad=3, precio_unitario=1500)
            detalle_combo = antiguas.get_model('pedidos', 'DetallePedido').objects.create(
                pedido_id=pedido.pk, combo_id=combo.pk, nombre='Oferta cobrada antes', cantidad=2, precio_unitario=2500)
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
            self.client.force_login(get_user_model().objects.get(pk=gerente.pk))
            respuesta = self.client.post(reverse('combo_eliminar', args=[combo.pk]), follow=True)
            self.assertContains(respuesta, 'Combo eliminado correctamente')
            self.assertTrue(Producto.objects.filter(pk=producto.pk).exists())
            guardado_combo = DetallePedido.objects.get(pk=detalle_combo.pk)
            self.assertEqual((guardado_combo.combo_id, guardado_combo.nombre, guardado_combo.cantidad,
                              guardado_combo.precio_unitario, guardado_combo.composicion),
                             (None, 'Oferta cobrada antes', 2, 2500, ''))
            respuesta = self.client.post(reverse('producto_eliminar', args=[producto.pk]), follow=True)
            self.assertContains(respuesta, 'eliminado correctamente')
            guardado = DetallePedido.objects.get(pk=detalle.pk)
            self.assertEqual((guardado.producto_id, guardado.nombre, guardado.cantidad, guardado.precio_unitario, guardado.composicion),
                (None, 'Nombre cobrado antes', 3, 1500, ''))
            self.assertEqual(Pedido.objects.get(pk=pedido.pk).total, 9500)
            self.assertFalse(HistorialPedido.objects.exists())
            self.client.force_login(get_user_model().objects.get(pk=cajero.pk))
            comprobante = self.client.get(reverse('comprobante', args=[pedido.pk]))
            self.assertContains(comprobante, 'Nombre cobrado antes')
            self.assertContains(comprobante, 'Oferta cobrada antes')
            self.assertContains(comprobante, '$9.500')
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
