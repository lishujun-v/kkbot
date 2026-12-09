"""Build bounded, UTF-8 unified diffs for the workspace change event."""
from difflib import unified_diff
from itertools import islice

MAX_FILE_BYTES = 64 * 1024
MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024
MAX_FILE_LINES = 1500
MAX_DIFF_BYTES = 24 * 1024
MAX_EVENT_DIFF_BYTES = 192 * 1024
MAX_DIFF_LINES = 300


def read_text(stream):
    data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        return None, 'file_size'
    if b'\0' in data:
        return None, 'format'
    try:
        return data.decode('utf-8'), None
    except UnicodeDecodeError:
        return None, 'format'


def diff_lines(before, after, budget):
    if before == after:
        return {'diff_status': 'unchanged'}, 0
    # Split on LF so CRLF changes remain observable and Unicode separators
    # inside a source line do not change unified diff line numbers.
    def split(text):
        *complete, tail = text.split('\n')
        lines = [line + '\n' for line in complete]
        if tail:
            lines.append(tail)
        return lines

    old = split(before)
    new = split(after)
    if max(len(old), len(new)) > MAX_FILE_LINES:
        return {'diff_status': 'unavailable', 'diff_reason': 'file_lines'}, 0

    lines = []
    size = 0
    truncated = False
    for line in islice(unified_diff(old, new), 2, None):
        rendered = [line.rstrip('\n')]
        if not line.endswith('\n') and line.startswith(('+', '-', ' ')):
            rendered.append(r'\ No newline at end of file')
        cost = sum(len(value.encode('utf-8')) + 1 for value in rendered)
        if size + cost > min(budget, MAX_DIFF_BYTES) or len(lines) + len(rendered) > MAX_DIFF_LINES:
            truncated = True
            break
        size += cost
        lines.extend(rendered)
    return {'diff': lines, 'diff_status': 'truncated' if truncated else 'ready'}, size
