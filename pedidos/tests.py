from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.forms import PasswordChangeForm
from django.test import Client, TestCase
from django.urls import reverse


class EstadoTests(TestCase):
    def test_estado_publico_muestra_las_dos_secciones_vacias(self):
        response = self.client.get('/estado/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reverse('estado'), '/estado/')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertTemplateUsed(response, 'pedidos/estado.html')
        self.assertTemplateUsed(response, 'base.html')
        for texto in (
            'Estado de pedidos', 'En preparación', 'Listos para retirar',
            'No hay pedidos en preparación', 'No hay pedidos listos para retirar',
        ):
            self.assertContains(response, texto)
        self.assertContains(response, 'Navegación pública')
        self.assertNotContains(response, 'Navegación principal')
        self.assertContains(response, '← Volver al inicio')
        self.assertContains(response, 'href="' + reverse('login') + '"')


class MenuTests(TestCase):
    def test_menu_publico_pendiente_y_enlaces_con_estado(self):
        response = self.client.get('/menu/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reverse('menu'), '/menu/')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertTemplateUsed(response, 'pedidos/menu.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'El menú aún no está disponible')
        self.assertContains(response, 'Estado de pedidos')
        self.assertContains(response, 'href="' + reverse('estado') + '"')
        self.assertNotContains(response, '<form')
        self.assertContains(response, 'Navegación pública')
        self.assertContains(response, 'aria-current="page"', count=1)
        self.assertContains(response, '← Volver al inicio')
        self.assertContains(response, 'href="' + reverse('login') + '"')
        self.assertNotContains(response, 'Ver estado de pedidos')
        estado = self.client.get(reverse('estado'))
        self.assertContains(estado, 'Menú')
        self.assertNotContains(estado, 'Ver menú')
        self.assertContains(estado, 'href="' + reverse('menu') + '"')

    def test_menu_es_solo_de_consulta(self):
        self.assertEqual(self.client.post(reverse('menu')).status_code, 405)


class AutenticacionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(
            username='prueba', password='ClaveLocal-2026!'
        )

    def test_inicio_y_formulario_login(self):
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('login'))
        response = self.client.get(reverse('login'))
        self.assertTemplateUsed(response, 'pedidos/login.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertNotContains(response, '<nav')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'Entrar como invitado')
        self.assertContains(response, 'href="' + reverse('menu') + '"')

    def test_login_valido_mantiene_la_sesion(self):
        response = self.client.post(
            reverse('login'),
            {'username': 'prueba', 'password': 'ClaveLocal-2026!'},
            follow=True,
        )
        self.assertRedirects(response, reverse('login'))
        self.assertEqual(self.client.session[SESSION_KEY], str(self.usuario.pk))
        self.assertContains(response, 'Usuario: prueba')
        self.assertContains(response, 'Cerrar sesión')

    def test_login_invalido_muestra_error_sin_autenticar(self):
        response = self.client.post(
            reverse('login'), {'username': 'prueba', 'password': 'incorrecta'}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_usuario_inactivo_no_puede_entrar(self):
        self.usuario.is_active = False
        self.usuario.save(update_fields=['is_active'])
        response = self.client.post(
            reverse('login'),
            {'username': 'prueba', 'password': 'ClaveLocal-2026!'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_login_no_redirige_a_un_sitio_externo(self):
        response = self.client.post(
            reverse('login'),
            {
                'username': 'prueba',
                'password': 'ClaveLocal-2026!',
                'next': 'https://example.com/',
            },
            follow=True,
        )
        self.assertRedirects(response, reverse('login'))

    def test_logout_cierra_la_sesion_y_vuelve_al_formulario(self):
        self.client.force_login(self.usuario)
        session_key = self.client.session.session_key
        response = self.client.post(reverse('logout'), follow=True)
        self.assertRedirects(response, reverse('login'))
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertContains(response, 'name="username"')
        self.assertNotContains(response, 'Cerrar sesión')
        anterior = Client()
        anterior.cookies['sessionid'] = session_key
        self.assertFalse(
            anterior.get(reverse('login')).wsgi_request.user.is_authenticated
        )

    def test_logout_no_cierra_la_sesion_con_get(self):
        self.client.force_login(self.usuario)
        response = self.client.get(reverse('logout'))
        self.assertEqual(response.status_code, 405)
        self.assertIn(SESSION_KEY, self.client.session)

    def test_login_y_logout_requieren_csrf(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse('login'),
            {'username': 'prueba', 'password': 'ClaveLocal-2026!'},
        )
        self.assertEqual(response.status_code, 403)
        client.get(reverse('login'))
        response = client.post(
            reverse('login'),
            {
                'username': 'prueba',
                'password': 'ClaveLocal-2026!',
                'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
            },
            follow=True,
        )
        self.assertRedirects(response, reverse('login'))
        perfil = client.get(reverse('perfil'))
        self.assertEqual(perfil.status_code, 200)
        self.assertContains(perfil, 'Navegación principal')
        self.assertContains(perfil, 'href="' + reverse('perfil') + '"')
        self.assertContains(perfil, 'action="' + reverse('logout') + '"')
        self.assertEqual(client.post(reverse('logout')).status_code, 403)
        self.assertIn(SESSION_KEY, client.session)
        response = client.post(
            reverse('logout'),
            {'csrfmiddlewaretoken': client.cookies['csrftoken'].value},
        )
        self.assertRedirects(response, reverse('login'))
        self.assertNotIn(SESSION_KEY, client.session)


class AccesoCocinaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.grupo_cocina = Group.objects.get(name='Cocina')
        cls.usuario_cocina = get_user_model().objects.create_user(
            username='cocinero', password='ClaveCocina-2026!'
        )
        cls.usuario_cocina.groups.add(cls.grupo_cocina)
        cls.usuario_sin_grupo = get_user_model().objects.create_user(
            username='sin_grupo', password='ClaveLocal-2026!'
        )

    def test_migracion_crea_los_tres_grupos(self):
        self.assertEqual(
            set(Group.objects.values_list('name', flat=True)),
            {'Caja', 'Cocina', 'Gerencia'},
        )

    def test_anonimo_es_redirigido_al_login(self):
        response = self.client.get(reverse('cocina'))
        self.assertRedirects(response, reverse('login') + '?next=/cocina/')

    def test_login_de_cocina_vuelve_al_panel_solicitado(self):
        response = self.client.post(
            reverse('login'),
            {
                'username': 'cocinero',
                'password': 'ClaveCocina-2026!',
                'next': reverse('cocina'),
            },
            follow=True,
        )
        self.assertRedirects(response, reverse('cocina'))
        self.assertTemplateUsed(response, 'pedidos/cocina.html')
        self.assertContains(response, 'Panel de cocina')
        self.assertEqual(self.client.get('/cocina/').status_code, 200)

    def test_usuario_sin_grupo_recibe_la_plantilla_403(self):
        self.client.force_login(self.usuario_sin_grupo)
        for debug in (True, False):
            with self.subTest(debug=debug), self.settings(DEBUG=debug):
                response = self.client.get('/cocina/')
                self.assertTemplateUsed(response, '403.html')
                self.assertContains(response, 'Acceso denegado', status_code=403)
                self.assertContains(
                    response,
                    'Tu cuenta no tiene permiso para entrar a esta página',
                    status_code=403,
                )
                self.assertContains(
                    response, 'href="' + reverse('inicio') + '"', status_code=403
                )

    def test_caja_y_gerencia_no_pueden_entrar_directamente(self):
        for nombre in ('Caja', 'Gerencia'):
            with self.subTest(grupo=nombre):
                self.usuario_sin_grupo.groups.set([Group.objects.get(name=nombre)])
                self.client.force_login(self.usuario_sin_grupo)
                response = self.client.get('/cocina/')
                self.assertEqual(response.status_code, 403)
                self.assertTemplateUsed(response, '403.html')

    def test_superusuario_sin_grupo_cocina_tampoco_puede_entrar(self):
        self.usuario_sin_grupo.is_staff = True
        self.usuario_sin_grupo.is_superuser = True
        self.usuario_sin_grupo.save(update_fields=['is_staff', 'is_superuser'])
        self.client.force_login(self.usuario_sin_grupo)
        self.assertEqual(self.client.get('/cocina/').status_code, 403)

    def test_panel_normal_muestra_las_dos_secciones_vacias(self):
        self.client.force_login(self.usuario_cocina)
        response = self.client.get(reverse('cocina'))
        self.assertTemplateUsed(response, 'base.html')
        for texto in ('En cocina', 'En preparación', 'No hay pedidos en cocina', 'No hay pedidos en preparación'):
            self.assertContains(response, texto)
        self.assertNotContains(response, '#0042')
        self.assertNotContains(response, '<article')

    def test_parametro_ejemplo_no_muestra_pedidos_ficticios(self):
        self.client.force_login(self.usuario_cocina)
        response = self.client.get(reverse('cocina'), {'ejemplo': '1'})
        self.assertContains(response, 'No hay pedidos en cocina')
        self.assertContains(response, 'No hay pedidos en preparación')
        self.assertNotContains(response, '#0042')
        self.assertNotContains(response, '<article')
        self.assertNotContains(self.client.get(reverse('cocina')), '#0042')

    def test_ejemplo_mantiene_el_permiso_del_grupo_cocina(self):
        response = self.client.get(reverse('cocina'), {'ejemplo': '1'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse('login') + '?next='))
        self.client.force_login(self.usuario_sin_grupo)
        response = self.client.get(reverse('cocina'), {'ejemplo': '1'})
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, '#0042', status_code=403)


class AccesoGerenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuarios = {}
        for nombre in ('Gerencia', 'Caja', 'Cocina'):
            usuario = get_user_model().objects.create_user(
                username='acceso_' + nombre.lower(), password='ClavePanel-2026!',
            )
            usuario.groups.add(Group.objects.get(name=nombre))
            cls.usuarios[nombre] = usuario

    def test_sin_sesion_redirige_al_login(self):
        self.assertRedirects(
            self.client.get('/gerencia/'), reverse('login') + '?next=/gerencia/'
        )

    def test_gerencia_ve_el_enlace_y_el_panel(self):
        self.client.post(
            reverse('login'),
            {'username': self.usuarios['Gerencia'].username, 'password': 'ClavePanel-2026!'},
        )
        inicio = self.client.get(reverse('login'))
        self.assertContains(inicio, 'href="' + reverse('gerencia') + '"')
        response = self.client.get(reverse('gerencia'))
        self.assertTemplateUsed(response, 'pedidos/gerencia.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'Catálogo y equipo')
        self.assertContains(
            response,
            '<a class="nav-link fw-medium" href="' + reverse('gerencia')
            + '" aria-current="page">Catálogo</a>', html=True,
        )

    def test_caja_y_cocina_no_ven_el_enlace_y_reciben_403_personalizado(self):
        for nombre in ('Caja', 'Cocina'):
            with self.subTest(grupo=nombre):
                self.client.force_login(self.usuarios[nombre])
                inicio = self.client.get(reverse('login'))
                self.assertNotContains(inicio, 'href="' + reverse('gerencia') + '"')
                response = self.client.get('/gerencia/')
                self.assertTemplateUsed(response, '403.html')
                self.assertContains(response, 'Acceso denegado', status_code=403)
                self.assertContains(
                    response,
                    'Tu cuenta no tiene permiso para entrar a esta página',
                    status_code=403,
                )

    def test_sin_grupo_gerencia_no_entra_aunque_sea_superusuario(self):
        usuario = get_user_model().objects.create_user(username='sin_grupo_gerencia')
        for superusuario in (False, True):
            with self.subTest(superusuario=superusuario):
                usuario.is_staff = superusuario
                usuario.is_superuser = superusuario
                usuario.save(update_fields=['is_staff', 'is_superuser'])
                self.client.force_login(usuario)
                self.assertEqual(self.client.get(reverse('gerencia')).status_code, 403)


class PerfilTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(
            username='prueba_cocina',
            password='ClaveCocina-2026!',
            first_name='Ana',
            last_name='Soto',
            email='cocina@example.com',
        )
        cls.usuario.groups.add(Group.objects.get(name='Cocina'))

    def test_anonimo_es_redirigido_al_login(self):
        response = self.client.get('/perfil/')
        self.assertRedirects(response, reverse('login') + '?next=/perfil/')

    def test_perfil_muestra_datos_y_rol_de_la_cuenta_conectada(self):
        self.client.force_login(self.usuario)
        response = self.client.get(reverse('perfil'))
        self.assertTemplateUsed(response, 'pedidos/perfil.html')
        self.assertTemplateUsed(response, 'base.html')
        for dato in ('prueba_cocina', 'Ana Soto', 'cocina@example.com'):
            self.assertContains(response, '<dd>' + dato + '</dd>', html=True)
        self.assertContains(response, 'Cocina')
        self.assertNotContains(response, 'name="first_name"')
        self.assertNotContains(response, 'name="email"')
        pantalla_inicio = self.client.get(reverse('login'))
        self.assertContains(pantalla_inicio, 'href="' + reverse('perfil') + '"')
        self.assertContains(pantalla_inicio, 'Mi perfil')

    def test_datos_y_rol_faltantes_aparecen_sin_completar(self):
        usuario = get_user_model().objects.create_user(username='sin_datos')
        self.client.force_login(usuario)
        response = self.client.get(reverse('perfil'))
        self.assertContains(response, '<dd>sin_datos</dd>', html=True)
        self.assertContains(response, '<dd>Sin completar</dd>', count=2, html=True)
        self.assertContains(response, 'Sin completar')

    def test_muestra_todos_los_grupos_de_la_cuenta(self):
        self.usuario.groups.add(Group.objects.get(name='Gerencia'))
        self.client.force_login(self.usuario)
        response = self.client.get(reverse('perfil'))
        self.assertContains(response, 'Cocina, Gerencia')

    def test_barra_publica_y_barra_del_personal_en_sus_pantallas(self):
        self.client.force_login(self.usuario)
        for nombre in ('menu', 'estado'):
            with self.subTest(pagina=nombre):
                response = self.client.get(reverse(nombre))
                self.assertContains(response, 'Navegación pública')
                self.assertNotContains(response, 'Navegación principal')
                self.assertNotContains(response, 'Cerrar sesión')
                self.assertContains(response, '← Volver al inicio')
                self.assertContains(response, 'href="' + reverse('inicio') + '"')
                self.assertNotContains(response, 'href="' + reverse('login') + '"')
        response = self.client.get(reverse('perfil'))
        self.assertContains(response, 'Navegación principal')
        self.assertContains(response, 'Cerrar sesión')
        self.assertNotContains(response, 'Navegación pública')

    def test_no_permite_editar_mediante_post(self):
        self.client.force_login(self.usuario)
        response = self.client.post(reverse('perfil'), {'first_name': 'Cambio'})
        self.assertEqual(response.status_code, 405)
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.first_name, 'Ana')


class EditarPerfilTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(
            username='cuenta_edicion', password='ClaveLocal-2026!',
            first_name='Ana', last_name='Soto', email='ana@example.com',
        )
        cls.usuario.groups.add(Group.objects.get(name='Cocina'))
        cls.otro_usuario = get_user_model().objects.create_user(
            username='otra_cuenta', first_name='Luis', email='luis@example.com',
        )

    def test_editar_requiere_sesion_para_get_y_post(self):
        for metodo in (self.client.get, self.client.post):
            with self.subTest(metodo=metodo.__name__):
                response = metodo('/perfil/editar/')
                self.assertRedirects(
                    response, reverse('login') + '?next=/perfil/editar/'
                )

    def test_formulario_precargado_y_cancelar_sin_guardar(self):
        self.client.force_login(self.usuario)
        response = self.client.get(reverse('editar_perfil'))
        self.assertTemplateUsed(response, 'pedidos/editar_perfil.html')
        self.assertTemplateUsed(response, 'base.html')
        form = response.context['form']
        self.assertEqual(set(form.fields), {'first_name', 'last_name', 'email'})
        for campo, valor in (
            ('first_name', 'Ana'), ('last_name', 'Soto'), ('email', 'ana@example.com')
        ):
            self.assertEqual(form[campo].value(), valor)
        self.assertContains(response, 'Cancelar')
        self.assertContains(response, 'href="' + reverse('perfil') + '"')
        self.client.get(reverse('perfil'))
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.first_name, 'Ana')

    def test_guardar_confirma_y_persiste_al_recargar(self):
        self.client.force_login(self.usuario)
        response = self.client.post(
            reverse('editar_perfil'),
            {'first_name': 'María', 'last_name': 'Pérez', 'email': 'maria@example.com'},
            follow=True,
        )
        self.assertRedirects(response, reverse('perfil'))
        self.assertContains(response, 'Tu perfil se actualizó correctamente.')
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.first_name, 'María')
        self.assertEqual(self.usuario.last_name, 'Pérez')
        self.assertEqual(self.usuario.email, 'maria@example.com')
        recarga = self.client.get(reverse('perfil'))
        self.assertContains(recarga, 'María Pérez')
        self.assertContains(recarga, 'maria@example.com')

    def test_correo_invalido_conserva_lo_escrito_sin_guardar(self):
        self.client.force_login(self.usuario)
        datos = {'first_name': 'Nuevo', 'last_name': 'Apellido', 'email': 'no-es-correo'}
        response = self.client.post(reverse('editar_perfil'), datos)
        self.assertEqual(response.status_code, 200)
        self.assertIn('email', response.context['form'].errors)
        self.assertContains(response, 'Introduzca una dirección de correo electrónico válida.')
        for campo, valor in datos.items():
            self.assertEqual(response.context['form'][campo].value(), valor)
            self.assertContains(response, 'value="' + valor + '"')
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.first_name, 'Ana')
        self.assertEqual(self.usuario.email, 'ana@example.com')

    def test_no_permite_cambiar_otra_cuenta_usuario_rol_o_contrasena(self):
        self.client.force_login(self.usuario)
        response = self.client.post(
            reverse('editar_perfil') + '?user_id=' + str(self.otro_usuario.pk),
            {
                'first_name': 'Cambio propio', 'last_name': 'Soto', 'email': 'ana@example.com',
                'id': self.otro_usuario.pk, 'username': 'alterado', 'is_staff': True,
                'is_superuser': True, 'groups': Group.objects.get(name='Gerencia').pk,
                'password': 'OtraClave-2026!',
            },
        )
        self.assertRedirects(response, reverse('perfil'))
        self.usuario.refresh_from_db()
        self.otro_usuario.refresh_from_db()
        self.assertEqual(self.usuario.first_name, 'Cambio propio')
        self.assertEqual(self.usuario.username, 'cuenta_edicion')
        self.assertFalse(self.usuario.is_staff)
        self.assertFalse(self.usuario.is_superuser)
        self.assertEqual(list(self.usuario.groups.values_list('name', flat=True)), ['Cocina'])
        self.assertTrue(self.usuario.check_password('ClaveLocal-2026!'))
        self.assertEqual(self.otro_usuario.first_name, 'Luis')
        self.assertEqual(self.otro_usuario.email, 'luis@example.com')

    def test_guardar_requiere_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuario)
        response = client.post(
            reverse('editar_perfil'),
            {'first_name': 'Cambio', 'last_name': 'Soto', 'email': 'ana@example.com'},
        )
        self.assertEqual(response.status_code, 403)
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.first_name, 'Ana')


class CambiarContrasenaTests(TestCase):
    clave_anterior = 'LunaAnterior!72Bosque'
    clave_nueva = 'VelaNueva!48Montana'

    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user(
            username='cuenta_clave_aislada', password=cls.clave_anterior,
        )
        cls.otra_cuenta = get_user_model().objects.create_user(
            username='otra_cuenta_clave', password=cls.clave_anterior,
        )

    def datos_cambio(self, **cambios):
        datos = {
            'old_password': self.clave_anterior,
            'new_password1': self.clave_nueva,
            'new_password2': self.clave_nueva,
        }
        datos.update(cambios)
        return datos

    def test_requiere_sesion_para_get_y_post(self):
        for metodo in (self.client.get, self.client.post):
            with self.subTest(metodo=metodo.__name__):
                response = metodo(reverse('cambiar_contrasena'))
                self.assertRedirects(
                    response,
                    reverse('login') + '?next=' + reverse('cambiar_contrasena'),
                )

    def test_formulario_django_enlace_y_cancelar(self):
        self.client.force_login(self.usuario)
        perfil = self.client.get(reverse('perfil'))
        self.assertContains(perfil, 'href="' + reverse('cambiar_contrasena') + '"')
        self.assertContains(perfil, 'Cambiar contraseña')
        response = self.client.get(reverse('cambiar_contrasena'))
        self.assertTemplateUsed(response, 'pedidos/cambiar_contrasena.html')
        self.assertTemplateUsed(response, 'base.html')
        self.assertIsInstance(response.context['form'], PasswordChangeForm)
        for nombre in ('old_password', 'new_password1', 'new_password2'):
            self.assertContains(response, 'name="' + nombre + '"')
        self.assertContains(response, 'Cancelar')
        self.assertContains(response, 'href="' + reverse('perfil') + '"')
        self.client.get(reverse('perfil'))
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password(self.clave_anterior))

    def test_rechaza_clave_actual_incorrecta(self):
        self.client.force_login(self.usuario)
        response = self.client.post(
            reverse('cambiar_contrasena'),
            self.datos_cambio(old_password='ClaveEquivocada!89'),
        )
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn('old_password', form.errors)
        self.assertContains(response, form.errors['old_password'][0])
        self.assertNotContains(response, 'value="' + self.clave_nueva + '"')
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password(self.clave_anterior))
        self.assertFalse(self.usuario.check_password(self.clave_nueva))

    def test_rechaza_confirmacion_distinta_y_clave_debil(self):
        self.client.force_login(self.usuario)
        for cambios in (
            {'new_password2': 'ConfirmacionDiferente!93'},
            {'new_password1': '12345678', 'new_password2': '12345678'},
        ):
            with self.subTest(cambios=cambios):
                response = self.client.post(
                    reverse('cambiar_contrasena'), self.datos_cambio(**cambios)
                )
                self.assertEqual(response.status_code, 200)
                form = response.context['form']
                self.assertTrue(form.errors)
                for errores in form.errors.values():
                    self.assertContains(response, errores[0])
                self.usuario.refresh_from_db()
                self.assertTrue(self.usuario.check_password(self.clave_anterior))

    def test_guarda_confirma_conserva_sesion_y_solo_funciona_la_nueva(self):
        self.client.force_login(self.usuario)
        response = self.client.post(
            reverse('cambiar_contrasena') + '?user_id=' + str(self.otra_cuenta.pk),
            self.datos_cambio(), follow=True,
        )
        self.assertRedirects(response, reverse('perfil'))
        self.assertContains(response, 'Tu contraseña se cambió correctamente.')
        self.assertEqual(self.client.session[SESSION_KEY], str(self.usuario.pk))
        self.assertEqual(self.client.get(reverse('perfil')).status_code, 200)
        self.otra_cuenta.refresh_from_db()
        self.assertTrue(self.otra_cuenta.check_password(self.clave_anterior))
        self.client.post(reverse('logout'))
        response = self.client.post(
            reverse('login'),
            {'username': self.usuario.username, 'password': self.clave_anterior},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertNotIn(SESSION_KEY, self.client.session)
        response = self.client.post(
            reverse('login'),
            {'username': self.usuario.username, 'password': self.clave_nueva},
            follow=True,
        )
        self.assertRedirects(response, reverse('login'))
        self.assertEqual(self.client.session[SESSION_KEY], str(self.usuario.pk))

    def test_cambio_requiere_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuario)
        response = client.post(reverse('cambiar_contrasena'), self.datos_cambio())
        self.assertEqual(response.status_code, 403)
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password(self.clave_anterior))
