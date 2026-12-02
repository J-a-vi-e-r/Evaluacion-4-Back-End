# Evaluacion-4-Back-End

## Instalación y demo local EV-4

Repositorio de entrega: https://github.com/J-a-vi-e-r/Evaluacion-4-Back-End, rama **main**.
Estos pasos son para una instalación nueva en **Windows / PowerShell** con
**Python 3.11**, **Django 5.2.19 LTS**, **Django REST Framework 3.18.3** y SQLite.
Se necesitan Python 3.11 y Git instalados. `python --version` debe indicar 3.11.x;
si hay varias versiones, sustituir `python` por la ruta del ejecutable 3.11.
No es necesario activar el entorno ni cambiar la política de PowerShell.

```powershell
git clone https://github.com/J-a-vi-e-r/Evaluacion-4-Back-End.git
Set-Location '.\Evaluacion-4-Back-End'
python --version
python -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B manage.py migrate
.\.venv\Scripts\python.exe -B manage.py preparar_demo
.\.venv\Scripts\python.exe -B manage.py check
.\.venv\Scripts\python.exe -B manage.py runserver
```

Como alternativa a `git clone`, descargar **Code → Download ZIP** en GitHub,
extraer el ZIP y abrir PowerShell en la carpeta que contiene `manage.py`.
Continuar desde `python --version`. Abrir `http://127.0.0.1:8000/login/` cuando
el servidor indique que está iniciado; detenerlo con Ctrl+C.

Las dependencias están fijadas en `requirements.txt`, incluido `tzdata` para las
zonas horarias en Windows. **El profesor crea su propia `.venv`** en su copia;
el entorno y la base del equipo de desarrollo no se distribuyen.
`migrate` genera las tablas y los tres grupos; la migración `0009_preparacion_demo`
permite reconocer las cuentas creadas por la preparación. No se necesita copiar
la base de desarrollo: una instalación nueva crea su propio `db.sqlite3` local.
Antes de `preparar_demo`, esa SQLite tiene las tablas y los tres grupos, pero no
contiene usuarios, productos, combos ni pedidos. La clave de Django se genera
localmente en `.django-secret-key`, fuera de Git; también se puede proporcionar
mediante la variable de entorno `DJANGO_SECRET_KEY`. No compartir ese archivo.

`preparar_demo` solicita **una sola contraseña elegida por el profesor, común a
las tres cuentas**, y pide repetirla para confirmar, sin mostrarla al escribir.
Debe ejecutarse en una terminal que permita entrada oculta. Esa contraseña se
usa para las tres cuentas; se valida con las reglas de Django y se guarda solo
su hash en la base, nunca en el repositorio ni en la salida del comando.

| Usuario de demo | Nombre visible | Grupo | Comprobación en el navegador |
| --- | --- | --- | --- |
| `gerente` | David Zúñiga | Gerencia | Abrir **Inicio**: ver los cuatro indicadores, calendario, gráfico y CSV. Abrir **Catálogo**, **Historial** y `/api/productos/`. |
| `cocinero` | José Paredes | Cocina | Al iniciar sesión, **Inicio** muestra directamente los pedidos y la composición del combo; avanzar de En cocina a En preparación y a Listo para retirar. `/cocina/` conserva el acceso al mismo panel. |
| `cajera` | Camila Vega | Caja | Al iniciar sesión, **Inicio** abre directamente la compra: armar y cobrar un pedido, abrir su comprobante. En **Retiros**, ver el pedido listo y confirmar su entrega. |

El nombre y el apellido se guardan por separado y se muestran en **Mi perfil**.
El correo de las cuentas nuevas o renombradas queda vacío y no se agrega RUT.

Ninguna cuenta demo tiene `is_staff` ni `is_superuser`. Para cambiar de cuenta,
usar **Cerrar sesión**. Con el servidor iniciado, abrir
`http://127.0.0.1:8000/login/`. Menú y Estado son públicos:
`http://127.0.0.1:8000/menu/` y `http://127.0.0.1:8000/estado/`.

La carga incluye este catálogo y las **seis fotos elegidas**, distribuidas como
recursos de demo en `pedidos/demo/imagenes/`, separados de los medios locales:

| Elemento | Tipo | Precio CLP | Foto incluida |
| --- | --- | --- | --- |
| Completo | Plato | $1.800 | `completo.png` |
| Sprite 591 ml | Bebida | $1.250 | `sprite.png` |
| Chorillana | Plato | $12.500 | `chorillana.png` |
| Coca-Cola 591 ml | Bebida | $1.500 | `coca-cola.png` |
| Completo + Sprite | Combo: 1 Completo y 1 Sprite | $2.800 | `combo-completo-sprite.png` |
| Chorillana + Coca-Cola | Combo: 1 Chorillana y 1 Coca-Cola | $12.990 | `combo-chorillana-coca-cola.png` |

Todos quedan disponibles. El comando copia las fotos al almacenamiento local
`media/productos/` y `media/combos/`; el menú público las muestra con encuadre 4:3.
Una segunda ejecución no duplica archivos ni reemplaza fotos o datos existentes.
Si falta un recurso de foto, informa su nombre y deja el elemento con **Sin foto**.

También crea cinco pedidos ficticios, con detalles e historial generados mediante
los servicios del proyecto. En una SQLite nueva sus números son:

| Pedido | Fecha | Estado | Contenido | Total CLP |
| --- | --- | --- | --- | --- |
| #0001 | Hoy | En cocina | 2 combos Completo + Sprite; observación «Sin mayonesa (pedido ficticio de demo).» | $5.600 |
| #0002 | Hoy | En preparación | 1 Chorillana y 1 Coca-Cola | $14.000 |
| #0003 | Hoy | Listo para retirar | 1 combo Chorillana + Coca-Cola y 1 Sprite | $14.240 |
| #0004 | Ayer | Retirado | 2 combos Completo + Sprite | $5.600 |
| #0005 | Tres días antes | Retirado | 2 Completos y 1 Sprite | $4.850 |

Para demostrar ventas, se simulan fechas en America/Santiago:

| Fecha respecto de la primera carga | Total cobrado | Pedidos cobrados |
| --- | --- | --- |
| Día de la carga | $33.840 | 3 |
| Día anterior | $5.600 | 1 |
| Tres días antes | $4.850 | 1 |

El comando informa su fecha base. Los importes anteriores corresponden solo a
los pedidos iniciales de demo, antes de agregar otras ventas. Las fechas de
pedidos e historial son ficticias y solo se asignan durante la creación inicial.

Se puede volver a ejecutar `manage.py preparar_demo`: no duplica ni restablece
cuentas, contraseñas, catálogo, pedidos, fechas, estados o historial. Tampoco
repone ejemplos eliminados. Si un nombre de cuenta demo está ocupado sin el
registro de preparación correspondiente, informa del conflicto y no modifica
la cuenta. También rechaza nombres reservados del catálogo ya ocupados antes
de la primera carga. La preparación es atómica: un fallo revierte la carga
completa.

Para una demo de la versión anterior, el comando puede reutilizar `demo_caja`,
`demo_cocina` y `demo_gerencia`, renombrándolas a `cajera`, `cocinero` y `gerente`.
Solo lo hace si el registro `PreparacionDemo` confirma sus ID originales y los
nuevos nombres están libres. Actualiza los nombres del perfil, vacía el correo
y asigna el grupo indicado, conservando sus ID, contraseñas, pedidos e historial.
No vuelve a pedir la contraseña ni carga otros pedidos. Todas las comprobaciones
se realizan antes de actualizar: si hay un conflicto o el origen no se puede
confirmar, informa del caso y revierte la actualización completa, sin crear
cuentas duplicadas. Una ejecución posterior conserva los perfiles ya preparados.
Las instalaciones de demo anteriores conservan su catálogo; el catálogo de seis
fotos se carga al preparar una instalación nueva, sin modificar la base anterior.

### Verificación de la entrega

El 2 de diciembre de 2026 se ensayaron estos comandos desde una copia sin entorno,
base ni medios locales: Windows, Python 3.11.9 y las dependencias exactas de
`requirements.txt`. Pasaron **239 pruebas**, `manage.py check`,
`makemigrations --check --dry-run` y `pip check`. Se verificaron en Edge de PC los
tres inicios de sesión, sus paneles y perfiles, la API GET, las seis fotos del
menú y el buscador público. `preparar_demo` se ejecutó en una consola real con
clave y confirmación ocultas; la segunda ejecución conservó todas las filas y fotos.

## Prueba local separada con Django 5.2

La actualización se comprobó con Python 3.11.0, Django 5.2.19 y DRF 3.18.3.
Django 5.2 [admite Python 3.11](https://docs.djangoproject.com/en/5.2/releases/5.2/#python-compatibility)
y [DRF declara soporte para Django 5.2](https://www.django-rest-framework.org/#requirements).
Al verificar PyPI el 2 de diciembre de 2026, 5.2.19 era el último parche 5.2
descargable; las notas de 5.2.20 ya estaban publicadas, pero sus archivos aún no.
No se necesitó cambiar vistas, permisos, modelos ni migraciones de la aplicación.
Esta preparación local no configura ni publica un despliegue.

Desde la raíz del repositorio, estos comandos crean un entorno y una SQLite
independientes en la carpeta temporal de Windows. `.venv` solo aporta el
ejecutable de Python 3.11.0; no se modifica. Todos los comandos Django de este
bloque seleccionan explícitamente `settings_prueba`, que no usa `db.sqlite3`.

```powershell
$prueba = Join-Path $env:TEMP ('restaurante-prueba-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -m venv "$prueba\venv"
$pythonPrueba = Join-Path $prueba 'venv\Scripts\python.exe'
& $pythonPrueba -m pip install -r requirements.txt
@'
from pathlib import Path
from restaurante.settings import *

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': Path(__file__).with_name('prueba.sqlite3'), 'TEST': {'NAME': ':memory:'}}}
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
'@ | Set-Content -LiteralPath "$prueba\settings_prueba.py" -Encoding UTF8
$env:PYTHONPATH = "$PWD;$prueba"
& $pythonPrueba -B manage.py migrate --settings=settings_prueba
& $pythonPrueba -B manage.py preparar_demo --settings=settings_prueba
& $pythonPrueba -B manage.py check --settings=settings_prueba
& $pythonPrueba -B manage.py test pedidos --settings=settings_prueba
& $pythonPrueba -B manage.py runserver 127.0.0.1:8765 --settings=settings_prueba --noreload
```

Elegir y confirmar la contraseña oculta al preparar la demo. En Edge de escritorio,
abrir `http://127.0.0.1:8765/login/` e iniciar sesión con `gerente`, `cocinero` o
`cajera`. Comprobar **Mi perfil**, el Inicio de Gerencia y su calendario, Cocina,
el cobro y los retiros de Caja. Con Gerencia, abrir `/api/productos/` y demostrar
GET y POST según la sección de API. Menú y Estado siguen siendo públicos.
Cerrar el servidor con Ctrl+C. La carpeta temporal es desechable; la demo original
conserva su entorno y su base. No usar sus comandos de migración para esta prueba.

## Fotos de productos y combos

Gerencia puede agregar una foto opcional desde **Catálogo → Agregar producto**,
**Agregar combo** o **Editar**. Se aceptan JPEG, PNG y WebP de hasta 5 MB (5 × 1024 × 1024 bytes).
El servidor comprueba el formato real y que Pillow pueda decodificar la imagen;
el nombre o el tipo declarado del archivo no bastan. Se utiliza
[Pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/), fijado en `requirements.txt`.

Para probarlo con el runserver normal, desde PowerShell en el repositorio:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B manage.py migrate
.\.venv\Scripts\python.exe -B manage.py runserver
```

`migrate` aplica `0010_producto_foto` y `0011_combo_foto`: los elementos anteriores
a cada migración se conservan y quedan sin foto. Las pruebas usan SQLite y medios
temporales. Los componentes y el precio fijo del combo se editan en el mismo formulario.

Abrir `http://127.0.0.1:8000/login/` como Gerencia, entrar al catálogo y elegir
un archivo del PC. La vista previa aparece antes de guardar. En la edición,
dejar el selector vacío conserva la foto, seleccionar otra la reemplaza y
**Quitar foto** deja el producto o combo sin imagen al guardar. Si hay errores, la foto
anterior permanece guardada; el navegador exige volver a elegir el archivo.

Abrir `/menu/` sin sesión para ver las fotos y los espacios **Sin foto**, ambos
con proporción 4:3. Los archivos se guardan en `media/productos/` y `media/combos/` mediante el
almacenamiento de Django, con nombres generados. `media/` queda fuera de Git y
el runserver los sirve bajo `/media/` únicamente en desarrollo (`DEBUG=True`).
Al quitar o reemplazar una foto, Django conserva el archivo anterior en medios;
no se añadió limpieza automática de archivos. La API JSON de productos sigue
aceptando los mismos campos y crea productos sin imagen.

## Caja y comprobantes

```powershell
.\.venv\Scripts\python.exe -B manage.py migrate
.\.venv\Scripts\python.exe -B manage.py runserver
```

1. Gerencia mantiene los productos, los combos y su disponibilidad.
2. Iniciar sesión con una cuenta del grupo **Caja** y pulsar **Inicio** (`/`). `/caja/` conserva el acceso compatible al cobro; **Retiros** abre `/caja/retiros/`.
3. Seleccionar cantidades entre 0 y 99 y pulsar **Confirmar pago**.
4. Django valida la disponibilidad, calcula el total y guarda el pedido y sus detalles en una sola transacción, con estado inicial **En cocina**.
5. Se abre `/comprobante/<id>/`, accesible al cajero responsable. Recargar o imprimir no crea otro pedido: se leen las cantidades, nombres y precios guardados, aunque después cambie el catálogo.

El resumen del navegador es orientativo; no se utiliza para calcular el cobro en el servidor. Cada formulario tiene un código único para reutilizar el pedido si se repite el mismo envío. Los combos se cobran por su precio fijo, no sumando otra vez sus componentes. No se integra una pasarela de pagos: confirmar registra el cobro realizado en Caja.

La migración `0003_pedidos_caja` crea las tablas de pedidos y detalles sin modificar el catálogo. Cocina muestra los pedidos guardados y permite avanzar de **En cocina** a **En preparación** y luego a **Listo para retirar**, mediante acciones POST reservadas al grupo Cocina. La pantalla pública `/estado/` muestra los pedidos en preparación y los listos para retirar.

La migración `0004_pedido_listo_en` agrega la fecha real en que Cocina marca el pedido como listo. Estado muestra «Listo desde las HH:MM» cuando existe esa fecha y «Listo para retirar» en pedidos antiguos sin ella. Repetir el envío conserva la primera hora, y el comprobante mantiene la fecha y el total del cobro original.

En Caja, los controles **− / cantidad / +** y el campo editable respetan el rango de 0 a 99. El buscador filtra productos y combos por nombre sin distinguir mayúsculas ni tildes; conserva las cantidades, el resumen y el total aunque oculte filas. Pulsar Enter en la búsqueda no confirma el pago.

Pruebas con base aislada:

```powershell
.\.venv\Scripts\python.exe -B manage.py test pedidos
```

## API de productos (RF13)

Se utiliza **Django REST Framework 3.18.3**, fijado en `requirements.txt`, con
Python 3.11.0 y Django 5.2.19. Los [requisitos oficiales de DRF](https://www.django-rest-framework.org/#requirements)
incluyen Django 5.2 y Python 3.11.

Para instalar las dependencias en el entorno de la prueba separada, conservando
el entorno anterior de la demo:

```powershell
& $pythonPrueba -m pip install -r requirements.txt
```

La API usa el modelo `Producto` y la misma base configurada para el catálogo web.
No necesita tablas ni migraciones adicionales.

| Método y ruta | Resultado |
| --- | --- |
| `GET /api/productos/` | `200`: lista JSON de todos los productos, incluidos los no disponibles, ordenados por categoría, nombre e identificador. |
| `POST /api/productos/` | `201`: crea un producto y devuelve su representación JSON. Los datos inválidos devuelven `400` con errores por campo. |

Ambos métodos requieren una sesión iniciada con una cuenta activa del grupo
**Gerencia**, usando el login existente en `/login/`. Caja, Cocina y las visitas
sin sesión reciben `403` y no pueden consultar ni crear productos. Tener permisos
de administrador sin pertenecer a Gerencia tampoco concede acceso a esta API.
El POST usa `Content-Type: application/json` y requiere CSRF al autenticarse por
sesión. Para obtener JSON en vez de la interfaz HTML, usar `Accept: application/json`
o abrir `/api/productos/?format=json`.

| Campo | Consulta | Escritura y validación |
| --- | --- | --- |
| `id` | Sí | Solo lectura; lo asigna Django. |
| `nombre` | Sí | Obligatorio, hasta 150 caracteres; no puede quedar vacío. |
| `categoria` | Sí | Obligatoria: `plato` o `bebida`. |
| `precio` | Sí | Obligatorio: entero positivo en pesos chilenos, sin símbolos ni separadores. |
| `disponible` | Sí | Booleano; si se omite, queda en `true`. |

Solo se guardan los cuatro campos editables indicados; el identificador enviado
por el cliente no reemplaza un producto existente. PUT, PATCH y DELETE no están
habilitados.

Ejemplo de cuerpo JSON válido:

```json
{
  "nombre": "Jugo de naranja",
  "categoria": "bebida",
  "precio": 2500,
  "disponible": true
}
```

### Demostración desde el navegador del PC

Con el servidor en ejecución:

1. Abrir `/login/` e iniciar sesión con una cuenta de Gerencia.
2. Abrir `/api/productos/` en el mismo navegador. La interfaz navegable de DRF
   muestra el resultado del GET y los productos existentes.
3. En el formulario de POST, seleccionar `application/json` en **Media type**
   y pegar el ejemplo anterior en **Content**. Pulsar **POST**. La interfaz
   envía el CSRF de la sesión y muestra `201 Created` con el producto y su `id`.
4. Usar **GET** para volver a listar los productos y abrir `/gerencia/#productos`
   para comprobar que el mismo producto aparece en el catálogo web.
5. Repetir el POST con `"precio": 0`: devuelve `400 Bad Request` y no guarda otro
   producto. Con Caja, Cocina o sin sesión, abrir la ruta devuelve `403`.

Las pruebas de `pedidos/test_api.py` verifican JSON, validaciones, roles, CSRF y
la integración con el catálogo usando la base de pruebas aislada de Django.

## Uso de inteligencia artificial

En este proyecto se utilizó OpenAI Codex como asistencia para revisar requisitos,
planificar e implementar cambios sobre el código existente: Inicio por rol,
separación de compra y retiros en Caja, dashboard de Gerencia, exportación CSV,
API, historial, búsqueda, filtros, paginación, eliminación del catálogo y
preparación de la demo, fotos opcionales del catálogo y buscador público. También ayudó a revisar permisos y el flujo de pedidos,
redactar documentación y ejecutar pruebas con SQLite aislada y revisiones de
escritorio en Edge, incluido el ensayo de instalación limpia para la entrega. Se consultó documentación oficial para elegir una versión
de DRF compatible. El equipo es responsable de revisar, comprender y explicar
el código que entregue. Las cuentas y los pedidos de demostración son ficticios;
sus contraseñas se eligen localmente al preparar la demo.
