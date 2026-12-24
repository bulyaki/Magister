"""Explicit provisioning only. An inspector process never downloads models."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from urllib.request import urlopen

root = Path(os.environ.get('MAGISTER_MODELS', 'models'))
root.mkdir(parents=True, exist_ok=True)
artifacts = [
    ('eng.traineddata', '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2',
     'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/eng.traineddata'),
    ('nano.onnx', '572a31466a8cb8ea4199c6bebc9a03c2b1af6939af9621a60be4ff71ccfb264e',
     'https://huggingface.co/minpeter/aether/resolve/6d785bd75c00d24bce3f78d5762a50cfc4402b57/aether-v6-nano.onnx')]
for name, digest, url in artifacts:
    if '--ocr-only' in sys.argv and name.endswith('onnx'):
        continue
    dest = root/name
    if dest.exists():
        data = dest.read_bytes()
    else:
        with urlopen(url, timeout=60) as reply:
            data = reply.read(16000000)
    if hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit('Digest mismatch for '+name)
    if not dest.exists():
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            tmp.write(data)
        Path(tmp.name).replace(dest)
    print(digest, dest)
