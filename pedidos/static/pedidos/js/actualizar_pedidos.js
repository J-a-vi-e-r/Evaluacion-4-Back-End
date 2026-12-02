(() => {
    'use strict';
    const panel = document.getElementById('pedidos-vivos');
    if (!panel) return;
    const intervalo = Number(panel.dataset.intervalo) || 10000;
    const buscador = document.getElementById('buscar-pedido');
    const sinResultados = document.getElementById('busqueda-sin-resultados');
    let temporizador;
    let consulta = null;
    let enviando = false;
    let pendiente = false;

    function filtrar() {
        if (!buscador) return;
        const texto = buscador.value.trim();
        // Comparar como texto evita perder precisión con números de pedido largos.
        const numero = /^#?\d+$/.test(texto) ? texto.replace(/^#?0*/, '') || '0' : null;
        let visibles = 0;
        panel.querySelectorAll('[data-numero-pedido]').forEach(pedido => {
            const coincide = !texto || pedido.dataset.numeroPedido === numero;
            pedido.classList.toggle('d-none', !coincide);
            if (coincide) visibles++;
        });
        panel.querySelectorAll('[data-estado-vacio]').forEach(mensaje => mensaje.classList.toggle('d-none', Boolean(texto)));
        sinResultados.hidden = !texto || visibles > 0;
    }

    function programar(espera = intervalo) {
        clearTimeout(temporizador);
        if (!document.hidden && !enviando) temporizador = setTimeout(actualizar, espera);
    }

    function detener() {
        clearTimeout(temporizador);
        if (consulta) consulta.abort();
    }

    function comparar(elemento) {
        const copia = elemento.cloneNode(true);
        // Django cambia la mascara CSRF en cada GET, aunque los pedidos sean iguales.
        copia.querySelectorAll('[name=csrfmiddlewaretoken]').forEach(campo => campo.removeAttribute('value'));
        // El filtro local no es un cambio de los datos recibidos de Django.
        copia.querySelectorAll('[data-numero-pedido], [data-estado-vacio]').forEach(elemento => elemento.classList.remove('d-none'));
        return copia.innerHTML;
    }

    async function actualizar() {
        clearTimeout(temporizador);
        if (document.hidden || enviando) return;
        if (consulta) { pendiente = true; return; }
        const control = new AbortController();
        consulta = control;
        const limite = setTimeout(() => control.abort(), 10000);
        try {
            const respuesta = await fetch(window.location.href, {
                credentials: 'same-origin', cache: 'no-store', signal: control.signal,
            });
            if (!respuesta.ok || respuesta.redirected) return;
            const html = await respuesta.text();
            if (control.signal.aborted || document.hidden || enviando) return;
            const nuevo = new DOMParser().parseFromString(html, 'text/html').getElementById(panel.id);
            // Conservar los controles mientras alguien los usa; consultar de nuevo al salir.
            if (!nuevo || panel.contains(document.activeElement)) return;
            if (comparar(panel) !== comparar(nuevo)) {
                panel.replaceChildren(...nuevo.childNodes);
                filtrar();
            }
        } catch (error) {
            // Conservar el contenido y volver a intentar en el siguiente intervalo.
        } finally {
            clearTimeout(limite);
            consulta = null;
            const espera = pendiente ? 0 : intervalo;
            pendiente = false;
            programar(espera);
        }
    }

    panel.addEventListener('focusout', () => programar(0));
    panel.addEventListener('submit', evento => {
        if (evento.defaultPrevented) return;
        enviando = true;
        pendiente = false;
        detener();
    });
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) detener();
        else actualizar();
    });
    window.addEventListener('pagehide', () => {
        enviando = true;
        detener();
    });
    window.addEventListener('pageshow', evento => {
        if (evento.persisted) {
            enviando = false;
            actualizar();
        }
    });
    if (buscador) buscador.addEventListener('input', filtrar);
    filtrar();
    programar();
})();
