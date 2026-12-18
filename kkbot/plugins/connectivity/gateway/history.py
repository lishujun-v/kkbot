"""Device-scoped mobile projections. Never accept a desktop run or session ID."""
import json


def step(kind, tool, failed):
    return dict(tool=str(tool or '工具')[:64],
                state='started' if kind == 'tool_start' else 'failed' if failed else 'finished')


async def history(devices, sessions, key, msg):
    listing = msg['type'] == 'threads'
    before = msg.get('before', 2**63 - 1)
    if type(before) is not int or not 0 < before < 2**63:
        raise ValueError
    if listing:
        rows = devices.threads(key, before)
    else:
        anchor = msg['thread']
        record = devices.submission(key, anchor) if isinstance(anchor, str) else None
        if not record:
            raise ValueError
        rows = devices.page(key, record['session'], before)
    limit = 30 if listing else 10
    summaries = await sessions.run_summaries(
        [(row['session'], row['run']) for row in rows[:limit]], details=not listing)
    items, size, cursor = [], 0, None
    for i, row in enumerate(rows):
        if i == limit or size >= 180000:
            cursor = rows[i - 1]['pos']
            break
        run = summaries.get(row['run'])
        if not run:
            continue
        item = dict(message=row['message'], started=run['started'], status=run['status'])
        if listing:
            item['title'] = run['title'][:80]
        else:
            prompt, marker, path = run['prompt'].partition('\n\n附件文件路径：\n- ')
            if marker:
                item['input'] = prompt
                prompt += '\n📎 ' + path.rsplit('/', 1)[-1]
            item.update(prompt=prompt, steps=[])
            for event in run['events']:
                if event['type'] == 'response':
                    text = event['text'] or ''
                    item['text'] = text[:32000] + ('…（长回复请在电脑查看全文）' if len(text) > 32000 else '')
                else:
                    item['steps'].append(step(event['type'], event['tool'], event['failed']))
            item['steps'] = item['steps'][-80:]
            size += len(json.dumps(item, ensure_ascii=False).encode())
        items.append(item)
    return dict(type=msg['type'], items=items, before=cursor)
