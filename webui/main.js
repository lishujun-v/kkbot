import {PluginRuntime} from './core/runtime.js';
import * as notifications from './plugins/notifications/main.js';
import * as navigation from './plugins/navigation/main.js';
import * as flow from './plugins/flow/main.js';
import * as settings from './plugins/settings/main.js';
import * as general from './plugins/settings/general/main.js';
import * as models from './plugins/settings/models/main.js';
import * as pluginSettings from './plugins/settings/plugins/main.js';
import * as inspection from './plugins/inspection/main.js';
import * as help from './plugins/settings/help/main.js';
import * as workbench from './plugins/workbench/main.js';
import * as artifacts from './plugins/artifacts/main.js';
import * as chat from './plugins/chat/main.js';
import * as sessions from './plugins/session/main.js';
import * as messageRenderer from './plugins/message-renderer/main.js';
import * as trajectory from './plugins/trajectory/main.js';
import * as floatingPanel from './plugins/floating-panel/main.js';
import * as planView from './plugins/plan-view/main.js';
import * as kkappsPreview from './plugins/kkapps/preview.js';

import * as indicator from './plugins/evolution/indicator.js';

const pages = [
  {id: 'materials', label: '资料空间', icon: 'folder', order: 10, css: '/plugins/materials/style.css', load: () => import('./plugins/materials/main.js')},
  {id: 'schedules', label: '定时任务', icon: 'clock', order: 20, load: () => import('./plugins/schedules/main.js')},
  {id: 'creation', label: '创作中心', icon: 'edit', order: 20, css: '/plugins/creation/style.css', load: () => import('./plugins/creation/main.js')},
  {id: 'evolution', label: '自我进化', icon: 'refresh-cw', order: 25, css: '/plugins/evolution/style.css', load: () => import('./plugins/evolution/main.js')},
  {id: 'discussion', label: '讨论空间', icon: 'messages-square', order: 40, css: '/discussion.css', load: () => import('./plugins/discussion/main.js')},
  {id: 'kkapps', label: 'kkapps', icon: 'workbench', order: 50, css: '/plugins/kkapps/style.css', load: () => import('./plugins/kkapps/main.js')},
];

const dom = {
  byId: id => document.getElementById(id),
  escapeHTML: value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
};
// The manifest is explicit: only trusted, shipped browser code is executed.
const runtime = new PluginRuntime({dom});
runtime.start([navigation, notifications, flow, settings, general, models, inspection, pluginSettings, help, sessions, messageRenderer, trajectory, artifacts, workbench, floatingPanel, planView, chat, kkappsPreview]).then(async () => {
  const navigation = runtime.services.get('navigation.ui');
  for (const {load, ...route} of pages) {
    navigation.defer(route, async () => {
      const plugin = await load();
      // A failed page must not dispose the shell or other running plugins.
      const child = new PluginRuntime(Object.fromEntries(runtime.services));
      await child.start([plugin]);
      return () => child.dispose();
    });
  }
  await runtime.start([indicator]);
}).catch(error => {
  console.error('WebUI plugin startup failed', error);
  document.getElementById('conversation').textContent = '界面加载失败，请刷新页面或查看浏览器控制台。';
});
