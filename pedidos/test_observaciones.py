import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from .models import Combo, ComboProducto, DetallePedido, Pedido, Producto
from .services import avanzar_pedido, cobrar_pedido, retirar_pedido


class ObservacionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cajero = get_user_model().objects.create_user(username='notas_caja')
        cls.cajero.groups.add(Group.objects.get(name='Caja'))
        cls.cocinero = get_user_model().objects.create_user(username='notas_cocina')
        cls.cocinero.groups.add(Group.objects.get(name='Cocina'))
        cls.producto = Producto.objects.create(nombre='Sopa', categoria='plato', precio=2500)
        cls.combo = Combo.objects.create(nombre='Oferta', precio=3000)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.producto, cantidad=2)

    def setUp(self):
        self.client.force_login(self.cajero)

    def datos(self, **extra):
        return {'codigo': str(uuid.uuid4()), f'producto_{self.producto.pk}': '2',
                f'combo_{self.combo.pk}': '1', **extra}

    def cocina(self):
        cliente = Client()
        cliente.force_login(self.cocinero)
        return cliente.get(reverse('cocina'))

    def test_nota_se_guarda_normalizada_y_solo_se_muestra_en_cocina(self):
        respuesta = self.client.post(reverse('caja'), self.datos(observaciones='  Sin sal, por favor.  '))
        pedido = Pedido.objects.get()
        self.assertRedirects(respuesta, reverse('comprobante', args=[pedido.pk]))
        self.assertEqual(pedido.observaciones, 'Sin sal, por favor.')
        self.assertEqual(pedido.total, 8000)
        self.assertContains(self.cocina(), 'Sin sal, por favor.')
        self.assertNotContains(Client().get(reverse('estado')), 'Sin sal, por favor.')
        comprobante = self.client.get(respuesta.url)
        self.assertNotContains(comprobante, 'Sin sal, por favor.')
        self.assertContains(comprobante, '$8.000')

    def test_sin_observacion_y_espacios_se_guardan_vacios_y_servicio_sigue_compatible(self):
        for campos in ({}, {'observaciones': ''}, {'observaciones': ' \n\t  '}, {'observaciones': ' ' * 300}):
            with self.subTest(campos=campos):
                self.client.post(reverse('caja'), self.datos(**campos))
        pedido = cobrar_pedido(self.cajero, uuid.uuid4(), {('producto', self.producto.pk): 1})
        self.assertEqual(pedido.observaciones, '')
        self.assertTrue(all(nota == '' for nota in Pedido.objects.values_list('observaciones', flat=True)))
        self.assertNotContains(self.cocina(), '>Observaciones<')

    def test_250_caracteres_se_aceptan_y_251_conservan_el_borrador_con_error(self):
        self.client.post(reverse('caja'), self.datos(observaciones='á' * 250))
        self.assertEqual(Pedido.objects.get().observaciones, 'á' * 250)
        datos = self.datos(observaciones='á' * 251)
        respuesta = self.client.post(reverse('caja'), datos)
        self.assertEqual(respuesta.status_code, 200)
        form = respuesta.context['form']
        self.assertEqual(form.errors.as_data()['observaciones'][0].code, 'max_length')
        self.assertEqual(form['observaciones'].value(), datos['observaciones'])
        self.assertEqual(form['codigo'].value(), datos['codigo'])
        self.assertEqual(form[f'producto_{self.producto.pk}'].value(), '2')
        self.assertEqual(form[f'combo_{self.combo.pk}'].value(), '1')
        self.assertContains(respuesta, 'id="observaciones-errores"')
        self.assertContains(respuesta, 'maxlength="250"')
        self.assertEqual(Pedido.objects.count(), 1)

    def test_servicio_valida_limite_y_normaliza_sin_guardar_parcialmente(self):
        seleccion = {('producto', self.producto.pk): 1}
        with self.assertRaises(ValidationError) as error:
            cobrar_pedido(self.cajero, uuid.uuid4(), seleccion, observaciones='x' * 251)
        self.assertIn('observaciones', error.exception.message_dict)
        self.assertFalse(Pedido.objects.exists())
        self.assertFalse(DetallePedido.objects.exists())
        pedido = cobrar_pedido(self.cajero, uuid.uuid4(), seleccion, observaciones='  ' + 'x' * 250 + '  ')
        self.assertEqual(pedido.observaciones, 'x' * 250)

    def test_reenvio_con_otra_nota_no_duplica_ni_reemplaza_la_original(self):
        datos = self.datos(observaciones='Sin cebolla')
        primera = self.client.post(reverse('caja'), datos)
        pedido = Pedido.objects.get()
        detalles = list(pedido.detalles.values())
        datos['observaciones'] = 'Con cebolla'
        segunda = self.client.post(reverse('caja'), datos)
        self.assertEqual(primera.url, segunda.url)
        mismo = cobrar_pedido(self.cajero, pedido.codigo, {('producto', self.producto.pk): 1})
        self.assertEqual(mismo.observaciones, 'Sin cebolla')
        pedido.refresh_from_db()
        self.assertEqual(pedido.observaciones, 'Sin cebolla')
        self.assertEqual(pedido.total, 8000)
        self.assertEqual(Pedido.objects.count(), 1)
        self.assertEqual(list(pedido.detalles.values()), detalles)

    def test_html_de_nota_se_muestra_escapado(self):
        nota = '<img src=x onerror=alert(1)>'
        respuesta = self.client.post(reverse('caja'), self.datos(observaciones=nota))
        self.assertEqual(Pedido.objects.get().observaciones, nota)
        cocina = self.cocina()
        self.assertContains(cocina, '&lt;img src=x onerror=alert(1)&gt;')
        self.assertNotContains(cocina, '<img')
        self.assertNotContains(Client().get(reverse('estado')), '&lt;img')
        self.assertNotContains(self.client.get(respuesta.url), '&lt;img')

    def test_preparar_y_retirar_conserva_nota_y_precios(self):
        pedido = cobrar_pedido(self.cajero, uuid.uuid4(), {('combo', self.combo.pk): 2}, observaciones='Sin sal')
        avanzar_pedido(self.cocinero, pedido, Pedido.Estado.EN_COCINA)
        self.assertContains(self.cocina(), 'Sin sal')
        avanzar_pedido(self.cocinero, pedido, Pedido.Estado.EN_PREPARACION)
        retirar_pedido(self.cajero, pedido)
        pedido.refresh_from_db()
        self.assertEqual(pedido.observaciones, 'Sin sal')
        self.assertEqual(pedido.total, 6000)
        self.assertEqual(pedido.estado, Pedido.Estado.RETIRADO)


class ObservacionesMigrationTests(TransactionTestCase):
    def test_pedido_anterior_conserva_datos_y_observacion_vacia(self):
        anterior = [('pedidos', '0006_pedido_retirado')]
        nueva = [('pedidos', '0007_pedido_observaciones')]
        executor = MigrationExecutor(connection)
        try:
            executor.migrate(anterior)
            anteriores = executor.loader.project_state(anterior).apps
            usuario = anteriores.get_model('auth', 'User').objects.create(username='nota_anterior')
            modelo = anteriores.get_model('pedidos', 'Pedido')
            self.assertNotIn('observaciones', [campo.name for campo in modelo._meta.fields])
            pedido = modelo.objects.create(cajero=usuario, total=6000, estado='listo')
            detalle = anteriores.get_model('pedidos', 'DetallePedido').objects.create(
                pedido=pedido, nombre='Oferta anterior', cantidad=2, precio_unitario=3000,
                composicion='2 × Sopa')
            MigrationExecutor(connection).migrate(nueva)
            actual = Pedido.objects.get(pk=pedido.pk)
            self.assertEqual(actual.observaciones, '')
            self.assertEqual((actual.estado, actual.total, actual.creado_en, actual.codigo, actual.listo_en),
                             ('listo', 6000, pedido.creado_en, pedido.codigo, None))
            actual_detalle = DetallePedido.objects.get(pk=detalle.pk)
            self.assertEqual((actual_detalle.cantidad, actual_detalle.precio_unitario, actual_detalle.composicion),
                             (2, 3000, '2 × Sopa'))
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
