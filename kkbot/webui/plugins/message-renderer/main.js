export const name = 'message-renderer';
export const inject = ['dom'];
export function apply(ctx) {
  const esc = ctx.get('dom').escapeHTML;
  function emphasis(raw) {
    return esc(raw)
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\*([^*]+)\*/g, '<em>$1</em>');
  }
  function inline(raw, resolveFile) {
    const tokens = [];
    let template = '';
    let end = 0;
    for (const match of raw.matchAll(/`([^`]+)`|\[([^\]]+)\]\((?:<([^<>]+)>|([^)]*))\)/g)) {
      const [token, code, label, enclosed, bare] = match;
      const target = (enclosed ?? bare)?.trim();
      const external = /^https?:\/\/[^\s]+$/i.test(target ?? '');
      const file = external ? null : resolveFile?.(code ?? target, code === undefined);
      template += raw.slice(end, match.index).replaceAll('\u0000', '�') + '\u0000'+tokens.length+'\u0000';
      if (file) {
        tokens.push('<a class="artifact-link" href="'+esc(file.href)+'" data-artifact-path="'+esc(file.path)+'">'+esc(file.path.split('/').at(-1))+'</a>');
      } else if (external) {
        tokens.push('<a href="'+esc(target)+'" target="_blank" rel="noopener noreferrer">'+esc(label)+'</a>');
      } else {
        tokens.push(code === undefined ? esc(token) : '<code>'+esc(code)+'</code>');
      }
      end = match.index + token.length;
    }
    template += raw.slice(end).replaceAll('\u0000', '�');
    // Preserve emphasis across inline code and links without reinterpreting their markup.
    return emphasis(template).replace(/\u0000(\d+)\u0000/g, (_, index) => tokens[index]);
  }
  function render(text, resolveFile) {
    const renderInline = value => inline(value, resolveFile);
    const lines = String(text || '').replace(/\r\n/g, '\n').split('\n'), out = [];
    for (let i = 0; i < lines.length;) {
      let line = lines[i];
      if (/^```/.test(line)) {
        const lang = line.slice(3).trim(); const code = []; i++;
        while (i < lines.length && !/^```/.test(lines[i])) code.push(lines[i++]);
        if (i < lines.length) i++;
        out.push('<div class="code"><div class="code-head">' + esc(lang || '代码') + '<button type="button" class="copy">复制</button></div><pre><code>' + esc(code.join('\n')) + '</code></pre></div>'); continue;
      }
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading) { const n=heading[1].length; out.push(`<h${n}>${renderInline(heading[2])}</h${n}>`); i++; continue; }
      if (i+1 < lines.length && line.includes('|') && /^\s*\|?\s*:?-{3,}/.test(lines[i+1])) {
        const cells = s => s.replace(/^\s*\||\|\s*$/g,'').split('|').map(c=>c.trim());
        const head=cells(line); i+=2; const rows=[];
        while(i<lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]));
        out.push('<div class="table-wrap"><table><thead><tr>'+head.map(c=>'<th>'+renderInline(c)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+head.map((_,j)=>'<td>'+renderInline(row[j]||'')+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'); continue;
      }
      if (/^\s*[-*] /.test(line) || /^\s*\d+\. /.test(line)) {
        const ordered = /^\s*\d+\. /.test(line), re = ordered ? /^\s*\d+\. (.*)/ : /^\s*[-*] (.*)/, items=[];
        while(i<lines.length && re.test(lines[i])) items.push('<li>'+renderInline(lines[i++].match(re)[1])+'</li>');
        out.push((ordered?'<ol>':'<ul>')+items.join('')+(ordered?'</ol>':'</ul>')); continue;
      }
      if (!line.trim()) { i++; continue; }
      const paragraph=[line]; i++;
      while(i<lines.length && lines[i].trim() && !/^(#{1,6}\s|```|\s*[-*] |\s*\d+\. )/.test(lines[i])) paragraph.push(lines[i++]);
      out.push('<p>'+paragraph.map(renderInline).join('<br>')+'</p>');
    }
    return out.join('');
  }
  ctx.provide('message.renderer', {render});
}
