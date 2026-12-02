import csv
import io
import uuid
from datetime import date, datetime, timezone as datetime_timezone
from unittest.mock import patch

import pytz
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Combo, ComboProducto, Pedido, Producto
from .services import cobrar_pedido


class ResumenGerenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            user = get_user_model().objects.create_user(username='resumen_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user
        cls.producto = Producto.objects.create(nombre='Sopa', categoria='plato', precio=1000)
        cls.bebida = Producto.objects.create(nombre='Jugo', categoria='bebida', precio=1500)
        cls.combo = Combo.objects.create(nombre='Oferta', precio=2500)
        ComboProducto.objects.create(combo=cls.combo, producto=cls.producto, cantidad=2)
        cls.chile = pytz.timezone('America/Santiago')
        cls.ahora = datetime(2026, 12, 1, 15, tzinfo=datetime_timezone.utc)

    def setUp(self):
        self.client.force_login(self.usuarios['Gerencia'])

    def consultar(self, datos=None):
        with patch('django.utils.timezone.now', return_value=self.ahora):
            return self.client.get(reverse('inicio'), datos or {})

    def descargar_csv(self, datos=None):
        with patch('django.utils.timezone.now', return_value=self.ahora):
            return self.client.get(reverse('resumen_ventas_csv'), datos or {})

    def filas_csv(self, respuesta):
        self.assertEqual(respuesta.status_code, 200)
        return list(csv.reader(io.StringIO(respuesta.content.decode('utf-8-sig'))))

    def pedido(self, instante, seleccion=None, estado=Pedido.Estado.EN_COCINA):
        pedido = cobrar_pedido(self.usuarios['Caja'], uuid.uuid4(),
            seleccion or {('producto', self.producto.pk): 1})
        Pedido.objects.filter(pk=pedido.pk).update(creado_en=instante, estado=estado)
        return pedido

    def semana_conocida(self):
        self.pedido(self.chile.localize(datetime(2026, 11, 29, 12)), {('producto', self.producto.pk): 2})
        self.pedido(self.chile.localize(datetime(2026, 11, 30, 12)),
            {('combo', self.combo.pk): 1, ('producto', self.producto.pk): 1}, Pedido.Estado.RETIRADO)
        self.pedido(self.chile.localize(datetime(2026, 11, 30, 18)), {('producto', self.bebida.pk): 3})
        self.pedido(self.chile.localize(datetime(2026, 12, 1, 12)), {('combo', self.combo.pk): 2})
        Producto.objects.filter(pk=self.producto.pk).update(precio=9999)

    def test_abre_hoy_en_chile_y_enlaza_el_catalogo(self):
        self.semana_conocida()
        response = self.consultar()
        self.assertEqual(response.context['fecha_seleccionada'], date(2026, 12, 1))
        self.assertEqual(response.context['total_cobrado'], 5000)
        self.assertEqual(response.context['pedidos_cobrados'], 1)
        self.assertContains(response, 'Hoy · parcial')
        self.assertContains(response, 'Ver catálogo')
        self.assertContains(response, 'href="' + reverse('gerencia') + '"')
        self.assertNotContains(response, 'id="productos"')
        self.assertEqual(Pedido.objects.count(), 4)

    def test_total_guardado_incluye_retirado_y_no_duplica_por_detalles(self):
        self.semana_conocida()
        response = self.consultar({'fecha': '2026-11-30'})
        self.assertEqual(response.context['total_cobrado'], 8000)
        self.assertEqual(response.context['pedidos_cobrados'], 2)
        self.assertEqual(response.context['promedio_por_pedido'], 4000)
        self.assertEqual(response.context['pedidos_retirados'], 1)
        self.assertEqual([p.total for p in response.context['cobros_recientes']], [4500, 3500])
        self.assertContains(response, '$8.000')
        self.assertNotContains(response, 'Hoy · parcial')

    def test_semana_cruza_de_mes_y_rellena_ceros(self):
        self.semana_conocida()
        serie = self.consultar().context['serie_semanal']
        self.assertEqual([dia['fecha'] for dia in serie],
            [date(2026, 11, n) for n in range(25, 31)] + [date(2026, 12, 1)])
        self.assertEqual([dia['total'] for dia in serie], [0, 0, 0, 0, 2000, 8000, 5000])

    def test_dia_sin_ventas_muestra_ceros_y_se_puede_seleccionar(self):
        self.semana_conocida()
        response = self.consultar({'fecha': '2026-11-28'})
        self.assertEqual(response.context['total_cobrado'], 0)
        self.assertEqual(response.context['pedidos_cobrados'], 0)
        self.assertEqual(response.context['promedio_por_pedido'], 0)
        self.assertEqual(response.context['pedidos_retirados'], 0)
        self.assertEqual(list(response.context['cobros_recientes']), [])
        self.assertContains(response, 'No hay cobros en la fecha seleccionada.')
        self.assertContains(response, '$0')
        self.assertTrue(all(dia['total'] == 0 for dia in response.context['serie_semanal']))
        self.assertContains(response, 'data-fecha="2026-11-28"')
        self.assertContains(response, 'aria-current="date"')

    def test_limites_de_medianoche_chilena_incluyen_inicio_y_excluyen_fin(self):
        pedidos = []
        for instante in ('2026-11-30T02:59:59+00:00', '2026-11-30T03:00:00+00:00',
                         '2026-12-01T02:59:59.999999+00:00', '2026-12-01T03:00:00+00:00'):
            pedidos.append(self.pedido(datetime.fromisoformat(instante), estado=Pedido.Estado.RETIRADO))
        with timezone.override('UTC'):
            response = self.consultar({'fecha': '2026-11-30'})
        self.assertEqual(response.context['total_cobrado'], 2000)
        self.assertEqual(response.context['pedidos_cobrados'], 2)
        self.assertEqual(response.context['promedio_por_pedido'], 1000)
        self.assertEqual(response.context['pedidos_retirados'], 2)
        self.assertEqual(list(response.context['cobros_recientes']), [pedidos[2], pedidos[1]])
        self.assertContains(response, '>23:59</time>')
        self.assertContains(response, '>00:00</time>')

    def test_recientes_solo_cinco_del_dia_y_orden_estable_con_estado_actual(self):
        pedidos = []
        for numero, hora in enumerate((9, 10, 11, 12, 12, 12, 13), start=1):
            pedidos.append(self.pedido(self.chile.localize(datetime(2026, 11, 30, hora)),
                {('producto', self.producto.pk): numero}))
        for pedido in (pedidos[0], pedidos[3], pedidos[6]):
            Pedido.objects.filter(pk=pedido.pk).update(estado=Pedido.Estado.RETIRADO)
            pedido.refresh_from_db()
        self.pedido(self.chile.localize(datetime(2026, 11, 29, 23, 59)), estado=Pedido.Estado.RETIRADO)
        Producto.objects.filter(pk=self.producto.pk).update(precio=9999)
        response = self.consultar({'fecha': '2026-11-30'})
        self.assertEqual(response.context['total_cobrado'], 28000)
        self.assertEqual(response.context['pedidos_cobrados'], 7)
        self.assertEqual(response.context['promedio_por_pedido'], 4000)
        self.assertEqual(response.context['pedidos_retirados'], 3)
        self.assertEqual(list(response.context['cobros_recientes']), list(reversed(pedidos[2:])))
        self.assertContains(response, '<tr data-pedido=', count=5)
        self.assertContains(response, 'Retirado')
        self.assertContains(response, '$7.000')
        self.assertNotContains(response, f'<th scope="row">#{pedidos[0].pk:04d}</th>')

    def test_promedio_redondea_al_peso_mas_cercano(self):
        instante = self.chile.localize(datetime(2026, 11, 30, 12))
        self.pedido(instante)
        Producto.objects.filter(pk=self.producto.pk).update(precio=1001)
        self.pedido(instante)
        response = self.consultar({'fecha': '2026-11-30'})
        self.assertEqual(response.context['total_cobrado'], 2001)
        self.assertEqual(response.context['promedio_por_pedido'], 1001)
        self.assertContains(response, 'id="promedio-por-pedido" class="resumen-valor mb-0">$1.001</p>')
        self.assertEqual(self.filas_csv(self.descargar_csv({'fecha': '2026-11-30'}))[1],
                         ['2026-11-30', '2001', '2', '1001', '0'])

    def test_csv_coincide_con_tarjetas_para_dia_con_ventas_y_dia_vacio(self):
        self.semana_conocida()
        for fecha in ('2026-11-30', '2026-11-28'):
            with self.subTest(fecha=fecha):
                pantalla = self.consultar({'fecha': fecha})
                respuesta = self.descargar_csv({'fecha': fecha})
                filas = self.filas_csv(respuesta)
                self.assertEqual(len(filas), 2)
                self.assertEqual(filas[0], ['Fecha', 'Total cobrado', 'Pedidos cobrados',
                    'Promedio por pedido', 'Pedidos del día ya retirados'])
                self.assertEqual(filas[1], [fecha] + [str(pantalla.context[campo]) for campo in
                    ('total_cobrado', 'pedidos_cobrados', 'promedio_por_pedido', 'pedidos_retirados')])
                self.assertEqual(respuesta['Content-Type'], 'text/csv; charset=utf-8')
                self.assertEqual(respuesta['Content-Disposition'],
                    f'attachment; filename="resumen-ventas-{fecha}.csv"')
                self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertEqual(Pedido.objects.count(), 4)

    def test_csv_y_enlace_usan_fecha_seleccionada_aunque_se_explore_otro_mes(self):
        self.semana_conocida()
        pantalla = self.consultar({'fecha': '2026-11-30', 'mes': '2026-10'})
        self.assertContains(pantalla, 'Descargar resumen CSV')
        self.assertContains(pantalla, 'href="' + reverse('resumen_ventas_csv') + '?fecha=2026-11-30"')
        self.assertEqual(self.filas_csv(self.descargar_csv({'fecha': '2026-11-30', 'mes': '2026-10'}))[1],
                         ['2026-11-30', '8000', '2', '4000', '1'])

    def test_csv_respeta_limites_y_hoy_de_chile_con_zona_activa_utc(self):
        for instante in ('2026-11-30T02:59:59+00:00', '2026-11-30T03:00:00+00:00',
                         '2026-12-01T02:59:59.999999+00:00', '2026-12-01T03:00:00+00:00'):
            self.pedido(datetime.fromisoformat(instante), estado=Pedido.Estado.RETIRADO)
        with timezone.override('UTC'):
            filas = self.filas_csv(self.descargar_csv({'fecha': '2026-11-30'}))
        self.assertEqual(filas[1], ['2026-11-30', '2000', '2', '1000', '2'])
        with timezone.override('UTC'), patch('django.utils.timezone.now',
                return_value=datetime(2026, 12, 2, 2, 30, tzinfo=datetime_timezone.utc)):
            respuesta = self.client.get(reverse('resumen_ventas_csv'))
        self.assertEqual(self.filas_csv(respuesta)[1], ['2026-12-01', '1000', '1', '1000', '1'])

    def test_csv_rechaza_fecha_invalida_futura_y_parametros_repetidos(self):
        for datos in ({'fecha': 'ayer'}, {'fecha': '2026-02-30'}, {'fecha': '2026-12-02'},
                      {'fecha': '0001-01-01'}, {'mes': '2026-13'},
                      {'fecha': ['2026-11-30', '2026-12-01']}):
            with self.subTest(datos=datos):
                respuesta = self.descargar_csv(datos)
                self.assertEqual(respuesta.status_code, 400)
                self.assertNotIn('Content-Disposition', respuesta)

    def test_csv_es_solo_lectura_y_solo_para_gerencia_incluso_por_url_directa(self):
        url = reverse('resumen_ventas_csv')
        self.assertEqual(self.client.post(url).status_code, 405)
        for rol in ('Caja', 'Cocina'):
            self.client.force_login(self.usuarios[rol])
            respuesta = self.descargar_csv({'fecha': '2026-11-30'})
            self.assertEqual(respuesta.status_code, 403)
            self.assertTemplateUsed(respuesta, '403.html')
            self.assertNotIn('Content-Disposition', respuesta)
        self.client.logout()
        self.assertRedirects(self.client.get(url), reverse('login') + '?next=' + url)

    def test_dia_con_cambio_de_horario_no_necesita_medianoche_inexistente(self):
        for instante in ('2026-09-06T03:59:59+00:00', '2026-09-06T04:00:00+00:00',
                         '2026-09-07T02:59:59+00:00', '2026-09-07T03:00:00+00:00'):
            self.pedido(datetime.fromisoformat(instante))
        response = self.consultar({'fecha': '2026-09-06'})
        self.assertEqual(response.context['total_cobrado'], 2000)
        self.assertEqual(response.context['pedidos_cobrados'], 2)

    def test_hoy_no_se_confunde_con_la_fecha_utc(self):
        with timezone.override('UTC'), patch('django.utils.timezone.now',
                return_value=datetime(2026, 12, 2, 2, 30, tzinfo=datetime_timezone.utc)):
            response = self.client.get(reverse('inicio'))
        self.assertEqual(response.context['fecha_seleccionada'], date(2026, 12, 1))

    def test_explorar_mes_conserva_seleccion_y_futuro_esta_deshabilitado(self):
        self.semana_conocida()
        response = self.consultar({'fecha': '2026-11-30', 'mes': '2026-10'})
        self.assertEqual(response.context['fecha_seleccionada'], date(2026, 11, 30))
        self.assertEqual(response.context['mes_visible'], date(2026, 10, 1))
        self.assertEqual(response.context['total_cobrado'], 8000)
        actual = self.consultar()
        dias = [dia for semana in actual.context['semanas_calendario'] for dia in semana if dia]
        self.assertTrue(all(not dia['habilitado'] for dia in dias if dia['fecha'] > date(2026, 12, 1)))
        self.assertIsNone(actual.context['mes_siguiente'])
        self.assertNotContains(actual, 'href="?fecha=2026-12-02')

    def test_parametros_invalidos_o_futuros_no_generan_un_resumen(self):
        for datos in ({'fecha': 'ayer'}, {'fecha': '2026-02-30'}, {'fecha': '2026-12-02'},
                      {'mes': '2026-13'}, {'mes': '0000-01'}, {'mes': '2027-01'},
                      {'fecha': '0001-01-01'}, {'fecha': ['2026-11-30', '2026-12-01']}):
            with self.subTest(datos=datos):
                self.assertEqual(self.consultar(datos).status_code, 400)

    def test_resumen_solo_para_gerencia_y_solo_lectura(self):
        for rol in ('Caja', 'Cocina'):
            self.client.force_login(self.usuarios[rol])
            response = self.consultar()
            if rol == 'Caja':
                self.assertContains(response, 'id="form-caja"')
            else:
                self.assertContains(response, 'id="pedidos-vivos"')
            self.assertNotContains(response, 'id="total-cobrado"', status_code=response.status_code)
            for dato in ('id="promedio-por-pedido"', 'id="pedidos-retirados"', 'id="cobros-recientes"'):
                self.assertNotContains(response, dato, status_code=response.status_code)
            self.assertEqual(self.client.get(reverse('gerencia')).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.consultar(), reverse('login'))
        self.client.force_login(self.usuarios['Gerencia'])
        self.assertEqual(self.client.post(reverse('inicio')).status_code, 405)
