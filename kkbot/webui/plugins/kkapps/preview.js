import {sendAppPreviewResult} from '../../transport.js';
import {appFrame} from './frame.js';

export const name = 'kkapps-preview';
export const inject = [];

function attachPointer(stage, frame) {
  let pointer = stage.querySelector('.kkapps-preview-pointer');
  if (!pointer) {
    pointer = document.createElement('span');
    pointer.className = 'kkapps-preview-pointer';
    pointer.setAttribute('aria-hidden', 'true');
    pointer.hidden = true;
    pointer.innerHTML = '<svg viewBox="0 0 22 26"><path d="M2 2v18l5-4 4 8 4-2-4-8 7-1Z"/></svg>';
    stage.append(pointer);
  }

  return ({phase, x, y}) => {
    if (!['move', 'press', 'click'].includes(phase) || !Number.isFinite(x) || !Number.isFinite(y)) return;
    if (pointer.hidden) {
      pointer.style.transform = `translate(${frame.clientWidth / 2}px, ${frame.clientHeight / 2}px)`;
      pointer.hidden = false;
      // Resolve the starting transform before applying the first destination.
      pointer.getBoundingClientRect();
    }
    pointer.style.transform = `translate(clamp(0px, ${x}px, calc(100cqw - 1px)), clamp(0px, ${y}px, calc(100cqh - 1px)))`;
    pointer.dataset.phase = phase;
  };
}

function runScenario(preview, event, available, signal) {
  const {body, panel} = preview;
  const {app, request_id: id, steps, viewport} = event;
  return new Promise(resolve => {
    const listeners = new AbortController();
    const frame = appFrame(app, id);
    if (viewport === 'mobile') frame.classList.add('kkapps-frame-mobile');
    const stage = body.querySelector('.kkapps-preview-stage') ?? document.createElement('div');
    stage.className = 'kkapps-preview-stage';
    const updatePointer = attachPointer(stage, frame);
    let port;
    const expected = new URL(app.entry_url, location.origin);
    const visible = () => available() && !panel.hidden && !body.hidden && !preview.signal.aborted;
    const observer = new MutationObserver(() => {
      if (!visible()) finish({error: 'App 标签页已关闭或切换，请重新发起验收'});
    });
    const timeout = setTimeout(() => finish({error: '应用侧栏未响应或验收超时'}), 55000);

    function finish(result) {
      clearTimeout(timeout);
      listeners.abort();
      observer.disconnect();
      stage.querySelector('.kkapps-preview-pointer')?.removeAttribute('data-phase');
      if (port) {
        port.postMessage({type: 'cancel'});
        port.close();
      }
      resolve(result);
    }

    const stop = () => finish({error: 'App 侧栏验收已取消'});
    signal.addEventListener('abort', stop, {signal: listeners.signal, once: true});
    preview.signal.addEventListener('abort', stop, {signal: listeners.signal, once: true});
    observer.observe(panel, {attributes: true, attributeFilter: ['hidden']});
    observer.observe(body, {attributes: true, attributeFilter: ['hidden']});
    observer.observe(panel.parentElement, {attributes: true, attributeFilter: ['class']});

    window.addEventListener('message', message => {
      if (port || !visible() || message.source !== frame.contentWindow || message.origin !== 'null' ||
          message.data?.type !== 'kkapps-preview-ready' || message.data.nonce !== id) return;
      const channel = new MessageChannel();
      port = channel.port1;
      port.onmessage = ({data}) => {
        if (data?.type === 'preview-pointer') {
          if (visible()) updatePointer(data);
          return;
        }
        finish({...data, viewport, url: '#kkapps/' + app.id});
      };
      // Opaque sandboxed documents require a wildcard target. The channel is scoped to this frame.
      frame.contentWindow.postMessage({type: 'kkapps-preview-connect', nonce: id}, '*', [channel.port2]);
      port.postMessage({type: 'run', steps});
    }, {signal: listeners.signal});
    if (expected.origin !== location.origin || !expected.pathname.startsWith('/kkapps-content/' + app.id + '/web/')) {
      finish({error: 'App 入口无效'});
      return;
    }
    stage.querySelector('iframe')?.remove();
    stage.prepend(frame);
    if (stage.parentElement !== body) body.replaceChildren(stage);
  });
}

export function apply(ctx) {
  ctx.provide('kkapps.preview', {attach(artifacts) {
    const pending = new Map();
    let queue = Promise.resolve();

    function cancel(id) {
      pending.get(id)?.controller.abort();
      pending.delete(id);
    }

    return {
      run(event, available) {
        const {request_id: id, run_id: runId} = event;
        if (pending.has(id)) return;
        const controller = new AbortController();
        pending.set(id, {controller, runId});
        queue = queue.then(async () => {
          if (controller.signal.aborted) return;
          let result;
          try {
            if (!available()) result = {error: '请回到发起验收的对话，再调用浏览器工具'};
            else result = await runScenario(artifacts.openApp(event.app.id, event.app.name), event, available, controller.signal);
          } catch (error) {
            result = {error: '无法打开 App 侧栏：' + error.message};
          } finally {
            pending.delete(id);
          }
          if (!controller.signal.aborted) sendAppPreviewResult(runId, id, result);
        });
      },
      cancel,
      cancelRun(runId) {
        for (const [id, entry] of pending) if (entry.runId === runId) cancel(id);
      },
      dispose() {
        for (const id of pending.keys()) cancel(id);
      },
    };
  }});
}
