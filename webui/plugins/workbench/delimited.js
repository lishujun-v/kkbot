const MAX_ROWS = 201;
const MAX_COLUMNS = 50;

export function parseDelimited(text, delimiter) {
  const input = text.replace(/^\uFEFF/, '');
  const rows = [];
  let row = [], field = '', quoted = false, closed = false, columns = 0, truncated = false;

  function endField() {
    if (row.length < MAX_COLUMNS) row.push(field);
    else truncated = true;
    field = '';
    closed = false;
  }

  function endRow() {
    endField();
    columns = Math.max(columns, row.length);
    rows.push(row);
    row = [];
  }

  for (let i = 0; i < input.length; i++) {
    if (rows.length === MAX_ROWS) {
      truncated = true;
      break;
    }
    const char = input[i];
    if (quoted) {
      if (char !== '"') field += char;
      else if (input[i + 1] === '"') {
        field += '"';
        i++;
      } else {
        quoted = false;
        closed = true;
      }
    } else if (char === delimiter) {
      endField();
    } else if (char === '\n' || char === '\r') {
      endRow();
      if (char === '\r' && input[i + 1] === '\n') i++;
    } else if (closed) {
      return null;
    } else if (char === '"' && !field) {
      quoted = true;
    } else {
      field += char;
    }
  }
  if (quoted) return null;
  if (field || row.length || closed) endRow();
  return {rows, columns, truncated};
}
