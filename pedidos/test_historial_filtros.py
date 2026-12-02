from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import HistorialPedido, Pedido


class HistorialFiltrosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            user = get_user_model().objects.create_user(username='filtros_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user
        cls.pedido = Pedido.objects.create(cajero=cls.usuarios['Caja'], total=2500)
        cls.otro = Pedido.objects.create(cajero=cls.usuarios['Caja'], total=3000)

    def setUp(self):
        self.client.force_login(self.usuarios['Gerencia'])
        self.url = reverse('historial')

    def registro(self, pedido=None, operacion='cobro', instante='2026-12-01T15:00:00+00:00'):
        registro = HistorialPedido.objects.create(pedido=pedido or self.pedido,
            usuario=self.usuarios['Cocina' if operacion == 'avance' else 'Caja'], operacion=operacion,
            estado_anterior='' if operacion == 'cobro' else Pedido.Estado.EN_COCINA,
            estado_nuevo=Pedido.Estado.EN_COCINA)
        HistorialPedido.objects.filter(pk=registro.pk).update(creado_en=datetime.fromisoformat(instante))
        return registro

    def ids(self, respuesta):
        return [registro.pk for registro in respuesta.context['operaciones']]

    def test_busqueda_es_por_numero_exacto_y_admite_ceros_iniciales(self):
        primero = self.registro()
        self.registro(self.otro)
        for numero in (str(self.pedido.pk), f'{self.pedido.pk:04d}'):
            with self.subTest(numero=numero):
                respuesta = self.client.get(self.url, {'pedido': numero})
                self.assertEqual(self.ids(respuesta), [primero.pk])
        respuesta = self.client.get(self.url, {'pedido': self.pedido.pk + 1000})
        self.assertEqual(self.ids(respuesta), [])

    def test_tipo_de_operacion_filtra_cobros_avances_y_retiros(self):
        for operacion in ('cobro', 'avance', 'retiro'):
            self.registro(operacion=operacion)
        for operacion in ('cobro', 'avance', 'retiro'):
            with self.subTest(operacion=operacion):
                respuesta = self.client.get(self.url, {'operacion': operacion})
                self.assertEqual([r.operacion for r in respuesta.context['operaciones']], [operacion])

    def test_fecha_usa_limites_de_chile_aunque_la_zona_activa_sea_utc(self):
        registros = [self.registro(instante=instante) for instante in (
            '2026-11-30T02:59:59+00:00', '2026-11-30T03:00:00+00:00',
            '2026-12-01T02:59:59.999999+00:00', '2026-12-01T03:00:00+00:00')]
        with timezone.override('UTC'):
            respuesta = self.client.get(self.url, {'fecha': '2026-11-30'})
        self.assertEqual(self.ids(respuesta), [registros[2].pk, registros[1].pk])

    def test_fecha_con_cambio_de_horario_de_verano(self):
        registros = [self.registro(instante=instante) for instante in (
            '2026-09-06T03:59:59+00:00', '2026-09-06T04:00:00+00:00',
            '2026-09-07T02:59:59+00:00', '2026-09-07T03:00:00+00:00')]
        respuesta = self.client.get(self.url, {'fecha': '2026-09-06'})
        self.assertEqual(self.ids(respuesta), [registros[2].pk, registros[1].pk])

    def test_pedido_fecha_y_tipo_son_combinables(self):
        esperado = self.registro(operacion='avance')
        self.registro(self.otro, operacion='avance')
        self.registro(operacion='cobro')
        self.registro(operacion='avance', instante='2026-11-30T15:00:00+00:00')
        respuesta = self.client.get(self.url, {'pedido': self.pedido.pk, 'fecha': '2026-12-01', 'operacion': 'avance'})
        self.assertEqual(self.ids(respuesta), [esperado.pk])

    def test_pagina_de_20_con_orden_estable_y_filtros_antes_de_paginar(self):
        esperados = [self.registro(operacion='avance') for _ in range(25)]
        for _ in range(22):
            self.registro(self.otro, operacion='retiro', instante='2026-12-02T15:00:00+00:00')
        filtros = {'pedido': str(self.pedido.pk), 'fecha': '2026-12-01', 'operacion': 'avance'}
        primera = self.client.get(self.url, filtros)
        self.assertEqual(self.ids(primera), [r.pk for r in reversed(esperados[5:])])
        self.assertEqual(primera.context['operaciones'].paginator.count, 25)
        self.assertEqual(primera.context['operaciones'].number, 1)
        self.assertContains(primera, 'Página 1 de 2')
        enlace = '?'+primera.context['consulta']+'&pagina=2'
        self.assertEqual(parse_qs(urlsplit(enlace).query), {**{k: [v] for k, v in filtros.items()}, 'pagina': ['2']})
        segunda = self.client.get(self.url + enlace)
        self.assertEqual(self.ids(segunda), [r.pk for r in reversed(esperados[:5])])
        self.assertEqual(segunda.context['operaciones'].number, 2)
        self.assertContains(segunda, 'Siguiente')
        self.assertNotContains(segunda, 'name="pagina"')
        nueva = self.client.get(self.url, {**filtros, 'operacion': 'cobro'})
        self.assertEqual(nueva.context['operaciones'].number, 1)

    def test_historial_vacio_y_busqueda_sin_coincidencias_son_distintos(self):
        vacio = self.client.get(self.url)
        self.assertContains(vacio, 'Todavía no hay operaciones registradas.')
        self.registro()
        sin_resultados = self.client.get(self.url, {'operacion': 'retiro'})
        self.assertContains(sin_resultados, 'No hay operaciones que coincidan con la búsqueda y los filtros.')
        self.assertNotContains(sin_resultados, 'Todavía no hay operaciones registradas.')
        self.assertContains(sin_resultados, 'Limpiar filtros')
        self.assertContains(self.client.get(self.url), f'#{self.pedido.pk:04d}')

    def test_parametros_invalidos_muestran_error_sin_resultados_parciales(self):
        self.registro()
        casos = ({'pedido': 'texto'}, {'pedido': '0'}, {'pedido': '-2'}, {'pedido': '1.5'},
                 {'pedido': '9' * 40}, {'fecha': 'ayer'}, {'fecha': '2026-02-30'}, {'operacion': 'eliminar'},
                 {'pedido': ['1', '2']}, {'fecha': ['2026-12-01', '2026-12-02']},
                 {'operacion': ['cobro', 'retiro']}, {'pagina': ['1', '2']})
        for datos in casos:
            with self.subTest(datos=datos):
                respuesta = self.client.get(self.url, datos)
                self.assertEqual(respuesta.status_code, 400)
                self.assertContains(respuesta, 'Revisa los filtros indicados.', status_code=400)
                self.assertNotContains(respuesta, '<tbody>', status_code=400)

    def test_pagina_invalida_muestra_error_y_no_devuelve_otra_pagina(self):
        self.registro()
        for pagina in ('texto', '0', '-1', '1.5', '2', ''):
            with self.subTest(pagina=pagina):
                respuesta = self.client.get(self.url, {'pagina': pagina})
                self.assertEqual(respuesta.status_code, 400)
                self.assertContains(respuesta, 'La página solicitada no es válida.', status_code=400)
                self.assertNotContains(respuesta, '<tbody>', status_code=400)

    def test_filtros_no_permiten_a_otros_roles_consultar_el_historial(self):
        self.registro()
        for rol in ('Caja', 'Cocina'):
            self.client.force_login(self.usuarios[rol])
            respuesta = self.client.get(self.url, {'pedido': self.pedido.pk, 'operacion': 'cobro'})
            self.assertEqual(respuesta.status_code, 403)
            self.assertTemplateUsed(respuesta, '403.html')
        self.client.logout()
        self.assertEqual(self.client.get(self.url, {'pagina': 2}).status_code, 302)
