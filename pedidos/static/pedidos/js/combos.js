(() => {
    const button = document.getElementById('add-combo-line');
    const total = document.getElementById('id_productos-TOTAL_FORMS');
    const lines = document.getElementById('combo-lines');
    const template = document.getElementById('combo-empty-form');
    if (!button || !total || !lines || !template) return;
    button.addEventListener('click', () => {
        const index = Number(total.value);
        lines.insertAdjacentHTML('beforeend', template.innerHTML.replace(/__prefix__/g, index));
        total.value = index + 1;
        lines.lastElementChild.querySelector('select').focus();
    });
})();
