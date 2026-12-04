"""Read shipped T3 code from ASAR; retain only bounded relevant source excerpts."""
import json
from hashlib import sha256
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
ASAR = Path('/Applications/T3 Code (Beta).app/Contents/Resources/app.asar')
with ASAR.open('rb') as stream:
    header = stream.read(16)
    size = struct.unpack('<I', header[12:16])[0]
    index = json.loads(stream.read(size))
    base = 8 + struct.unpack('<I', header[4:8])[0]
    def walk(files, prefix=''):
        for name, item in files.items():
            path = prefix + name
            if 'files' in item:
                yield from walk(item['files'], path + '/')
            else:
                yield path, item
    entries = list(walk(index['files']))
    if len(sys.argv) == 1:
        print('\n'.join(path for path, _ in entries if re.search(r'(pi|provider|server|package.json)', path, re.I) and not path.startswith('node_modules/')))
    else:
        path = sys.argv[1]
        if path == '*':
            for name, metadata in entries:
                if not name.startswith('apps/server/dist/') or '/client/' in name or not name.endswith('.mjs'):
                    continue
                stream.seek(base + int(metadata['offset']))
                source = stream.read(metadata['size']).decode()
                for match in re.finditer(sys.argv[2], source):
                    print(name, match.start(), source[max(0, match.start()-80):match.end()+200])
            sys.exit(0)
        item = dict(entries)[path]
        stream.seek(base + int(item['offset']))
        text = stream.read(item['size']).decode()
        if len(sys.argv) == 2:
            print(text[:20000])
        else:
            pattern = re.compile(sys.argv[2])
            matches = list(pattern.finditer(text))
            excerpts = [{'offset': m.start(), 'excerpt': text[max(0,m.start()-350):m.end()+650]} for m in matches]
            if len(sys.argv) > 4:
                start, end = map(int, sys.argv[3:5])
                excerpts = [{'offset': start, 'excerpt': text[start:end]}]
            output = {'asar': str(ASAR), 'path': path, 'matches': excerpts}
            suffix = sha256(' '.join(sys.argv[1:]).encode()).hexdigest()[:10]
            (HERE / ('t3-source-' + suffix + '.json')).write_text(json.dumps(output, indent=2)+'\n')
            print(json.dumps(output, indent=2)[:25000])
