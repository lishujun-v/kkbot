// Keep the native select as the value source for the chat plugin.
export function setupComposerPickers(selects) {
  const pickers = selects.map(select => {
    const label = select.parentElement;
    const picker = document.createElement('details');
    picker.className = 'composer-picker';
    const summary = document.createElement('summary');
    summary.setAttribute('aria-label', select.getAttribute('aria-label'));
    const value = document.createElement('span');
    const arrow = label.querySelector('svg').cloneNode(true);
    summary.append(value, arrow);
    const menu = document.createElement('div');
    menu.className = 'composer-picker-menu';
    const buttons = [...select.options].map(option => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = option.textContent;
      button.onclick = () => {
        select.value = option.value;
        select.dispatchEvent(new Event('change', {bubbles: true}));
        picker.open = false;
        summary.focus();
      };
      menu.append(button);
      return button;
    });
    const sync = () => {
      value.textContent = select.selectedOptions[0]?.textContent || '';
      buttons.forEach((button, index) => button.setAttribute('aria-pressed', String(select.options[index].selected)));
    };
    select.addEventListener('change', sync);
    sync();
    picker.append(summary, menu);
    label.hidden = true;
    label.after(picker);
    return {picker, label, select, sync, summary};
  });
  const closeOutside = event => pickers.forEach(({picker}) => {
    if (!picker.contains(event.target)) picker.open = false;
  });
  const closeEscape = event => {
    if (event.key !== 'Escape') return;
    pickers.forEach(({picker, summary}) => {
      if (picker.open) { picker.open = false; summary.focus(); }
    });
  };
  document.addEventListener('click', closeOutside);
  document.addEventListener('keydown', closeEscape);
  return () => {
    document.removeEventListener('click', closeOutside);
    document.removeEventListener('keydown', closeEscape);
    pickers.forEach(({picker, label, select, sync}) => {
      select.removeEventListener('change', sync);
      picker.remove();
      label.hidden = false;
    });
  };
}
