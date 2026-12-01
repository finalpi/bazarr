"""Private offline verifier for translated subtitles assigned to adjacent cues."""

import json
import os
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np


def displaced_cues(source_ids, target_ids, scores):
    """Use local comparisons as retry evidence, never as replacement text."""
    positions = {cue: index for index, cue in enumerate(source_ids)}
    strong, hints = set(), {}
    for row, cue in enumerate(target_ids):
        own = float(scores[row, positions[cue]])
        nearby = [other for other in source_ids if 0 < abs(other - cue) <= 4]
        if not nearby:
            continue
        other = max(nearby, key=lambda index: scores[row, positions[index]])
        neighbor = float(scores[row, positions[other]])
        if neighbor >= .64 and own <= .40 and neighbor - own >= .30:
            strong.add(cue)
        if neighbor >= .53 and own <= .58 and neighbor - own >= .18:
            hints[cue] = other - cue
    # A consistent displacement across adjacent cues adds evidence, especially
    # where a short fragment cannot be diagnosed by its score alone.
    return sorted(strong | {cue for cue, offset in hints.items()
                            if any(hints.get(cue + delta) == offset for delta in (-2, -1, 1, 2))})


class CueGuard:
    def __init__(self, directory):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.tokenizer = Tokenizer.from_file(os.path.join(directory, 'tokenizer.json'))
        self.tokenizer.enable_padding(pad_id=1, pad_token='<pad>')
        self.tokenizer.enable_truncation(100)
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(os.path.join(directory, 'model.onnx'), options,
                                            providers=['CPUExecutionProvider'])
        self.input_names = {item.name for item in self.session.get_inputs()}
        self.cache = OrderedDict()

    def encode(self, texts):
        # Keep references for this call separate from the bounded cross-call cache.
        values = {}
        pending = []
        for text in dict.fromkeys(texts):
            if text in self.cache:
                self.cache.move_to_end(text)
                values[text] = self.cache[text]
            else:
                pending.append(text)
        for start in range(0, len(pending), 64):
            batch = pending[start:start + 64]
            encoded = self.tokenizer.encode_batch(batch)
            mask = np.asarray([entry.attention_mask for entry in encoded], dtype=np.int64)
            inputs = {'input_ids': np.asarray([entry.ids for entry in encoded], dtype=np.int64),
                      'attention_mask': mask,
                      'token_type_ids': np.asarray([entry.type_ids for entry in encoded], dtype=np.int64)}
            hidden = self.session.run(None, {key: inputs[key] for key in self.input_names})[0]
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            pooled /= np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)
            for text, embedding in zip(batch, pooled.astype(np.float32)):
                values[text] = self.cache[text] = embedding
                if len(self.cache) > 4096:
                    self.cache.popitem(last=False)
        return np.asarray([values[text] for text in texts])

    def check(self, sources, translations):
        original = self.encode(list(sources.values()))
        translated = self.encode(list(translations.values()))
        return displaced_cues(list(sources), list(translations), translated @ original.T)


def parse_cues(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
        raise ValueError('Invalid number of cues')
    result = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError('Invalid cue')
        cue, text = row
        if type(cue) is not int or not 0 <= cue < 1000000 or cue in result:
            raise ValueError('Invalid cue ID')
        if not isinstance(text, str) or not 0 < len(text.strip()) <= 800:
            raise ValueError('Invalid cue text')
        result[cue] = text.strip()
    return result


def serve():
    guard = CueGuard(os.environ.get('CUE_GUARD_MODEL_DIR', '/model'))

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *_args):
            # Subtitle text and caller details are not logged.
            pass

        def reply(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply(200, {'ready': True}) if self.path == '/health' else self.reply(404, {})

        def do_POST(self):
            if self.path != '/check':
                self.reply(404, {})
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1_048_576:
                    raise ValueError('Invalid request size')
                body = json.loads(self.rfile.read(size))
                sources = parse_cues(body['sources'])
                translations = parse_cues(body['translations'])
                if translations.keys() - sources.keys():
                    raise ValueError('Missing source cue')
            except (ValueError, TypeError, KeyError, UnicodeError):
                self.reply(400, {'error': 'invalid cue batch'})
                return
            try:
                invalid = guard.check(sources, translations)
            except RuntimeError:
                self.reply(503, {'error': 'model unavailable'})
                return
            self.reply(200, {'suspects': invalid})

    # One inference at a time limits CPU and peak memory on the media host.
    HTTPServer(('0.0.0.0', 8088), Handler).serve_forever()


if __name__ == '__main__':
    serve()
