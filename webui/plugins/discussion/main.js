import {discussions} from './api.js';
import {openDiscussionForm} from './form.js';
import {createRoundtable, element, icon, statusLabels} from './roundtable.js';

export const name = 'discussion';
export const inject = ['dom', 'projects', 'message.renderer', 'navigation.ui'];

const interval = 1500;
const dateFormat = new Intl.DateTimeFormat('zh-CN', {dateStyle: 'medium', timeStyle: 'short'});

export function apply(ctx) {
  const $ = ctx.get('dom').byId;
  const {render} = ctx.get('message.renderer');
  const projects = ctx.get('projects');
  const navigation = ctx.get('navigation.ui');
  const panel = element('section', 'discussion-space');
  panel.setAttribute('aria-label', '讨论空间');
  panel.innerHTML = `
    <p class="discussion-connection" role="status" hidden></p>
    <span class="discussion-progress" role="status"></span>
    <div class="discussion-scroll">
      <div class="discussion-page">
        <section class="discussion-directory" aria-label="讨论列表">
          <header class="discussion-directory-heading">
            <span class="discussion-count"></span>
            <button type="button" class="discussion-primary discussion-create">${icon('plus')}新建讨论</button>
          </header>
          <div class="discussion-list-content" aria-live="polite"></div>
        </section>
        <section class="discussion-detail-view" aria-label="讨论详情" hidden>
          <a class="discussion-all" href="#discussion">${icon('arrow-left')}全部讨论</a>
          <div class="discussion-detail-content"></div>
        </section>
      </div>
    </div>`;
  ctx.onDispose(navigation.register({
    id: 'discussion', panel,
    chatHost: () => panel.querySelector(location.hash === '#discussion'
      ? '.discussion-directory-heading' : '.discussion-detail-view'),
    context: () => detail.hidden
      ? {discussions: summaries.slice(0, 40).map(({id, topic, status}) => ({id, topic, status}))}
      : roundtable?.context(),
  }));

  const directory = panel.querySelector('.discussion-directory');
  const rows = panel.querySelector('.discussion-list-content');
  const detail = panel.querySelector('.discussion-detail-view');
  const detailContent = panel.querySelector('.discussion-detail-content');
  const scroll = panel.querySelector('.discussion-scroll');
  const notice = panel.querySelector('.discussion-connection');
  const progress = panel.querySelector('.discussion-progress');
  let summaries = [], listKey, timer, locationVersion = 0, activeRevision = -1, disposed = false;
  let resuming = false, roundtable;

  function go(id) {
    navigation.open('discussion', id ? '/' + id : '');
  }

  function followLink(link, id) {
    link.onclick = event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      go(id);
    };
  }

  function onNew() {
    if (document.querySelector('dialog.discussion-dialog')) return;
    openDiscussionForm({projects, modelSelect: $('model-select'), onCreate: state => go(state.id)});
  }

  function renderList(items) {
    const active = items.filter(item => item.status === 'running').length;
    directory.querySelector('.discussion-count').textContent = `共 ${items.length} 个讨论` + (active ? ` · ${active} 个进行中` : '');
    const focused = rows.contains(document.activeElement) ? document.activeElement.dataset.discussionId : null;
    if (!items.length) {
      const empty = element('div', 'discussion-empty');
      const mark = element('span', 'discussion-empty-mark');
      mark.innerHTML = icon('messages-square');
      empty.append(mark, element('h2', '', '还没有讨论'),
        element('p', '', '选择一个议题，让不同角色围绕同一个目标展开讨论。'));
      rows.replaceChildren(empty);
      return;
    }
    const list = element('ul', 'discussion-list');
    for (const item of items) {
      const row = element('li');
      const link = element('a', 'discussion-list-row');
      link.href = '#discussion/' + item.id;
      link.dataset.discussionId = item.id;
      followLink(link, item.id);
      const glyph = element('span', 'discussion-list-icon');
      glyph.innerHTML = icon('messages-square');
      const meta = element('div', 'discussion-list-meta');
      meta.append(element('strong', '', item.topic));
      const updated = new Date(item.updated_at);
      if (Number.isFinite(updated.getTime())) {
        const time = element('time', '', '更新于 ' + dateFormat.format(updated));
        time.dateTime = item.updated_at;
        meta.append(time);
      }
      const state = element('span', 'discussion-badge', statusLabels[item.status]);
      state.dataset.status = item.status;
      const arrow = element('span', 'discussion-list-arrow');
      arrow.innerHTML = icon('chevron-right');
      link.append(glyph, meta, state, arrow);
      row.append(link);
      list.append(row);
    }
    rows.replaceChildren(list);
    if (focused) [...list.querySelectorAll('a')].find(link => link.dataset.discussionId === focused)?.focus({preventScroll: true});
  }

  async function resumeDiscussion(id, button) {
    if (resuming) return;
    const version = locationVersion;
    resuming = button.disabled = true;
    try {
      await discussions.resume(id);
      if (version === locationVersion) route(false);
    } catch (error) {
      if (version === locationVersion) showNotice(error.message);
    } finally {
      resuming = button.disabled = false;
    }
  }

  function showNotice(text = '') {
    notice.hidden = !text;
    notice.textContent = text;
  }

  function later(fn) {
    if (!disposed) timer = setTimeout(fn, interval);
  }

  async function loadDetail(id, version) {
    try {
      const state = await discussions.get(id);
      if (disposed || version !== locationVersion) return;
      showNotice();
      if (activeRevision !== state.revision) {
        activeRevision = state.revision;
        if (!roundtable) {
          roundtable = createRoundtable(state, render, resumeDiscussion);
          detailContent.replaceChildren(roundtable.root);
        }
        const label = roundtable.update(state);
        if (progress.textContent !== label) progress.textContent = label;
      }
      if (state.status === 'running') later(() => loadDetail(id, version));
    } catch (error) {
      if (disposed || version !== locationVersion) return;
      if (error.status === 404) {
        roundtable = null;
        detailContent.replaceChildren(element('p', 'discussion-loading', error.message));
        return;
      }
      showNotice(error.message + '，正在重新连接…');
      later(() => loadDetail(id, version));
    }
  }

  async function showList(version) {
    try {
      const items = await discussions.list();
      if (disposed || version !== locationVersion) return;
      showNotice();
      const snapshot = JSON.stringify(items);
      if (snapshot !== listKey) {
        summaries = items;
        listKey = snapshot;
        renderList(items);
      }
      if (items.some(item => item.status === 'running')) later(() => showList(version));
    } catch (error) {
      if (disposed || version !== locationVersion) return;
      showNotice(error.message + '，正在重新连接…');
      later(() => showList(version));
    }
  }

  function route(resetScroll = true) {
    const version = ++locationVersion;
    clearTimeout(timer);
    if (panel.hidden) return;
    const match = location.hash.match(/^#discussion(?:\/([0-9a-f]{32}))?$/);
    const id = match?.[1];
    const showDetail = !match || Boolean(id);
    if (resetScroll && (showDetail ? directory : detail).contains(document.activeElement)) {
      panel.focus({preventScroll: true});
    }
    directory.hidden = showDetail;
    detail.hidden = !showDetail;
    activeRevision = -1;
    showNotice();
    progress.textContent = '';
    if (resetScroll) {
      roundtable = null;
      scroll.scrollTop = 0;
    }
    if (!match) {
      detailContent.replaceChildren(element('p', 'discussion-loading', '讨论链接无效。'));
    } else if (id) {
      if (resetScroll) detailContent.replaceChildren(element('p', 'discussion-loading', '正在加载讨论…'));
      loadDetail(id, version);
    } else {
      if (listKey === undefined) rows.replaceChildren(element('p', 'discussion-loading', '正在加载讨论…'));
      showList(version);
    }
  }

  panel.querySelector('.discussion-create').onclick = onNew;
  followLink(panel.querySelector('.discussion-all'));
  const onRoute = () => route();
  window.addEventListener('hashchange', onRoute);
  route();
  ctx.onDispose(() => {
    disposed = true;
    clearTimeout(timer);
    window.removeEventListener('hashchange', onRoute);
  });
}
