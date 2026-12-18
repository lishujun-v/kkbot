import {PluginRuntime} from './core/runtime.js';
import {pages, startup} from './composition.js';

const dom = {
  byId: id => document.getElementById(id),
  escapeHTML: value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
};
// The manifest is explicit: only trusted, shipped browser code is executed.
const runtime = new PluginRuntime({dom});
runtime.start(startup).then(() => {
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
}).catch(error => {
  console.error('WebUI plugin startup failed', error);
  document.getElementById('conversation').textContent = '界面加载失败，请刷新页面或查看浏览器控制台。';
});
