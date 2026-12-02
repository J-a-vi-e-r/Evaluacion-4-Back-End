(() => {
    'use strict';
    const campo = document.querySelector('input[type=file][name=foto]');
    const vista = document.getElementById('foto-preview');
    if (!campo || !vista) return;
    const quitar = document.querySelector('[name="foto-clear"]');
    const imagen = vista.querySelector('img');
    const vacio = vista.querySelector('span');
    let temporal = null;

    function liberar() {
        if (temporal) URL.revokeObjectURL(temporal);
        temporal = null;
    }

    function mostrar() {
        liberar();
        let url = vista.dataset.fotoActual;
        if (quitar && quitar.checked) url = '';
        else if (campo.files[0]) {
            temporal = URL.createObjectURL(campo.files[0]);
            url = temporal;
        }
        imagen.hidden = !url;
        vacio.hidden = Boolean(url);
        vacio.textContent = 'Sin foto';
        if (url) imagen.src = url;
        else imagen.removeAttribute('src');
    }

    campo.addEventListener('change', () => {
        if (quitar && campo.files.length) quitar.checked = false;
        mostrar();
    });
    if (quitar) quitar.addEventListener('change', () => {
        if (quitar.checked) campo.value = '';
        mostrar();
    });
    imagen.addEventListener('error', () => {
        imagen.hidden = true;
        vacio.hidden = false;
        vacio.textContent = 'No se puede mostrar la vista previa.';
    });
    window.addEventListener('pagehide', liberar);
    mostrar();
})();
