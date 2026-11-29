from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def gerencia_requerida(view):
    @login_required
    @wraps(view)
    def protegida(request, *args, **kwargs):
        if not request.user.groups.filter(name='Gerencia').exists():
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return protegida


def caja_requerida(view):
    @login_required
    @wraps(view)
    def protegida(request, *args, **kwargs):
        if not request.user.is_active or not request.user.groups.filter(name='Caja').exists():
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return protegida


def cocina_requerida(view):
    @login_required
    @wraps(view)
    def protegida(request, *args, **kwargs):
        if not request.user.is_active or not request.user.groups.filter(name='Cocina').exists():
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return protegida
