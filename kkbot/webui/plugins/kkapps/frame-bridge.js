// Runs inside a KKApps preview iframe with the same opaque origin as the app.
(() => {
  const nonce = new URL(location.href).searchParams.get('kkbot_preview');
  if (window === parent || !/^[a-f0-9]{32}$/.test(nonce || '')) return;
  const host = location.origin;
  const errors = [];
  const record = message => {
    const detail = String(message).slice(0, 600);
    if (errors.length < 16 && !errors.includes(detail)) errors.push(detail);
  };
  window.addEventListener('error', event => {
    if (event.message) record(event.message);
    else if (event.target !== window) {
      const resource = event.target.src || event.target.href;
      if (resource) record('资源加载失败：' + resource);
    }
  }, true);
  window.addEventListener('unhandledrejection', event => record('Promise: ' + event.reason));

  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const text = node => (node.innerText ?? node.textContent ?? '').trim();
  const visible = node => node && node.getClientRects().length > 0 &&
    getComputedStyle(node).visibility === 'visible';

  async function locate(step, signal) {
    const deadline = performance.now() + 3500;
    do {
      if (signal.aborted) throw new Error('测试已取消');
      const matches = document.querySelectorAll(step.selector);
      if (matches.length > 1) throw new Error('选择器匹配到多个元素');
      const target = matches[0];
      const assertion = step.action === 'expect_text' || step.action === 'expect_visible';
      if (visible(target) && (assertion || !target.matches(':disabled, [aria-disabled="true"]'))) {
        if (step.action !== 'expect_text' || text(target).includes(step.value)) return target;
      }
      await sleep(70);
    } while (performance.now() < deadline);
    throw new Error('未找到满足条件的可见元素：' + step.selector);
  }

  async function runStep(step, signal, port) {
    if (step.action === 'inspect') return {text: text(document.body).slice(0, 4000)};
    const target = await locate(step, signal);
    if (step.action === 'click') {
      target.scrollIntoView({block: 'center', inline: 'center'});
      const rect = target.getBoundingClientRect();
      const clientX = Math.min(innerWidth - 1, Math.max(0, rect.x + rect.width / 2));
      const clientY = Math.min(innerHeight - 1, Math.max(0, rect.y + rect.height / 2));
      function hitTarget() {
        const hit = document.elementFromPoint(clientX, clientY);
        if (!target.contains(hit) || target.matches(':disabled, [aria-disabled="true"]')) {
          throw new Error('元素被遮挡或不可点击');
        }
        return hit;
      }
      const reportPointer = phase => port.postMessage({type: 'preview-pointer', phase, x: clientX, y: clientY});
      hitTarget();
      reportPointer('move');
      await sleep(matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 240);
      if (signal.aborted) return {};
      hitTarget();
      reportPointer('press');
      await sleep(80);
      if (signal.aborted) return {};
      const hit = hitTarget();
      const options = {bubbles: true, cancelable: true, composed: true, clientX, clientY, button: 0};
      const pointer = {...options, pointerId: 1, pointerType: 'mouse', isPrimary: true};
      const accepted = hit.dispatchEvent(new PointerEvent('pointerdown', {...pointer, buttons: 1}));
      if (accepted && hit.dispatchEvent(new MouseEvent('mousedown', {...options, buttons: 1}))) {
        target.focus?.({preventScroll: true});
      }
      hit.dispatchEvent(new PointerEvent('pointerup', pointer));
      hit.dispatchEvent(new MouseEvent('mouseup', options));
      hit.dispatchEvent(new PointerEvent('click', {...pointer, detail: 1}));
      reportPointer('click');
      await sleep(180);
    } else if (step.action === 'fill') {
      const prototype = target instanceof HTMLInputElement ? HTMLInputElement.prototype :
        target instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : null;
      if (target.matches('[readonly]')) throw new Error('输入框为只读');
      target.focus({preventScroll: true});
      if (prototype) Object.getOwnPropertyDescriptor(prototype, 'value').set.call(target, step.value);
      else if (target.isContentEditable) target.textContent = step.value;
      else throw new Error('目标不是可编辑输入框');
      target.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
      target.dispatchEvent(new Event('change', {bubbles: true}));
    } else if (step.action === 'select') {
      if (!(target instanceof HTMLSelectElement) ||
          ![...target.options].some(option => option.value === step.value && !option.matches(':disabled'))) {
        throw new Error('下拉框没有对应的可选值');
      }
      target.value = step.value;
      target.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
      target.dispatchEvent(new Event('change', {bubbles: true}));
    } else if (step.action === 'press') {
      target.focus({preventScroll: true});
      const options = {key: step.value, bubbles: true, cancelable: true, composed: true};
      target.dispatchEvent(new KeyboardEvent('keydown', options));
      target.dispatchEvent(new KeyboardEvent('keyup', options));
    }
    return {};
  }

  window.addEventListener('message', function connect(event) {
    if (event.source !== parent || event.origin !== host ||
        event.data?.type !== 'kkapps-preview-connect' || event.data.nonce !== nonce || !event.ports[0]) return;
    event.stopImmediatePropagation();
    window.removeEventListener('message', connect, true);
    const port = event.ports[0];
    const controller = new AbortController();
    port.onmessage = async ({data}) => {
      if (data?.type === 'cancel') { controller.abort(); port.close(); return; }
      if (data?.type !== 'run' || !Array.isArray(data.steps)) return;
      const result = {steps: [], app_errors: errors, width: innerWidth, height: innerHeight};
      for (const [index, step] of data.steps.entries()) {
        const entry = {index: index + 1, action: step.action};
        try {
          if (controller.signal.aborted) return;
          result.steps.push({...entry, ...await runStep(step, controller.signal, port), passed: true});
        } catch (error) {
          result.steps.push({...entry, passed: false, details: String(error.message).slice(0, 1000)});
          result.error = '侧栏验收第 ' + entry.index + ' 步失败';
          break;
        }
      }
      if (!result.error && errors.length) result.error = '侧栏验收发现脚本或资源错误';
      if (!controller.signal.aborted) port.postMessage(result);
      port.close();
    };
  }, true);
  window.addEventListener('load', () => parent.postMessage({type: 'kkapps-preview-ready', nonce}, host), {once: true});
})();
