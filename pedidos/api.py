from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import generics, permissions, serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import JSONParser

from .models import Producto


class ProductoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Producto
        fields = ('id', 'nombre', 'categoria', 'precio', 'disponible')
        read_only_fields = ('id',)


class EsGerencia(permissions.BasePermission):
    message = 'Tu cuenta no tiene permiso para administrar productos.'

    def has_permission(self, request, view):
        return (request.user.is_authenticated and request.user.is_active
                and request.user.groups.filter(name='Gerencia').exists())


@method_decorator(never_cache, name='dispatch')
class ProductosAPI(generics.ListCreateAPIView):
    """Consulta y crea productos del catálogo compartido. Acceso exclusivo de Gerencia."""

    queryset = Producto.objects.all()
    serializer_class = ProductoSerializer
    authentication_classes = (SessionAuthentication,)
    permission_classes = (EsGerencia,)
    parser_classes = (JSONParser,)
    http_method_names = ('get', 'post', 'head', 'options')
