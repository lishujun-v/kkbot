import * as notifications from './plugins/notifications/main.js';
import * as navigation from './plugins/navigation/main.js';
import * as flow from './plugins/flow/main.js';
import * as settings from './plugins/settings/main.js';
import * as general from './plugins/settings/general/main.js';
import * as models from './plugins/settings/models/main.js';
import * as devices from './plugins/settings/devices/main.js';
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

const shell = [navigation, notifications, floatingPanel];
const preferences = [settings, general, models, devices, help];
const conversation = [flow, sessions, messageRenderer, trajectory, planView, chat];
const workspace = [artifacts, workbench, kkappsPreview];

export const startup = [...shell, ...preferences, ...conversation, ...workspace];

export const pages = [
  {id: 'materials', label: '资料空间', icon: 'folder', order: 10, css: '/plugins/materials/style.css', load: () => import('./plugins/materials/main.js')},
  {id: 'schedules', label: '定时任务', icon: 'clock', order: 20, load: () => import('./plugins/schedules/main.js')},
  {id: 'creation', label: '创作中心', icon: 'edit', order: 20, css: '/plugins/creation/style.css', load: () => import('./plugins/creation/main.js')},
  {id: 'discussion', label: '讨论空间', icon: 'messages-square', order: 40, css: '/discussion.css', load: () => import('./plugins/discussion/main.js')},
  {id: 'kkapps', label: 'kkapps', icon: 'workbench', order: 50, css: '/plugins/kkapps/style.css', load: () => import('./plugins/kkapps/main.js')},
];
