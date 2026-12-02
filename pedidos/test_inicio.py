from datetime import datetime, timezone
import secrets
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Pedido


class PrimerAccesoLoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = secrets.token_urlsafe(24)
        cls.usuarios = {}
        for rol in ('Caja', 'Gerencia', 'Cocina'):
            user = get_user_model().objects.create_user(
                username='primer_' + rol.lower(), password=cls.password)
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user

    def entrar(self, rol, next_url=None):
        self.client = Client(enforce_csrf_checks=True)
        form = self.client.get(reverse('login'), {'next': next_url} if next_url else {})
        self.assertContains(form, 'name="next"')
        self.assertContains(form, 'name="csrfmiddlewaretoken"')
        return self.client.post(reverse('login'), {
            'username': self.usuarios[rol].username, 'password': self.password,
            'next': form.context['next'],
            'csrfmiddlewaretoken': self.client.cookies['csrftoken'].value,
        }, follow=True)

    def test_caja_y_gerencia_ven_su_panel_al_enviar_el_login_sin_next(self):
        for rol, plantilla, contenido in (
            ('Caja', 'pedidos/caja.html', 'id="form-caja"'),
            ('Gerencia', 'pedidos/inicio_gerencia.html', 'id="total-cobrado"'),
        ):
            with self.subTest(rol=rol):
                response = self.entrar(rol)
                self.assertEqual(response.redirect_chain, [(reverse('inicio'), 302)])
                self.assertEqual(response.wsgi_request.resolver_match.url_name, 'inicio')
                self.assertEqual(response.wsgi_request.user.pk, self.usuarios[rol].pk)
                self.assertTemplateUsed(response, plantilla)
                self.assertContains(response, contenido)
                self.assertNotContains(response, 'Sesión iniciada')

    def test_cocina_abre_el_panel_directamente_al_iniciar_sesion(self):
        response = self.entrar('Cocina')
        self.assertEqual(response.redirect_chain, [(reverse('inicio'), 302)])
        self.assertEqual(response.wsgi_request.resolver_match.url_name, 'inicio')
        self.assertTemplateUsed(response, 'pedidos/cocina.html')
        self.assertContains(response, 'id="pedidos-vivos"')
        self.assertNotContains(response, 'Sesión iniciada')
        self.assertNotContains(response, 'Ver pedidos de cocina')
        self.assertNotContains(response, 'href="' + reverse('cocina') + '"')
        self.assertNotContains(response, 'id="total-cobrado"')

    def test_next_interno_del_formulario_tiene_prioridad(self):
        for rol, destino, plantilla in (
            ('Caja', reverse('caja_retiros'), 'pedidos/retiros.html'),
            ('Gerencia', reverse('historial') + '?operacion=cobro', 'pedidos/gerencia_historial.html'),
            ('Cocina', reverse('cocina'), 'pedidos/cocina.html'),
        ):
            with self.subTest(rol=rol):
                response = self.entrar(rol, destino)
                self.assertEqual(response.redirect_chain, [(destino, 302)])
                self.assertTemplateUsed(response, plantilla)
                self.assertEqual(response.status_code, 200)

    def test_next_externo_se_rechaza_y_abre_el_inicio_del_rol(self):
        for rol in ('Caja', 'Gerencia'):
            for destino in ('https://example.com/', '//example.com/'):
                with self.subTest(rol=rol, destino=destino):
                    response = self.entrar(rol, destino)
                    self.assertEqual(response.redirect_chain, [(reverse('inicio'), 302)])
                    self.assertEqual(response.wsgi_request.resolver_match.url_name, 'inicio')

    def test_next_interno_no_elude_los_permisos(self):
        for rol, destino in (('Caja', reverse('gerencia')), ('Cocina', reverse('caja'))):
            with self.subTest(rol=rol):
                response = self.entrar(rol, destino)
                self.assertEqual(response.redirect_chain, [(destino, 302)])
                self.assertTemplateUsed(response, '403.html')
                self.assertEqual(response.status_code, 403)


class InicioRolesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for rol in ('Gerencia', 'Caja', 'Cocina'):
            user = get_user_model().objects.create_user(username='inicio_' + rol.lower())
            user.groups.add(Group.objects.get(name=rol))
            cls.usuarios[rol] = user
        cls.usuarios['SinRol'] = get_user_model().objects.create_user(
            username='inicio_sin_rol', is_staff=True, is_superuser=True)
        cls.ahora = datetime(2026, 12, 2, 15, tzinfo=timezone.utc)
        with patch('django.utils.timezone.now', return_value=cls.ahora):
            Pedido.objects.create(cajero=cls.usuarios['Caja'], total=4200)

    def inicio(self, datos=None, follow=False):
        with patch('django.utils.timezone.now', return_value=self.ahora):
            return self.client.get(reverse('inicio'), datos or {}, follow=follow)

    def test_gerencia_recibe_resumen_en_inicio_y_calendario_permanece_alli(self):
        self.client.force_login(self.usuarios['Gerencia'])
        response = self.inicio()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.resolver_match.url_name, 'inicio')
        self.assertTemplateUsed(response, 'pedidos/inicio_gerencia.html')
        self.assertTemplateUsed(response, 'pedidos/partials/resumen_gerencia.html')
        self.assertEqual(response.context['total_cobrado'], 4200)
        self.assertEqual(response.context['pedidos_cobrados'], 1)
        self.assertContains(response, 'href="' + reverse('gerencia') + '"')
        self.assertNotContains(response, 'id="productos"')
        anterior = self.inicio({'fecha': '2026-12-01', 'mes': '2026-11'})
        self.assertEqual(anterior.wsgi_request.resolver_match.url_name, 'inicio')
        self.assertEqual(anterior.context['total_cobrado'], 0)
        self.assertContains(anterior, 'href="?fecha=')

    def test_otros_roles_no_consultan_ventas_aun_con_parametros(self):
        for rol in ('Caja', 'Cocina', 'SinRol'):
            self.client.force_login(self.usuarios[rol])
            for parametros in ({'fecha': '2026-12-02', 'mes': '2026-11'}, {'fecha': 'invalida'}):
                with self.subTest(rol=rol, parametros=parametros), CaptureQueriesContext(connection) as consultas:
                    response = self.inicio(parametros, follow=True)
                    if rol == 'Caja':
                        self.assertContains(response, 'id="form-caja"')
                    elif rol == 'Cocina':
                        self.assertTemplateUsed(response, 'pedidos/cocina.html')
                        self.assertContains(response, 'id="pedidos-vivos"')
                    else:
                        self.assertRedirects(response, reverse('login'))
                        self.assertContains(response, 'Sesión iniciada')
                    self.assertNotContains(response, 'id="total-cobrado"')
                    self.assertNotContains(response, 'id="resumen-semana"')
                self.assertTrue(all('sum(' not in q['sql'].lower() for q in consultas))
                if rol == 'SinRol':
                    self.assertTrue(all('pedidos_pedido' not in q['sql'].lower() for q in consultas))

    def test_visitante_no_consulta_ventas_con_parametros(self):
        with CaptureQueriesContext(connection) as consultas:
            response = self.inicio({'fecha': '2026-12-02', 'mes': '2026-11'}, follow=True)
        self.assertRedirects(response, reverse('login'))
        self.assertContains(response, 'Iniciar sesión')
        self.assertNotContains(response, 'id="total-cobrado"')
        self.assertTrue(all('pedidos_pedido' not in q['sql'].lower() for q in consultas))

    def test_catalogo_separado_no_incluye_resumen_y_tiene_navegacion(self):
        self.client.force_login(self.usuarios['Gerencia'])
        response = self.client.get(reverse('gerencia'))
        self.assertContains(response, 'Catálogo y equipo')
        self.assertContains(response, 'id="productos"')
        self.assertNotContains(response, 'id="total-cobrado"')
        self.assertNotContains(response, 'id="resumen-semana"')
        self.assertContains(response, 'href="' + reverse('inicio') + '"')

    def test_inicio_de_caja_separa_compra_y_retiros(self):
        self.client.force_login(self.usuarios['Caja'])
        inicio = self.inicio(follow=True)
        self.assertEqual(inicio.wsgi_request.resolver_match.url_name, 'inicio')
        self.assertTemplateUsed(inicio, 'pedidos/caja.html')
        self.assertContains(inicio, 'id="form-caja"')
        self.assertNotContains(inicio, 'id="pedidos-listos-caja"')
        self.assertContains(inicio, 'href="' + reverse('caja_retiros') + '"')
        caja = self.client.get(reverse('caja'))
        self.assertContains(caja, 'id="form-caja"')
        self.assertContains(caja, 'Confirmar pago')
        self.assertNotContains(caja, 'id="pedidos-listos-caja"')
        retiros = self.client.get(reverse('caja_retiros'))
        self.assertContains(retiros, 'id="pedidos-listos-caja"')
        self.assertContains(retiros, 'Listos para retirar')
        self.assertNotContains(retiros, 'id="form-caja"')
        self.assertContains(retiros, 'pedidos/js/retiros.js')
        self.assertEqual(reverse('caja_retirar_pedido', args=[1]), '/caja/pedidos/1/retirar/')
