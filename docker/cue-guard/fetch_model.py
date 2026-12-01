"""Download pinned encoder assets at image build time and verify the bytes."""

from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen


base = ('https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/'
        'resolve/e8f8c211226b894fcb81acc59f3b34ba3efd5f42/')
files = {
    'model.onnx': ('onnx/model_quint8_avx2.onnx',
                   '98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f'),
    'tokenizer.json': ('tokenizer.json',
                       '2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8'),
}
directory = Path('/model')
directory.mkdir(exist_ok=True)
for name, (remote, expected) in files.items():
    destination = directory / name
    with urlopen(base + remote, timeout=60) as response, destination.open('wb') as target:
        copyfileobj(response, target)
    with destination.open('rb') as target:
        if file_digest(target, 'sha256').hexdigest() != expected:
            raise ValueError(f'Cue Guard model checksum mismatch: {name}')
