"""Catálogo compartido y cobro con importes calculados en Django."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Combo, DetallePedido, Pedido, Producto


def catalogo_disponible():
    productos = list(Producto.objects.filter(disponible=True))
    combos = list(Combo.objects.filter(disponible=True, detalles__isnull=False)
                  .exclude(detalles__producto__disponible=False)
                  .distinct().prefetch_related('detalles__producto'))
    return productos, combos


def cobrar_pedido(cajero, codigo, seleccion):
    if not cajero.is_active or not cajero.groups.filter(name='Caja').exists():
        raise ValidationError('Solo una cuenta de Caja puede cobrar pedidos.')

    def comprobar_propietario(pedido):
        if pedido.cajero_id != cajero.pk:
            raise ValidationError('Esta operación no corresponde a tu cuenta. Abre un nuevo pedido.')
        return pedido

    try:
        with transaction.atomic():
            anterior = Pedido.objects.filter(codigo=codigo).first()
            if anterior:
                return comprobar_propietario(anterior)
            # Volver a leer al cobrar: no aceptar precios ni disponibilidad del navegador.
            productos, combos = catalogo_disponible()
            catalogo = {('producto', p.pk): p for p in productos}
            catalogo.update({('combo', c.pk): c for c in combos})
            lineas = []
            for (tipo, pk), cantidad in seleccion.items():
                articulo = catalogo.get((tipo, pk))
                if articulo is None:
                    raise ValidationError('Un artículo ya no está disponible. Revisa el catálogo antes de cobrar.')
                if type(cantidad) is not int or not 1 <= cantidad <= 99:
                    raise ValidationError('Ingresa cantidades enteras entre 1 y 99.')
                lineas.append(DetallePedido(nombre=articulo.nombre, cantidad=cantidad,
                    precio_unitario=articulo.precio, **{tipo: articulo}))
            if not lineas:
                raise ValidationError('Selecciona al menos un producto o combo.')
            total = sum(linea.subtotal for linea in lineas)
            pedido = Pedido.objects.create(cajero=cajero, codigo=codigo, total=total)
            for linea in lineas:
                linea.pedido = pedido
            DetallePedido.objects.bulk_create(lineas)
            return pedido
    except IntegrityError:
        # La unicidad del código conserva el mismo pedido al repetir un envío.
        anterior = Pedido.objects.filter(codigo=codigo).first()
        if anterior is None:
            raise
        return comprobar_propietario(anterior)


def avanzar_pedido(cocinero, pedido, estado_actual):
    if not cocinero.is_active or not cocinero.groups.filter(name='Cocina').exists():
        raise PermissionDenied
    siguientes = {
        Pedido.Estado.EN_COCINA: Pedido.Estado.EN_PREPARACION,
        Pedido.Estado.EN_PREPARACION: Pedido.Estado.LISTO,
    }
    if estado_actual not in siguientes:
        raise ValidationError('El pedido no tiene un avance válido.')
    # Un único UPDATE condicionado evita que un doble envío salte dos etapas.
    # El estado y su fecha se guardan juntos, sin reescribir los datos del cobro.
    cambios = {'estado': siguientes[estado_actual]}
    if cambios['estado'] == Pedido.Estado.LISTO:
        cambios['listo_en'] = Coalesce('listo_en', timezone.now())
    return bool(Pedido.objects.filter(pk=pedido.pk, estado=estado_actual).update(**cambios))
