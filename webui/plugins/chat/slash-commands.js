const commands = [
  {name: 'clear', description: '清空当前会话历史'},
  {name: 'new', description: '新建会话，保留旧记录'},
  {name: 'compact', description: '压缩后续对话的上下文'},
];

export function slashCommand(value) {
  const [token, argument] = value.normalize('NFKC').trim().toLowerCase().split(/\s+/, 2);
  const name = commands.find(command => token === '/' + command.name)?.name;
  return name ? {name, hasArguments: Boolean(argument)} : null;
}

export function commandMatches(value) {
  const query = /^\/([a-z]*)$/i.exec(value.normalize('NFKC').trim());
  return query ? commands.filter(command => command.name.startsWith(query[1].toLowerCase())) : [];
}

export function setupSlashCommands(input, execute) {
  const list = document.createElement('ul');
  list.id = 'slash-command-list';
  list.className = 'slash-command-list';
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', '会话命令');
  list.hidden = true;
  input.before(list);
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-controls', list.id);
  let matches = [], active = -1;

  function select(index) {
    active = index;
    for (const [i, option] of Array.from(list.children).entries()) {
      option.setAttribute('aria-selected', String(index === i));
    }
    if (index < 0) input.removeAttribute('aria-activedescendant');
    else {
      const option = list.children[index];
      input.setAttribute('aria-activedescendant', option.id);
      option.scrollIntoView({block: 'nearest'});
    }
  }

  function close() {
    list.hidden = true;
    input.removeAttribute('aria-activedescendant');
  }

  function choose(name) {
    close();
    execute(name);
  }

  function show(event) {
    matches = event.isComposing ? [] : commandMatches(input.value);
    if (!matches.length) return close();
    list.replaceChildren(...matches.map(command => {
      const option = document.createElement('li');
      option.id = list.id + '-' + command.name;
      option.setAttribute('role', 'option');
      const label = document.createElement('code');
      label.textContent = '/' + command.name;
      const description = document.createElement('span');
      description.textContent = command.description;
      option.append(label, description);
      option.addEventListener('pointerdown', event => event.preventDefault());
      option.addEventListener('click', () => choose(command.name));
      return option;
    }));
    list.hidden = false;
    select(matches.length === 1 ? 0 : -1);
  }

  const keydown = event => {
    if (list.hidden || event.isComposing) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const delta = event.key === 'ArrowDown' ? 1 : -1;
      select(active < 0 ? (delta > 0 ? 0 : matches.length - 1) : (active + delta + matches.length) % matches.length);
    } else if (event.key === 'Enter' && !event.shiftKey && !event.altKey && active >= 0) {
      event.preventDefault();
      choose(matches[active].name);
    } else if (event.key === 'Enter' && !event.shiftKey && !event.altKey && !slashCommand(input.value)) {
      event.preventDefault();
    }
  };

  input.addEventListener('input', show);
  input.addEventListener('compositionend', show);
  input.addEventListener('blur', close);
  input.addEventListener('keydown', keydown);
  return {
    close,
    dispose() {
      close();
      input.removeAttribute('aria-autocomplete');
      input.removeAttribute('aria-controls');
      input.removeEventListener('input', show);
      input.removeEventListener('compositionend', show);
      input.removeEventListener('blur', close);
      input.removeEventListener('keydown', keydown);
      list.remove();
    },
  };
}
