from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.contrib.auth.views import PasswordChangeView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .decorators import caja_requerida, cocina_requerida, gerencia_requerida
from .forms import (
    AvancePedidoForm, CambiarContrasenaForm, ComboForm, ComboProductoFormSet,
    EmpleadoForm, PedidoForm, PerfilForm, ProductoForm,
)
from .models import Combo, ComboProducto, Pedido, Producto
from .services import avanzar_pedido, catalogo_disponible, cobrar_pedido


@never_cache
@require_safe
def estado(request):
    pedidos = Pedido.objects.only('pk', 'estado', 'creado_en', 'listo_en').order_by('creado_en', 'pk')
    return render(request, 'pedidos/estado.html', {
        'pedidos_en_preparacion': pedidos.filter(estado__in=(
            Pedido.Estado.EN_COCINA, Pedido.Estado.EN_PREPARACION,
        )),
        'pedidos_listos': pedidos.filter(estado=Pedido.Estado.LISTO),
    })


@never_cache
@require_safe
def menu(request):
    productos, combos = catalogo_disponible()
    return render(request, 'pedidos/menu.html', {
        'platos': [p for p in productos if p.categoria == Producto.Categoria.PLATO],
        'bebidas': [p for p in productos if p.categoria == Producto.Categoria.BEBIDA],
        'combos': combos,
        'hay_catalogo': bool(productos or combos),
    })


@never_cache
@caja_requerida
@require_http_methods(['GET', 'POST'])
def caja(request):
    productos, combos = catalogo_disponible()
    form = PedidoForm(request.POST if request.method == 'POST' else None,
                      productos=productos, combos=combos)
    if request.method == 'POST' and form.is_valid():
        try:
            pedido = cobrar_pedido(request.user, form.cleaned_data['codigo'], form.seleccion)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect('comprobante', pk=pedido.pk)
    return render(request, 'pedidos/caja.html', {'form': form, 'hay_catalogo': bool(productos or combos)})


@never_cache
@caja_requerida
@require_safe
def comprobante(request, pk):
    pedido = get_object_or_404(Pedido.objects.prefetch_related('detalles'), pk=pk, cajero=request.user)
    return render(request, 'pedidos/comprobante.html', {'pedido': pedido})


@never_cache
@cocina_requerida
@require_safe
def cocina(request):
    pendientes = list(
        Pedido.objects.filter(estado__in=(Pedido.Estado.EN_COCINA, Pedido.Estado.EN_PREPARACION))
        .order_by('creado_en', 'pk').prefetch_related('detalles')
    )
    secciones = [
        {
            'id': 'en-cocina', 'titulo': 'En cocina',
            'pedidos': [p for p in pendientes if p.estado == Pedido.Estado.EN_COCINA],
            'mensaje_vacio': 'No hay pedidos en cocina',
            'accion': 'Iniciar preparación',
        },
        {
            'id': 'en-preparacion', 'titulo': 'En preparación',
            'pedidos': [p for p in pendientes if p.estado == Pedido.Estado.EN_PREPARACION],
            'mensaje_vacio': 'No hay pedidos en preparación',
            'accion': 'Marcar listo',
        },
    ]
    return render(request, 'pedidos/cocina.html', {'secciones': secciones})


@never_cache
@cocina_requerida
@require_POST
def cocina_avanzar_pedido(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    form = AvancePedidoForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest('Solicitud de cambio de estado no válida.')
    if avanzar_pedido(request.user, pedido, form.cleaned_data['estado_actual']):
        messages.success(request, f'Pedido #{pedido.pk:04d} actualizado.')
    else:
        messages.warning(request, 'El pedido ya cambió de estado. Revisa el panel actualizado.')
    return redirect('cocina')


@gerencia_requerida
@require_safe
def gerencia(request):
    return render(request, 'pedidos/gerencia.html', {
        'productos': Producto.objects.all(),
        'combos': Combo.objects.prefetch_related('detalles__producto'),
        'empleados': get_user_model().objects.filter(
            groups__name__in=('Caja', 'Cocina'),
        ).distinct().order_by('username').prefetch_related('groups'),
    })


@gerencia_requerida
@require_http_methods(['GET', 'POST'])
def producto_formulario(request, pk=None):
    producto = get_object_or_404(Producto, pk=pk) if pk is not None else None
    form = ProductoForm(request.POST if request.method == 'POST' else None, instance=producto)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Producto guardado correctamente.')
        return redirect(reverse('gerencia') + '#productos')
    return render(request, 'pedidos/gerencia_formulario.html', {
        'form': form, 'titulo': 'Editar producto' if producto else 'Agregar producto',
        'cancelar_url': reverse('gerencia') + '#productos',
    })


@gerencia_requerida
@require_POST
def producto_disponibilidad(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    producto.disponible = not producto.disponible
    producto.save(update_fields=['disponible'])
    messages.success(request, 'Disponibilidad del producto actualizada.')
    return redirect(reverse('gerencia') + '#productos')


@gerencia_requerida
@require_http_methods(['GET', 'POST'])
def combo_formulario(request, pk=None):
    combo = get_object_or_404(Combo, pk=pk) if pk is not None else Combo()
    datos = request.POST if request.method == 'POST' else None
    form = ComboForm(datos, instance=combo)
    detalles = ComboProductoFormSet(datos, instance=combo, prefix='productos')
    if request.method == 'POST':
        form_valido = form.is_valid()
        detalles_validos = detalles.is_valid()
        if form_valido and detalles_validos:
            with transaction.atomic():
                form.save()
                combo.detalles.all().delete()
                ComboProducto.objects.bulk_create([
                    ComboProducto(
                        combo=combo, producto=detalle.cleaned_data['producto'],
                        cantidad=detalle.cleaned_data['cantidad'],
                    )
                    for detalle in detalles.forms
                    if detalle.cleaned_data and not detalle.cleaned_data.get('DELETE')
                ])
            messages.success(request, 'Combo guardado correctamente.')
            return redirect(reverse('gerencia') + '#combos')
    return render(request, 'pedidos/gerencia_formulario.html', {
        'form': form, 'detalles': detalles,
        'titulo': 'Editar combo' if combo.pk else 'Agregar combo',
        'cancelar_url': reverse('gerencia') + '#combos',
    })


@gerencia_requerida
@require_POST
def combo_disponibilidad(request, pk):
    combo = get_object_or_404(Combo, pk=pk)
    combo.disponible = not combo.disponible
    combo.save(update_fields=['disponible'])
    messages.success(request, 'Disponibilidad del combo actualizada.')
    return redirect(reverse('gerencia') + '#combos')


@gerencia_requerida
@require_http_methods(['GET', 'POST'])
def empleado_crear(request):
    form = EmpleadoForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Cuenta de empleado creada correctamente.')
        return redirect(reverse('gerencia') + '#empleados')
    return render(request, 'pedidos/gerencia_formulario.html', {
        'form': form, 'titulo': 'Crear empleado',
        'cancelar_url': reverse('gerencia') + '#empleados',
    })


@login_required
@require_safe
def perfil(request):
    roles = request.user.groups.order_by('name').values_list('name', flat=True)
    return render(request, 'pedidos/perfil.html', {'roles': roles})


@login_required
@require_http_methods(['GET', 'POST'])
def editar_perfil(request):
    form = PerfilForm(
        request.POST if request.method == 'POST' else None,
        instance=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Tu perfil se actualizó correctamente.')
        return redirect('perfil')
    return render(request, 'pedidos/editar_perfil.html', {'form': form})


class CambiarContrasenaView(SuccessMessageMixin, PasswordChangeView):
    form_class = CambiarContrasenaForm
    template_name = 'pedidos/cambiar_contrasena.html'
    success_url = reverse_lazy('perfil')
    success_message = 'Tu contraseña se cambió correctamente.'
