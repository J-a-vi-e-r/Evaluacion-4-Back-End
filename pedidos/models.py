import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Producto(models.Model):
    class Categoria(models.TextChoices):
        PLATO = 'plato', 'Plato'
        BEBIDA = 'bebida', 'Bebida'

    nombre = models.CharField(max_length=150)
    categoria = models.CharField(max_length=10, choices=Categoria.choices)
    precio = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    disponible = models.BooleanField(default=True)
    foto = models.ImageField(upload_to='productos/', blank=True)

    class Meta:
        ordering = ('categoria', 'nombre', 'pk')
        constraints = [
            models.CheckConstraint(check=models.Q(precio__gt=0), name='producto_precio_positivo'),
        ]

    def __str__(self):
        return self.nombre


class Combo(models.Model):
    nombre = models.CharField(max_length=150)
    precio = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    disponible = models.BooleanField(default=True)
    foto = models.ImageField(upload_to='combos/', blank=True)
    productos = models.ManyToManyField(Producto, through='ComboProducto', related_name='combos')

    class Meta:
        ordering = ('nombre', 'pk')
        constraints = [
            models.CheckConstraint(check=models.Q(precio__gt=0), name='combo_precio_positivo'),
        ]

    def __str__(self):
        return self.nombre


class ComboProducto(models.Model):
    combo = models.ForeignKey(Combo, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT, related_name='detalles_combo')
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ('pk',)
        constraints = [
            models.UniqueConstraint(fields=('combo', 'producto'), name='producto_unico_por_combo'),
            models.CheckConstraint(check=models.Q(cantidad__gt=0), name='combo_cantidad_positiva'),
        ]

    def __str__(self):
        return f'{self.cantidad} × {self.producto}'


class Pedido(models.Model):
    class Estado(models.TextChoices):
        EN_COCINA = 'en_cocina', 'En cocina'
        EN_PREPARACION = 'en_preparacion', 'En preparación'
        LISTO = 'listo', 'Listo para retirar'
        RETIRADO = 'retirado', 'Retirado'

    codigo = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    cajero = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='pedidos_cobrados')
    creado_en = models.DateTimeField(auto_now_add=True)
    listo_en = models.DateTimeField(null=True, blank=True, editable=False)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.EN_COCINA)
    total = models.PositiveBigIntegerField(validators=[MinValueValidator(1)])
    observaciones = models.CharField(max_length=250, blank=True, default='')

    class Meta:
        ordering = ('-creado_en', '-pk')
        constraints = [models.CheckConstraint(check=models.Q(total__gt=0), name='pedido_total_positivo')]


class DetallePedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey(Producto, null=True, blank=True, on_delete=models.SET_NULL)
    combo = models.ForeignKey(Combo, null=True, blank=True, on_delete=models.SET_NULL)
    # Copias del catálogo al cobrar: el comprobante no recalcula los precios actuales.
    nombre = models.CharField(max_length=150)
    cantidad = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(99)])
    precio_unitario = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    composicion = models.TextField(blank=True, default='')

    class Meta:
        ordering = ('pk',)
        constraints = [
            models.CheckConstraint(check=models.Q(cantidad__gte=1, cantidad__lte=99), name='pedido_cantidad_valida'),
            models.CheckConstraint(check=models.Q(precio_unitario__gt=0), name='pedido_precio_positivo'),
        ]

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario


class HistorialPedido(models.Model):
    class Operacion(models.TextChoices):
        COBRO = 'cobro', 'Cobro en Caja'
        AVANCE = 'avance', 'Cambio de estado en Cocina'
        RETIRO = 'retiro', 'Retiro confirmado en Caja'

    pedido = models.ForeignKey(Pedido, on_delete=models.PROTECT, related_name='historial')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                related_name='operaciones_pedidos')
    operacion = models.CharField(max_length=10, choices=Operacion.choices)
    estado_anterior = models.CharField(max_length=20, choices=Pedido.Estado.choices, blank=True, default='')
    estado_nuevo = models.CharField(max_length=20, choices=Pedido.Estado.choices)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-creado_en', '-pk')


class PreparacionDemo(models.Model):
    clave = models.CharField(max_length=20, primary_key=True)
    usuarios = models.JSONField(default=dict)
