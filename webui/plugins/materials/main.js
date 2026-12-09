import {element} from '../workbench/dom.js';
import {fileBrowser} from '../workbench/files.js';

export const name = 'materials';
export const inject = ['dom', 'navigation.ui', 'message.renderer', 'chat.references'];

export function apply(ctx) {
  const navigation = ctx.get('navigation.ui');
  const references = ctx.get('chat.references');
  const workdir = ctx.get('dom').byId('workdir');
  const panel = element('section', 'rail-page materials-page');
  panel.setAttribute('aria-label', '资料空间');
  const header = element('header', 'rail-page-heading');
  header.append(element('h1', '', '资料空间'));
  const browser = fileBrowser(ctx.get('message.renderer'), reference => {
    const added = references.add(reference);
    if (added) {
      navigation.open('home');
      ctx.get('dom').byId('prompt').focus();
    }
    return added;
  });
  panel.append(header, browser.pane);
  ctx.onDispose(browser.dispose);
  ctx.onDispose(navigation.register({
    id: 'materials', label: '资料空间', icon: 'folder', order: 10, panel,
    enter() {
      browser.setWorkdir(workdir.value.trim());
      browser.load();
    },
  }));
}
