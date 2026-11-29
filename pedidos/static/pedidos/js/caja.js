(() => {
    'use strict';
    const form = document.getElementById('form-caja');
    if (!form) return;
    const cantidades = [...form.querySelectorAll('.caja-cantidad')];
    const controles = [...form.querySelectorAll('.caja-ajustar-cantidad')].map(boton => ({
        boton, campo: boton.closest('.caja-control').querySelector('.caja-cantidad'),
    }));
    const resumen = document.getElementById('resumen-caja');
    const vacio = document.getElementById('caja-vacio');
    const total = document.getElementById('total-caja');
    const confirmar = document.getElementById('confirmar-pago');
    const estado = document.getElementById('caja-envio');
    const pesos = new Intl.NumberFormat('es-CL', {style: 'currency', currency: 'CLP'});
    const buscador = document.getElementById('buscar-catalogo');
    const sinCoincidencias = document.getElementById('catalogo-sin-coincidencias');
    const catalogoVacio = document.getElementById('catalogo-vacio');
    const grupos = [...form.querySelectorAll('.caja-catalogo-grupo')];
    const normalizar = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es').trim();
    const filas = [...form.querySelectorAll('.caja-fila')].map(elemento => ({
        elemento, nombre: normalizar(elemento.dataset.nombre),
    }));
    let enviando = false;
    function filtrar() {
        if (!buscador) return;
        const consulta = normalizar(buscador.value);
        let coincidencias = 0;
        filas.forEach(fila => {
            const visible = fila.nombre.includes(consulta);
            fila.elemento.hidden = !visible;
            if (visible) coincidencias++;
        });
        grupos.forEach(grupo => {
            grupo.hidden = !grupo.querySelector('.caja-fila:not([hidden])');
        });
        sinCoincidencias.hidden = !consulta || coincidencias > 0;
        if (catalogoVacio) catalogoVacio.hidden = Boolean(consulta);
    }
    if (buscador) {
        buscador.addEventListener('input', filtrar);
        buscador.addEventListener('search', filtrar);
        buscador.addEventListener('keydown', evento => {
            if (evento.key === 'Enter') evento.preventDefault();
        });
    }
    function actualizar() {
        let suma = 0;
        let seleccionados = 0;
        const valido = cantidades.every(campo => campo.checkValidity());
        controles.forEach(({boton, campo}) => {
            const cantidad = Number.isFinite(campo.valueAsNumber) ? campo.valueAsNumber : Number(campo.min);
            boton.disabled = enviando || (Number(boton.dataset.cambio) < 0
                ? cantidad <= Number(campo.min) : cantidad >= Number(campo.max));
        });
        resumen.replaceChildren();
        cantidades.forEach(campo => {
            const cantidad = Number(campo.value || 0);
            if (!Number.isInteger(cantidad) || cantidad < 1 || cantidad > 99) return;
            const subtotal = cantidad * Number(campo.dataset.precio);
            suma += subtotal;
            seleccionados++;
            const fila = document.createElement('li');
            const nombre = document.createElement('span');
            const importe = document.createElement('span');
            nombre.textContent = `${cantidad} × ${campo.dataset.nombre}`;
            importe.textContent = pesos.format(subtotal);
            fila.append(nombre, importe);
            resumen.append(fila);
        });
        resumen.hidden = !seleccionados;
        vacio.hidden = valido && seleccionados > 0;
        vacio.textContent = valido ? 'Selecciona al menos un producto o combo.' : 'Ingresa cantidades enteras entre 0 y 99.';
        total.value = valido ? pesos.format(suma) : '—';
        confirmar.disabled = enviando || !valido || !seleccionados;
    }
    form.addEventListener('input', actualizar);
    form.addEventListener('click', evento => {
        const boton = evento.target.closest('.caja-ajustar-cantidad');
        if (!boton || boton.disabled || enviando) return;
        const campo = boton.closest('.caja-control').querySelector('.caja-cantidad');
        campo.stepUp(Number(boton.dataset.cambio));
        campo.dispatchEvent(new Event('input', {bubbles: true}));
    });
    form.addEventListener('submit', evento => {
        if (enviando) { evento.preventDefault(); return; }
        actualizar();
        if (confirmar.disabled || !form.reportValidity()) { evento.preventDefault(); return; }
        enviando = true;
        actualizar();
        confirmar.textContent = 'Guardando pedido…';
        estado.textContent = 'Esperando confirmación del servidor.';
    });
    window.addEventListener('pageshow', () => {
        enviando = false;
        confirmar.textContent = 'Confirmar pago';
        estado.textContent = '';
        actualizar();
        filtrar();
    });
    actualizar();
    filtrar();
})();
