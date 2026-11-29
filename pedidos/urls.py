from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.views.decorators.http import require_POST
from django.views.generic import RedirectView

from . import views


urlpatterns = [
    path('', RedirectView.as_view(pattern_name='login'), name='inicio'),
    path('estado/', views.estado, name='estado'),
    path('menu/', views.menu, name='menu'),
    path('caja/', views.caja, name='caja'),
    path('comprobante/<int:pk>/', views.comprobante, name='comprobante'),
    path('cocina/', views.cocina, name='cocina'),
    path('cocina/pedidos/<int:pk>/avanzar/', views.cocina_avanzar_pedido, name='cocina_avanzar_pedido'),
    path('gerencia/', views.gerencia, name='gerencia'),
    path('gerencia/productos/nuevo/', views.producto_formulario, name='producto_crear'),
    path('gerencia/productos/<int:pk>/editar/', views.producto_formulario, name='producto_editar'),
    path('gerencia/productos/<int:pk>/disponibilidad/', views.producto_disponibilidad, name='producto_disponibilidad'),
    path('gerencia/combos/nuevo/', views.combo_formulario, name='combo_crear'),
    path('gerencia/combos/<int:pk>/editar/', views.combo_formulario, name='combo_editar'),
    path('gerencia/combos/<int:pk>/disponibilidad/', views.combo_disponibilidad, name='combo_disponibilidad'),
    path('gerencia/empleados/nuevo/', views.empleado_crear, name='empleado_crear'),
    path('perfil/', views.perfil, name='perfil'),
    path('perfil/editar/', views.editar_perfil, name='editar_perfil'),
    path(
        'perfil/cambiar-contrasena/',
        views.CambiarContrasenaView.as_view(),
        name='cambiar_contrasena',
    ),
    path(
        'login/',
        LoginView.as_view(template_name='pedidos/login.html'),
        name='login',
    ),
    path(
        'logout/',
        require_POST(LogoutView.as_view()),
        name='logout',
    ),
]
