"""Opt-in external network check for a configured personal deployment."""
import asyncio
import json
from pathlib import Path
import secrets
import sys
from urllib.parse import urlsplit

import aiohttp
from aioice.turn import create_turn_endpoint


async def allocation(server):
    uri = urlsplit(server['urls'].replace('turn:', 'turn://', 1))
    protocol = 'tcp' if uri.query == 'transport=tcp' else 'udp'
    try:
        transport, _ = await asyncio.wait_for(create_turn_endpoint(
            asyncio.DatagramProtocol, (uri.hostname, uri.port or 3478),
            server['username'], server['credential'], transport=protocol), 10)
        try:
            print(f'TURN {protocol}: allocation OK', flush=True)
            return True
        finally:
            transport.close()
    except Exception as exc:
        print(f'TURN {protocol}: {type(exc).__name__}', flush=True)
        return False


async def main():
    config = json.loads((Path.home()/'.kkbot/data/connectivity/remote.json').read_text())
    url = config['url']
    if urlsplit(url).scheme != 'wss':
        raise ValueError('A WSS URL is required')
    room = secrets.token_hex(32)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as client:
        async with client.ws_connect(url) as desktop:
            if str(desktop._response.url) != url:
                raise ValueError('Unexpected redirect')
            await desktop.send_json(dict(role='desktop', room=room, token=config['token']))
            await desktop.receive_json(timeout=6)
            async with client.ws_connect(url) as phone:
                await phone.send_json(dict(role='phone', room=room))
                ice = (await phone.receive_json(timeout=6))['ice']
                await phone.send_str('a'*44)
                if (await desktop.receive_json(timeout=6))['offer'] != 'a'*44:
                    raise ValueError('Offer forwarding failed')
                await desktop.send_str('b'*44)
                if await phone.receive_str(timeout=6) != 'b'*44:
                    raise ValueError('Answer forwarding failed')
                print('WSS OK', flush=True)
    results = await asyncio.gather(*(allocation(s) for s in ice if s['urls'].startswith('turn:')))
    await asyncio.sleep(.5)
    return 0 if results and all(results) else 1


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
