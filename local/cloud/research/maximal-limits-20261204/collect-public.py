"""Read public registry and model pages; no inference, auth, or live config writes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import urllib.request

HERE = Path(__file__).resolve().parent
POLICY = json.loads((HERE.parents[1] / 'catalog.json').read_text())

class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip -= 1
    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())

def get(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=30) as response:
        return response.read()

def collect(model):
    result = {'id': model['id'], 'checkedAt': datetime.now(timezone.utc).isoformat()}
    for key, url in [('registry', model['contextSource']), ('manifest', model['contextManifest']),
                     ('page', 'https://ollama.com/library/' + model['id'].split(':')[0])]:
        try:
            data = get(url)
            entry = {'url': url, 'sha256': sha256(data).hexdigest()}
            if key == 'page':
                parser = Text()
                parser.feed(data.decode())
                text = '\n'.join(parser.parts)
                (HERE / 'public' / (model['id'].replace(':', '_') + '.txt')).write_text(text)
                entry['localText'] = 'public/' + model['id'].replace(':', '_') + '.txt'
            else:
                entry['data'] = json.loads(data)
            result[key] = entry
        except Exception as error:
            result[key] = {'url': url, 'errorType': type(error).__name__}
    return result

def main():
    (HERE / 'public').mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        models = list(pool.map(collect, POLICY['models']))
    tags = json.loads(get(POLICY['source']))
    current = sorted(m['name'] for m in tags['models'] if {'tools', 'completion'} <= set(m.get('capabilities', [])))
    result = {'checkedAt': datetime.now(timezone.utc).isoformat(), 'inferenceRequests': 0,
              'catalogIdsMatchLive': current == sorted(m['id'] for m in POLICY['models']),
              'liveToolCompletionIds': current, 'models': models}
    (HERE / 'public-evidence.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'models': len(models), 'catalogIdsMatchLive': result['catalogIdsMatchLive'],
                      'errors': [(m['id'], k) for m in models for k in ('registry', 'manifest', 'page') if 'errorType' in m[k]]}))

if __name__ == '__main__':
    main()
