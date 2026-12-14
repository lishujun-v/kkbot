import {element} from '../workbench/dom.js';

export function taskBoardPane() {
  const pane = element('section', 'workbench-pane');
  const frame = element('iframe', 'task-board-frame');
  frame.title = '任务看板';
  const currentTheme = () => document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
  frame.src = '/plugins/task-board/board.html?theme=' + currentTheme();
  const syncTheme = () => frame.contentWindow?.postMessage({type:'kkbot-theme', theme:currentTheme()}, location.origin);
  frame.addEventListener('load', syncTheme);
  const observer = new MutationObserver(syncTheme);
  observer.observe(document.documentElement, {attributes:true, attributeFilter:['data-theme']});
  pane.append(frame);
  return {
    pane,
    context: () => ({board: frame.contentWindow?.boardContext?.()}),
    async beforeClose() {
      const saved = await frame.contentWindow?.flushBoard?.();
      return saved !== false || confirm('看板有未保存的修改，仍要关闭吗？');
    },
    dispose() {
      observer.disconnect();
      frame.removeEventListener('load', syncTheme);
    },
  };
}
