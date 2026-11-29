import uuid

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.contrib.auth.models import Group
from django.db import transaction
from django.forms import inlineformset_factory

from .models import Combo, ComboProducto, Pedido, Producto


class BootstrapFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = 'form-check-input'
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs['class'] = 'form-select'
            else:
                field.widget.attrs['class'] = 'form-control'


class PedidoForm(forms.Form):
    codigo = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    def __init__(self, *args, productos, combos, **kwargs):
        super().__init__(*args, **kwargs)
        self.articulos = []
        for tipo, elementos in (('producto', productos), ('combo', combos)):
            for articulo in elementos:
                nombre = f'{tipo}_{articulo.pk}'
                self.fields[nombre] = forms.IntegerField(required=False, min_value=0, max_value=99,
                    initial=0, label=articulo.nombre, widget=forms.NumberInput(attrs={
                        'class': 'form-control caja-cantidad', 'min': 0, 'max': 99,
                        'step': 1, 'inputmode': 'numeric', 'data-precio': articulo.precio,
                        'data-nombre': articulo.nombre,
                    }))
                self.articulos.append({'campo': self[nombre], 'articulo': articulo, 'tipo': tipo})

    def clean(self):
        datos = super().clean()
        if hasattr(self.data, 'getlist') and any(len(self.data.getlist(k)) > 1 for k in self.fields):
            raise forms.ValidationError('Envía una sola cantidad por artículo.')
        if any(k.startswith(('producto_', 'combo_')) and k not in self.fields for k in self.data):
            raise forms.ValidationError('Un artículo ya no está disponible. Revisa el catálogo.')
        self.seleccion = {}
        for fila in self.articulos:
            cantidad = datos.get(fila['campo'].name)
            if cantidad:
                self.seleccion[(fila['tipo'], fila['articulo'].pk)] = cantidad
        if not self.seleccion and not self.errors:
            raise forms.ValidationError('Selecciona al menos un producto o combo.')
        return datos


class AvancePedidoForm(forms.Form):
    estado_actual = forms.ChoiceField(choices=(
        (Pedido.Estado.EN_COCINA, 'En cocina'),
        (Pedido.Estado.EN_PREPARACION, 'En preparación'),
    ))


class ProductoForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Producto
        fields = ('nombre', 'categoria', 'precio', 'disponible')
        labels = {'precio': 'Precio (CLP)', 'categoria': 'Categoría'}
        help_texts = {'precio': 'Pesos chilenos, sin decimales. Ejemplo: 3000.'}
        widgets = {'precio': forms.NumberInput(attrs={'min': 1, 'step': 1})}


class ComboForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Combo
        fields = ('nombre', 'precio', 'disponible')
        labels = {'precio': 'Precio fijo del combo (CLP)'}
        help_texts = {'precio': 'Precio total de la oferta, en pesos enteros. Ejemplo: 3000.'}
        widgets = {'precio': forms.NumberInput(attrs={'min': 1, 'step': 1})}


class ComboProductoForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ComboProducto
        fields = ('producto', 'cantidad')
        widgets = {'cantidad': forms.NumberInput(attrs={'min': 1, 'step': 1})}

    def validate_unique(self):
        # El formset valida los productos únicos sobre la composición final.
        # Así permite intercambiarlos o reemplazar una fila que se va a quitar.
        pass


ComboProductoFormSet = inlineformset_factory(
    Combo, ComboProducto, form=ComboProductoForm,
    extra=0, min_num=1, validate_min=True, can_delete=True,
)


class EmpleadoForm(BootstrapFormMixin, UserCreationForm):
    rol = forms.ChoiceField(choices=(('Caja', 'Caja'), ('Cocina', 'Cocina')))

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ('username', 'first_name', 'last_name', 'email', 'rol')
        labels = {'first_name': 'Nombre', 'last_name': 'Apellido', 'email': 'Correo'}

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = False
        user.is_superuser = False
        user.is_active = True
        if commit:
            user.save()
            user.groups.set([Group.objects.get(name=self.cleaned_data['rol'])])
        return user


class PerfilForm(forms.ModelForm):
    class Meta:
        model = get_user_model()
        fields = ('first_name', 'last_name', 'email')
        labels = {
            'first_name': 'Nombre',
            'last_name': 'Apellido',
            'email': 'Correo',
        }
        widgets = {
            'first_name': forms.TextInput(attrs={
                'class': 'form-control', 'autocomplete': 'given-name',
            }),
            'last_name': forms.TextInput(attrs={
                'class': 'form-control', 'autocomplete': 'family-name',
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control', 'autocomplete': 'email',
            }),
        }


class CambiarContrasenaForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            'old_password': 'Contraseña actual',
            'new_password1': 'Nueva contraseña',
            'new_password2': 'Confirmar nueva contraseña',
        }
        for name, field in self.fields.items():
            field.label = labels[name]
            field.widget.attrs['class'] = 'form-control'
