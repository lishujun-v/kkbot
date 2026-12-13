import {PluginRuntime} from './core/runtime.js';
import * as navigation from './plugins/navigation/main.js';
import * as materials from './plugins/materials/main.js';
import * as schedules from './plugins/schedules/main.js';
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
import * as discussions from './plugins/discussion/main.js';
import * as planView from './plugins/plan-view/main.js';
import * as creation from './plugins/creation/main.js';
import * as kkapps from './plugins/kkapps/main.js';
import * as kkappsPreview from './plugins/kkapps/preview.js';
import * as evolution from './plugins/evolution/main.js';

const dom = {
  byId: id => document.getElementById(id),
  escapeHTML: value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
};
// The manifest is explicit: only trusted, shipped browser code is executed.
const runtime = new PluginRuntime({dom});
runtime.start([navigation, flow, settings, general, models, inspection, pluginSettings, help, sessions, messageRenderer, trajectory, artifacts, workbench, floatingPanel, planView, chat, materials, schedules, discussions, creation, kkapps, kkappsPreview, evolution]).catch(error => {
  console.error('WebUI plugin startup failed', error);
  document.getElementById('conversation').textContent = '界面加载失败，请刷新页面或查看浏览器控制台。';
});
