(() => {
    'use strict';
    const entregas = document.getElementById('pedidos-listos-caja');
    let retirando = false;
    if (entregas) entregas.addEventListener('submit', async evento => {
        evento.preventDefault();
        if (retirando) return;
        retirando = true;
        const formulario = evento.target;
        const boton = formulario.querySelector('button');
        const mensaje = entregas.querySelector('[role=status]');
        boton.disabled = true;
        mensaje.textContent = 'Confirmando retiro…';
        try {
            const respuesta = await fetch(formulario.action, {
                method: 'POST', body: new FormData(formulario), credentials: 'same-origin',
            });
            const html = await respuesta.text();
            const nuevo = new DOMParser().parseFromString(html, 'text/html').getElementById(entregas.id);
            if (!respuesta.ok || !nuevo) throw new Error('Retiro no confirmado');
            entregas.replaceChildren(...nuevo.childNodes);
        } catch (error) {
            mensaje.textContent = 'No se pudo confirmar el retiro. Intenta de nuevo.';
        } finally {
            retirando = false;
            if (boton.isConnected) boton.disabled = false;
        }
    });
})();
