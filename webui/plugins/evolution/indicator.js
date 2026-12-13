import {element} from '../workbench/dom.js';

export const name = 'evolution-indicator';
export const inject = ['navigation.ui'];

export function apply(ctx) {
  const nav = ctx.get('navigation.ui');
  async function updateIndicator() {
    if (document.hidden) return;
    try {
      const result = await fetch('/api/evolution/indicator', {cache: 'no-store'});
      if (!result.ok) return;
      const data = await result.json();
      if (location.hash.split('/')[0] !== '#evolution') nav.badge('evolution', data.attention);
      if (data.preview && !document.querySelector('.evolution-trial-label')) {
        const response = await fetch('/api/evolution-preview');
        if (!response.ok) return;
        const {label} = await response.json();
        document.title = 'KKBot 试用 · ' + label;
        document.querySelector('.rail-footer').prepend(element('span', 'evolution-trial-label', '试用 ' + label.split(' · ')[0]));
      }
    } catch { /* Keep navigation usable while the backend is reconnecting. */ }
  }

  updateIndicator();
  const timer = setInterval(() => {
    if (location.hash.split('/')[0] !== '#evolution') updateIndicator();
  }, 7000);
  ctx.onDispose(() => clearInterval(timer));
}
