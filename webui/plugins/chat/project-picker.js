/** Browse directories on the local kkbot server and return the selected path. */
export function chooseProjectDirectory(projects) {
  return new Promise(resolve => {
    const dialog = document.createElement('dialog');
    dialog.className = 'project-picker';
    dialog.setAttribute('aria-labelledby', 'project-picker-title');
    dialog.innerHTML = `<header><div><h2 id="project-picker-title">选择项目目录</h2><p>选择一个文件夹作为项目的工作空间</p></div><button type="button" class="picker-close" aria-label="关闭">×</button></header>
      <form class="picker-path-form"><button type="button" class="picker-up" aria-label="返回上级目录" title="返回上级目录">↑</button><input aria-label="目录路径" placeholder="输入绝对路径" autocomplete="off"><button type="submit">前往</button></form>
      <div class="picker-create-bar"><label class="picker-hidden-option"><input type="checkbox" class="picker-show-hidden">显示隐藏目录</label><button type="button" class="picker-new">＋ 新建文件夹</button></div>
      <form class="picker-create-form" hidden><input aria-label="新文件夹名称" placeholder="输入文件夹名称" autocomplete="off" required><button type="submit">创建</button><button type="button" class="picker-create-cancel">取消</button></form>
      <div class="picker-list" aria-label="文件夹列表" aria-live="polite"></div><p class="picker-message" role="status"></p>
      <footer><button type="button" class="picker-cancel">取消</button><button type="button" class="picker-select" disabled>选择此文件夹</button></footer>`;
    document.body.append(dialog);
    const input = dialog.querySelector('.picker-path-form input'), list = dialog.querySelector('.picker-list');
    const createForm = dialog.querySelector('.picker-create-form'), createInput = createForm.querySelector('input');
    const createButton = dialog.querySelector('.picker-new'), pathForm = dialog.querySelector('.picker-path-form');
    const message = dialog.querySelector('.picker-message'), up = dialog.querySelector('.picker-up');
    const showHidden = dialog.querySelector('.picker-show-hidden');
    const select = dialog.querySelector('.picker-select');
    let current = null, parent = null, sequence = 0, selected = null;
    async function navigate(path) {
      const request = ++sequence;
      message.textContent = '正在读取目录…'; select.disabled = true; up.disabled = true; createButton.disabled = true;
      try {
        const data = await projects.browse(path, showHidden.checked);
        if (request !== sequence) return;
        current = data.path; parent = data.parent; input.value = current;
        list.replaceChildren();
        for (const entry of data.directories) {
          const button = document.createElement('button');
          button.type = 'button'; button.className = 'picker-directory';
          const icon = document.createElement('span'); icon.className = 'picker-folder'; icon.setAttribute('aria-hidden', 'true');
          const name = document.createElement('span'); name.textContent = entry.name;
          const arrow = document.createElement('span'); arrow.className = 'picker-arrow'; arrow.textContent = '›'; arrow.setAttribute('aria-hidden', 'true');
          button.append(icon, name, arrow); button.onclick = () => navigate(entry.path); list.append(button);
        }
        message.textContent = data.directories.length ? '' : '此文件夹中没有可显示的子文件夹';
        select.disabled = false; up.disabled = !parent; createButton.disabled = false;
      } catch (error) {
        if (request !== sequence) return;
        message.textContent = error.message || '无法读取目录，请检查路径和访问权限';
        select.disabled = !current || input.value !== current; up.disabled = !parent; createButton.disabled = !current || input.value !== current;
      }
    }
    dialog.querySelector('.picker-path-form').onsubmit = event => { event.preventDefault(); navigate(input.value.trim()); };
    showHidden.onchange = () => navigate(current);
    input.oninput = () => { select.disabled = input.value !== current; createButton.disabled = input.value !== current; };
    createButton.onclick = () => { createForm.hidden = false; createButton.hidden = true; createInput.value = ''; createInput.focus(); };
    dialog.querySelector('.picker-create-cancel').onclick = () => { createForm.hidden = true; createButton.hidden = false; createButton.focus(); };
    createForm.onsubmit = async event => {
      event.preventDefault();
      const name = createInput.value;
      if (!name.trim() || name !== name.trim() || name === '.' || name === '..' || name.includes('/')) {
        message.textContent = '请输入有效的文件夹名称，名称不能包含 / 或首尾空格'; return;
      }
      const buttons = [...createForm.querySelectorAll('button')];
      buttons.forEach(button => button.disabled = true); createInput.disabled = true;
      pathForm.inert = true; list.inert = true; showHidden.disabled = true; select.disabled = true;
      message.textContent = '正在创建文件夹…';
      try {
        const result = await projects.createDirectory(current, name);
        createForm.hidden = true; createButton.hidden = false;
        await navigate(result.path);
      } catch (error) {
        message.textContent = error.message || '无法创建文件夹，请检查访问权限';
        select.disabled = !current;
      } finally {
        buttons.forEach(button => button.disabled = false); createInput.disabled = false;
        pathForm.inert = false; list.inert = false; showHidden.disabled = false;
        if (!createForm.hidden) createInput.focus();
      }
    };
    up.onclick = () => { if (parent) navigate(parent); };
    select.onclick = () => { selected = current; dialog.close(); };
    dialog.querySelector('.picker-close').onclick = dialog.querySelector('.picker-cancel').onclick = () => dialog.close();
    dialog.addEventListener('close', () => { sequence++; dialog.remove(); resolve(selected); }, {once: true});
    dialog.showModal();
    navigate();
  });
}
