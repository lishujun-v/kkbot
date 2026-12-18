export function appFrame(app, previewId) {
  const frame = document.createElement('iframe');
  frame.className = 'kkapps-frame';
  frame.title = app.name;
  frame.setAttribute('sandbox', 'allow-scripts');
  frame.referrerPolicy = 'no-referrer';
  const url = new URL(app.entry_url, location.origin);
  if (previewId) url.searchParams.set('kkbot_preview', previewId);
  frame.src = url.href;
  return frame;
}
