import getpass
import uuid
import warnings
from datetime import datetime, time, timedelta
from pathlib import Path

import pytz
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from pedidos.models import Combo, ComboProducto, HistorialPedido, Pedido, PreparacionDemo, Producto
from pedidos.services import avanzar_pedido, cobrar_pedido, retirar_pedido


CUENTAS = (
    ('cajera', 'Caja', 'Camila', 'Vega', 'demo_caja'),
    ('cocinero', 'Cocina', 'José', 'Paredes', 'demo_cocina'),
    ('gerente', 'Gerencia', 'David', 'Zúñiga', 'demo_gerencia'),
)
PRODUCTOS = (
    ('completo', 'Completo', Producto.Categoria.PLATO, 1800, 'completo.png'),
    ('sprite', 'Sprite 591 ml', Producto.Categoria.BEBIDA, 1250, 'sprite.png'),
    ('chorillana', 'Chorillana', Producto.Categoria.PLATO, 12500, 'chorillana.png'),
    ('coca_cola', 'Coca-Cola 591 ml', Producto.Categoria.BEBIDA, 1500, 'coca-cola.png'),
)
COMBOS = (
    ('completo_sprite', 'Completo + Sprite', 2800, ('completo', 'sprite'), 'combo-completo-sprite.png'),
    ('chorillana_coca_cola', 'Chorillana + Coca-Cola', 12990, ('chorillana', 'coca_cola'), 'combo-chorillana-coca-cola.png'),
)
FOTOS_DIR = Path(__file__).resolve().parents[2] / 'demo' / 'imagenes'
CLAVE_DEMO = 'restaurante-ev4'


class Command(BaseCommand):
    help = 'Prepara cuentas y datos ficticios de EV-4 una sola vez, sin sobrescribir datos existentes.'

    def comprobar_cuentas(self, registro):
        propias = registro.usuarios if registro else {}
        usuarios = {}
        for nombre, _, _, _, anterior in CUENTAS:
            esperado = propias.get(nombre, propias.get(anterior))
            candidatas = list(get_user_model().objects.filter(username__in=(nombre, anterior)))
            for usuario in candidatas:
                if usuario.pk != esperado:
                    raise CommandError(f'Conflicto: {usuario.username} pertenece a una cuenta ajena o no se puede confirmar su origen. No se modificaron datos.')
            if registro and not candidatas:
                raise CommandError(f'No se puede verificar la cuenta {nombre} de la demo. Revisa su identidad; no se modificaron datos.')
            if candidatas:
                usuarios[nombre] = candidatas[0]
        return usuarios

    def reutilizar_demo(self):
        actualizadas = False
        try:
            with transaction.atomic():
                registro = PreparacionDemo.objects.select_for_update().get(pk=CLAVE_DEMO)
                usuarios = self.comprobar_cuentas(registro)
                for nombre, rol, nombres, apellido, _ in CUENTAS:
                    usuario = usuarios[nombre]
                    if usuario.username != nombre or registro.usuarios.get(nombre) != usuario.pk:
                        usuario.username, usuario.first_name, usuario.last_name = nombre, nombres, apellido
                        usuario.email = ''
                        usuario.save(update_fields=['username', 'first_name', 'last_name', 'email'])
                        usuario.groups.set([Group.objects.get(name=rol)])
                        actualizadas = True
                if actualizadas:
                    registro.usuarios = {nombre: usuario.pk for nombre, usuario in usuarios.items()}
                    registro.save(update_fields=['usuarios'])
        except DatabaseError:
            raise CommandError('Conflicto al actualizar las cuentas de la demo. No se modificaron datos.')
        texto = ('Cuentas demo actualizadas: cajera, cocinero y gerente. Se conservaron contraseñas y pedidos.'
                 if actualizadas else 'Demo ya preparada: se conservaron cuentas, contraseñas y datos existentes.')
        self.stdout.write(self.style.SUCCESS(texto))

    def comprobar_catalogo(self):
        if (Producto.objects.filter(nombre__in=[p[1] for p in PRODUCTOS]).exists()
                or Combo.objects.filter(nombre__in=[c[1] for c in COMBOS]).exists()):
            raise CommandError('Hay nombres reservados para la demo ocupados en el catálogo. No se sobrescribieron datos.')

    def handle(self, *args, **options):
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise CommandError('Hay migraciones pendientes. Ejecuta manage.py migrate antes de preparar_demo.')
        registro = PreparacionDemo.objects.filter(pk=CLAVE_DEMO).first()
        self.comprobar_cuentas(registro)
        if registro:
            self.reutilizar_demo()
            return
        self.comprobar_catalogo()
        grupos = {g.name: g for g in Group.objects.filter(name__in=[cuenta[1] for cuenta in CUENTAS])}
        if len(grupos) != len(CUENTAS):
            raise CommandError('Faltan grupos Caja, Cocina o Gerencia. Revisa las migraciones y los grupos antes de continuar.')
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                clave = getpass.getpass('Contraseña de demostración (no se mostrará): ')
                confirmacion = getpass.getpass('Repite la contraseña: ')
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError('Preparación cancelada. Ejecuta el comando en una terminal que permita ocultar la contraseña.')
        if clave != confirmacion:
            raise CommandError('Las contraseñas no coinciden. No se modificaron datos.')
        try:
            for nombre, _, nombres, apellido, _ in CUENTAS:
                validate_password(clave, get_user_model()(username=nombre, first_name=nombres, last_name=apellido))
        except ValidationError as error:
            raise CommandError(' '.join(error.messages))

        try:
            with transaction.atomic():
                registro = PreparacionDemo.objects.select_for_update().filter(pk=CLAVE_DEMO).first()
                self.comprobar_cuentas(registro)
                if registro:
                    self.reutilizar_demo()
                    return
                self.comprobar_catalogo()
                usuarios = {}
                for nombre, rol, nombres, apellido, _ in CUENTAS:
                    usuario = get_user_model().objects.create_user(username=nombre, password=clave,
                        first_name=nombres, last_name=apellido, email='',
                        is_staff=False, is_superuser=False)
                    usuario.groups.add(grupos[rol])
                    usuarios[rol] = usuario
                productos = {llave: Producto.objects.create(nombre=nombre, categoria=categoria, precio=precio)
                             for llave, nombre, categoria, precio, _ in PRODUCTOS}
                combos = {}
                for llave, nombre, precio, componentes, _ in COMBOS:
                    combo = combos[llave] = Combo.objects.create(nombre=nombre, precio=precio)
                    ComboProducto.objects.bulk_create([
                        ComboProducto(combo=combo, producto=productos[componente], cantidad=1)
                        for componente in componentes])
                fecha_base = self.crear_pedidos(usuarios, productos, combos)
                for llave, _, _, _, foto in PRODUCTOS:
                    self.cargar_foto(productos[llave], foto)
                for llave, _, _, _, foto in COMBOS:
                    self.cargar_foto(combos[llave], foto)
                PreparacionDemo.objects.create(clave=CLAVE_DEMO,
                    usuarios={u.username: u.pk for u in usuarios.values()})
        except (ValidationError, DatabaseError) as error:
            detalle = ' '.join(error.messages) if isinstance(error, ValidationError) else 'Conflicto o error de base de datos.'
            raise CommandError('No se pudo preparar la demo. Se revirtieron los cambios. ' + detalle)
        self.stdout.write(self.style.SUCCESS('Demo preparada: 3 cuentas, 4 productos, 2 combos y 5 pedidos ficticios.'))
        self.stdout.write('Cuentas: cajera, cocinero y gerente. Usa la contraseña que acabas de ingresar.')
        self.stdout.write(f'Fecha base de la demo: {fecha_base.isoformat()} (America/Santiago).')

    def cargar_foto(self, articulo, nombre):
        if articulo.foto:
            return
        ruta = FOTOS_DIR / nombre
        if not ruta.is_file():
            self.stderr.write(self.style.WARNING(f'Falta la foto de demo {nombre}. {articulo.nombre} se mostrará sin foto.'))
            return
        with ruta.open('rb') as archivo:
            articulo.foto.save(nombre, File(archivo), save=True)

    def crear_pedidos(self, usuarios, productos, combos):
        completo, sprite, chorillana, coca_cola = [('producto', productos[llave].pk)
                                                for llave in ('completo', 'sprite', 'chorillana', 'coca_cola')]
        oferta = ('combo', combos['completo_sprite'].pk)
        oferta_chorillana = ('combo', combos['chorillana_coca_cola'].pk)
        casos = (
            (0, Pedido.Estado.EN_COCINA, {oferta: 2}, 'Sin mayonesa (pedido ficticio de demo).'),
            (0, Pedido.Estado.EN_PREPARACION, {chorillana: 1, coca_cola: 1}, ''),
            (0, Pedido.Estado.LISTO, {oferta_chorillana: 1, sprite: 1}, ''),
            (1, Pedido.Estado.RETIRADO, {oferta: 2}, ''),
            (3, Pedido.Estado.RETIRADO, {completo: 2, sprite: 1}, ''),
        )
        chile = pytz.timezone('America/Santiago')
        ahora = timezone.now()
        hoy = timezone.localdate(ahora, timezone=chile)
        for dias, estado, seleccion, observaciones in casos:
            pedido = cobrar_pedido(usuarios['Caja'], uuid.uuid4(), seleccion, observaciones=observaciones)
            if estado != Pedido.Estado.EN_COCINA:
                avanzar_pedido(usuarios['Cocina'], pedido, Pedido.Estado.EN_COCINA)
            if estado in (Pedido.Estado.LISTO, Pedido.Estado.RETIRADO):
                avanzar_pedido(usuarios['Cocina'], pedido, Pedido.Estado.EN_PREPARACION)
            if estado == Pedido.Estado.RETIRADO:
                retirar_pedido(usuarios['Caja'], pedido)
            # Fechas simuladas únicamente para pedidos recién creados de esta demo.
            momento = chile.localize(datetime.combine(hoy - timedelta(days=dias), time(12))) if dias else ahora
            cambios = {'creado_en': momento}
            if estado in (Pedido.Estado.LISTO, Pedido.Estado.RETIRADO):
                cambios['listo_en'] = momento
            Pedido.objects.filter(pk=pedido.pk).update(**cambios)
            HistorialPedido.objects.filter(pedido=pedido).update(creado_en=momento)
        return hoy
