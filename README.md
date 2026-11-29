# Evaluacion-4-Back-End

## Caja y comprobantes

```powershell
.\.venv\Scripts\python.exe -B manage.py migrate
.\.venv\Scripts\python.exe -B manage.py runserver
```

1. Gerencia mantiene los productos, los combos y su disponibilidad.
2. Iniciar sesión con una cuenta del grupo **Caja** y abrir `/caja/` desde la navegación.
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
