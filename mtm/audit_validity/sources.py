"""Download public benchmark artifacts as inert data, checking Git blob IDs before use."""
import hashlib, json, urllib.request, os
from pathlib import Path
ROOT = Path(__file__).resolve().parent
BLOBS = json.loads((ROOT / 'blobs.json').read_text())
FILES = list(BLOBS)


def fetch(path):
    expected = BLOBS[path]
    folder = Path(os.getenv('BCB_CACHE', 'data/audit_validity'))
    folder.mkdir(exist_ok=True, parents=True)
    fp = folder / expected
    if fp.exists():
        data = fp.read_bytes()
    else:
        url = 'https://raw.githubusercontent.com/JoachimSchaeffer/AttackSelection/1a0b4c6bf5a125a55b7512fb5ff910da437ad041/' + path
        with urllib.request.urlopen(url, timeout=90) as res:
            data = res.read(35000000)
    actual = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\x00' + data).hexdigest()
    if actual != expected:
        raise ValueError(f'Blob mismatch for {path}. Expected {expected}, got {actual}. Check upstream revision.')
    if not fp.exists():
        fp.write_bytes(data)
    return json.loads(data, parse_constant=lambda s: None)
