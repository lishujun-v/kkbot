"""Create private credentials once on a Linux host, reading the desktop token on stdin."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import secrets
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('domain')
    parser.add_argument('local', type=ipaddress.IPv4Address)
    parser.add_argument('public', type=ipaddress.IPv4Address)
    args = parser.parse_args()
    token = sys.stdin.readline().strip()
    if not re.fullmatch('[0-9a-f]{64}', token) or not re.fullmatch('[a-zA-Z0-9.-]+', args.domain):
        raise ValueError('Invalid token or hostname')
    root = Path('/etc/kkbot-connect')
    os.umask(0o077)
    root.mkdir(exist_ok=True)
    secret = secrets.token_hex(32)
    external = str(args.public) if args.local == args.public else f'{args.public}/{args.local}'
    template = Path(__file__).with_name('turn.conf.in').read_text()
    with (root / 'turn.conf').open('x') as f:
        f.write(template.format(local=args.local, external=external, domain=args.domain, secret=secret))
    with (root / 'signal.env').open('x') as f:
        f.write(f'CONNECT_TOKEN={token}\nTURN_HOST={args.domain}\nTURN_SECRET={secret}\n')


if __name__ == '__main__':
    main()
