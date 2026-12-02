import calendar
import csv
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import pytz
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.contrib.auth.views import PasswordChangeView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.core.paginator import InvalidPage, Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.deletion import ProtectedError
from django.db.models.functions import TruncDate
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .decorators import caja_requerida, cocina_requerida, gerencia_requerida
from .forms import (
    AvancePedidoForm, CambiarContrasenaForm, ComboForm, ComboProductoFormSet,
    EmpleadoForm, HistorialFiltrosForm, PedidoForm, PerfilForm, ProductoForm, ResumenGerenciaForm,
)
from .models import Combo, ComboProducto, DetallePedido, HistorialPedido, Pedido, Producto
from .services import avanzar_pedido, catalogo_disponible, cobrar_pedido, retirar_pedido


@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def inicio(request):
    if request.user.is_authenticated and request.user.groups.filter(name='Gerencia').exists():
        return inicio_gerencia(request)
    if request.method == 'POST' or (request.user.is_authenticated
                                   and request.user.groups.filter(name='Caja').exists()):
        return caja(request)
    if request.user.is_authenticated and request.user.groups.filter(name='Cocina').exists():
        return cocina(request)
    return redirect('login')


@never_cache
@require_safe
def estado(request):
    pedidos = (Pedido.objects.exclude(estado=Pedido.Estado.RETIRADO)
               .only('pk', 'estado', 'creado_en', 'listo_en').order_by('creado_en', 'pk'))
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
            pedido = cobrar_pedido(request.user, form.cleaned_data['codigo'], form.seleccion,
                                   observaciones=form.cleaned_data['observaciones'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect('comprobante', pk=pedido.pk)
    return render(request, 'pedidos/caja.html', {
        'form': form, 'hay_catalogo': bool(productos or combos),
    })


@never_cache
@caja_requerida
@require_safe
def caja_retiros(request):
    return render(request, 'pedidos/retiros.html', {
        'pedidos_listos': Pedido.objects.filter(estado=Pedido.Estado.LISTO)
            .only('pk', 'creado_en').order_by('creado_en', 'pk'),
    })


@never_cache
@caja_requerida
@require_POST
def caja_retirar_pedido(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    if retirar_pedido(request.user, pedido):
        messages.success(request, f'Pedido #{pedido.pk:04d} marcado como retirado.')
    else:
        messages.warning(request, 'El pedido ya fue retirado o todavía no está listo.')
    return redirect('caja_retiros')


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
    return redirect('inicio')


@never_cache
@gerencia_requerida
@require_safe
def inicio_gerencia(request, exportar_csv=False):
    chile = pytz.timezone('America/Santiago')
    hoy = timezone.localdate(timezone=chile)
    form = ResumenGerenciaForm(request.GET, hoy=hoy)
    if not form.is_valid():
        return HttpResponseBadRequest('Fecha o mes no válido para el resumen.')
    fecha, mes = form.cleaned_data['fecha'], form.cleaned_data['mes']
    inicio = fecha - timedelta(days=6)
    # Sin unir detalles: cada pedido aporta una vez su total guardado, incluso retirado.
    pedidos = Pedido.objects.annotate(dia=TruncDate('creado_en', tzinfo=chile))
    cobros = {fila['dia']: fila for fila in pedidos.filter(dia__range=(inicio, fecha))
              .values('dia').annotate(total=Sum('total'), cantidad=Count('pk'),
                  retirados=Count('pk', filter=Q(estado=Pedido.Estado.RETIRADO))).order_by('dia')}
    serie = []
    for numero in range(7):
        dia = inicio + timedelta(days=numero)
        datos = cobros.get(dia, {})
        serie.append({'fecha': dia, 'total': datos.get('total', 0), 'cantidad': datos.get('cantidad', 0)})
    escala = max(dia['total'] for dia in serie) or 1
    for dia in serie:
        dia['altura'] = max(1, dia['total'] * 100 // escala) if dia['total'] else 0
    semanas = []
    for numeros in calendar.Calendar(firstweekday=0).monthdayscalendar(mes.year, mes.month):
        semana = []
        for numero in numeros:
            dia = date(mes.year, mes.month, numero) if numero else None
            semana.append({'fecha': dia, 'habilitado': form.fecha_minima <= dia <= hoy} if dia else None)
        semanas.append(semana)
    anterior = (mes - timedelta(days=1)).replace(day=1) if mes > date.min else None
    siguiente = (mes.replace(day=28) + timedelta(days=4)).replace(day=1) if mes < hoy.replace(day=1) else None
    total, cantidad = serie[-1]['total'], serie[-1]['cantidad']
    promedio = (Decimal(total) / cantidad).quantize(Decimal('1'), rounding=ROUND_HALF_UP) if cantidad else 0
    retirados = cobros.get(fecha, {}).get('retirados', 0)
    if exportar_csv:
        respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
        respuesta['Content-Disposition'] = f'attachment; filename="resumen-ventas-{fecha.isoformat()}.csv"'
        respuesta.write('\ufeff')
        escritor = csv.writer(respuesta)
        escritor.writerow(['Fecha', 'Total cobrado', 'Pedidos cobrados',
                           'Promedio por pedido', 'Pedidos del día ya retirados'])
        escritor.writerow([fecha.isoformat(), total, cantidad, promedio, retirados])
        return respuesta
    return render(request, 'pedidos/inicio_gerencia.html', {
        'fecha_seleccionada': fecha, 'hoy': hoy, 'mes_visible': mes,
        'mes_anterior': anterior, 'mes_siguiente': siguiente, 'semanas_calendario': semanas,
        'serie_semanal': serie, 'total_cobrado': total, 'pedidos_cobrados': cantidad,
        'promedio_por_pedido': promedio, 'pedidos_retirados': retirados,
        'cobros_recientes': pedidos.filter(dia=fecha).only('pk', 'creado_en', 'total', 'estado')
            .order_by('-creado_en', '-pk')[:5],
    })


@never_cache
@gerencia_requerida
@require_safe
def historial(request):
    form = HistorialFiltrosForm(request.GET)
    operaciones = HistorialPedido.objects.select_related('usuario')
    historial_vacio = not operaciones.exists()
    pagina, consulta, error_pagina, estado = None, '', '', 200
    if form.is_valid():
        datos = form.cleaned_data
        if datos['pedido']:
            operaciones = operaciones.filter(pedido_id=datos['pedido'])
        if datos['fecha']:
            operaciones = operaciones.annotate(dia=TruncDate('creado_en', tzinfo=pytz.timezone('America/Santiago')))
            operaciones = operaciones.filter(dia=datos['fecha'])
        if datos['operacion']:
            operaciones = operaciones.filter(operacion=datos['operacion'])
        consulta = request.GET.copy()
        consulta.pop('pagina', None)
        consulta = consulta.urlencode()
        try:
            pagina = Paginator(operaciones, 20).page(request.GET.get('pagina', 1))
        except InvalidPage:
            error_pagina = 'La página solicitada no es válida. Usa Buscar para volver a la primera página.'
            estado = 400
    else:
        estado = 400
    return render(request, 'pedidos/gerencia_historial.html', {
        'form': form, 'operaciones': pagina, 'consulta': consulta,
        'historial_vacio': historial_vacio, 'error_pagina': error_pagina,
    }, status=estado)


@never_cache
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


@never_cache
@gerencia_requerida
@require_http_methods(['GET', 'POST'])
def catalogo_eliminar(request, pk, tipo):
    modelo = Producto if tipo == 'producto' else Combo
    seccion = 'productos' if tipo == 'producto' else 'combos'
    cancelar_url = reverse('gerencia') + '#' + seccion
    if request.method == 'POST':
        try:
            with transaction.atomic():
                articulo = get_object_or_404(modelo.objects.select_for_update(), pk=pk)
                if tipo == 'producto':
                    combos = list(Combo.objects.filter(productos=articulo).order_by('nombre', 'pk'))
                    if combos:
                        nombres = ', '.join(f'«{combo.nombre}» (#{combo.pk})' for combo in combos)
                        raise ValidationError(f'El producto forma parte de un combo. Edita {nombres} para retirar el producto antes de eliminarlo, o usa Desactivar.')
                articulo.delete()
        except ValidationError as error:
            messages.error(request, error.messages[0])
        except ProtectedError:
            messages.error(request, 'El artículo sigue vinculado al catálogo y no se puede eliminar. Revisa sus referencias o usa Desactivar.')
        else:
            messages.success(request, f'{tipo.capitalize()} eliminado correctamente.')
        return redirect(cancelar_url)
    return render(request, 'pedidos/gerencia_confirmar_eliminacion.html', {
        'articulo': get_object_or_404(modelo, pk=pk), 'tipo': tipo, 'cancelar_url': cancelar_url,
    })


@gerencia_requerida
@require_http_methods(['GET', 'POST'])
def producto_formulario(request, pk=None):
    producto = get_object_or_404(Producto, pk=pk) if pk is not None else None
    foto_actual = producto.foto.url if producto and producto.foto else ''
    form = ProductoForm(request.POST if request.method == 'POST' else None,
                        request.FILES if request.method == 'POST' else None, instance=producto)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Producto guardado correctamente.')
        return redirect(reverse('gerencia') + '#productos')
    return render(request, 'pedidos/gerencia_formulario.html', {
        'form': form, 'titulo': 'Editar producto' if producto else 'Agregar producto',
        'cancelar_url': reverse('gerencia') + '#productos',
        'foto_actual': foto_actual,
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
    foto_actual = combo.foto.url if combo.foto else ''
    datos = request.POST if request.method == 'POST' else None
    form = ComboForm(datos, request.FILES if request.method == 'POST' else None, instance=combo)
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
        'foto_actual': foto_actual,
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
