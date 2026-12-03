"""Private stdio MCP tool run by GitHub Actions for reviewed source footage."""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CATALOG = Path(__file__).with_name('catalog.json')
TOOLS = [
    {'name': 'search_footage', 'description': 'List reviewed documentary topics and their permitted visual assets',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'download_footage', 'description': 'Download the original file of a reviewed asset by its catalog ID',
     'inputSchema': {'type': 'object', 'properties': {'asset_id': {'type': 'string'}}, 'required': ['asset_id']}},
]


def download(asset, directory):
    import base64
    import hashlib
    import os
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    frozen_hash = asset['sha256']
    destination = directory / (frozen_hash + '.mp4')
    if not destination.exists():
        url = urlsplit(asset['download'])
        if url.scheme != 'https' or url.netloc != 'github.com' or not url.path.startswith(
            '/watcharaponthod-code/velic-studio-actions/releases/download/'
        ):
            raise ValueError('Footage must be an approved Velic release asset')
        with urlopen(Request(url.geturl(), headers={'User-Agent': 'Velic-Studio-Shorts/1.0'}), timeout=45) as response:
            final_url = urlsplit(response.geturl())
            if final_url.scheme != 'https' or final_url.netloc not in {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}:
                raise ValueError('Footage redirect was not a GitHub release host')
            encrypted = response.read(90_000_001)
        if len(encrypted) > 90_000_000 or hashlib.sha256(encrypted).hexdigest() != frozen_hash:
            raise ValueError('Encrypted footage did not match the approved digest')
        key = base64.b64decode(os.environ['VELIC_FOOTAGE_KEY'], validate=True)
        try:
            plain = AESGCM(key).decrypt(encrypted[:12], encrypted[12:], b'velic-gameplay-v1')
        except InvalidTag:
            raise ValueError('Footage authentication failed') from None
        destination.write_bytes(plain)
    return {'path': str(destination), 'credit': asset['credit'], 'source': asset['source'],
            'framing': 'cover', 'illustration': False, 'source_label': 'ROBLOX GAMEPLAY',
            'in_point': asset['in_point'], 'end': asset['end'], 'focus_x': asset.get('focus_x', 0.5)}


def serve(directory):
    topics = json.loads(CATALOG.read_text(encoding='utf-8'))
    assets = {a['id']: a for topic in topics for a in topic['assets']}
    for line in sys.stdin:
        request = json.loads(line)
        if 'id' not in request:
            continue
        message = {'jsonrpc': '2.0', 'id': request['id']}
        try:
            method = request['method']
            if method == 'initialize':
                result = {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}},
                          'serverInfo': {'name': 'velic-gameplay', 'version': '1.0.0'}}
            elif method == 'tools/list':
                result = {'tools': TOOLS}
            elif method == 'tools/call':
                params = request['params']
                if params['name'] == 'search_footage':
                    value = topics
                elif params['name'] == 'download_footage':
                    value = download(assets[params['arguments']['asset_id']], directory)
                else:
                    raise ValueError('Unrecognized footage tool')
                result = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
            else:
                raise ValueError('Unrecognized MCP method')
            message['result'] = result
        except (ValueError, KeyError, OSError) as error:
            message['result'] = {'isError': True, 'content': [{'type': 'text', 'text': str(error)}]}
        print(json.dumps(message), flush=True)


if __name__ == '__main__':
    serve(Path(sys.argv[1]))
