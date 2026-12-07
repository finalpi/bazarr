import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[2]


def load(relative, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


model = load('docker/cue-guard/service.py', 'offline_cue_guard')
client = load('bazarr/subtitles/tools/translate/cue_guard.py', 'cue_guard_client')


def test_only_displaced_subtitles_are_flagged_from_local_scores():
    # Scores approximate a drift from merging one split sentence. Two moderate
    # matches to the preceding source cue corroborate the same one-cue shift.
    sources = [139, 140, 141, 142, 143, 144]
    targets = [140, 141, 142, 144]
    scores = np.array([[.10, .80, .18, .18, .21, .12],
                       [.10, .61, .39, .12, .23, .13],
                       [.20, .21, .57, .35, .24, .21],
                       [.12, .14, .10, .14, .54, .64]])
    assert model.displaced_cues(sources, targets, scores) == [141, 142]


def test_isolated_ambiguous_or_repeated_lines_do_not_trigger_retranslation():
    sources = [8, 9, 10, 11]
    scores = np.array([[.21, .40, .60, .30], [.15, .18, .72, .73]])
    assert model.displaced_cues(sources, [9, 10], scores) == []


def test_sidecar_rejects_duplicate_ids_before_inference():
    with pytest.raises(ValueError, match='Invalid cue ID'):
        model.parse_cues([[1, 'one'], [1, 'another']])


@pytest.mark.parametrize('reply,expected', [({'suspects': [10]}, {10}), ({'suspects': [9]}, set())])
def test_client_sends_only_neighboring_sources_and_checks_returned_ids(monkeypatch, reply, expected):
    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, url, *, json, timeout, allow_redirects):
            assert not allow_redirects and not self.trust_env
            assert url == 'http://cue-guard:8088/check'
            assert dict(json['translations']) == {10: '译文'}
            assert dict(json['sources']) == {9: 'Nearby source', 10: 'Translate this', 11: 'Sound only'}
            return SimpleNamespace(status_code=200, json=lambda: reply)

    monkeypatch.setattr(client.requests, 'Session', Session)
    sources = [{'index': i, 'content': line} for i, line in [(9, 'Nearby source'), (10, 'Translate this'),
               (11, 'Sound only'), (25, 'Do not send unrelated context')]]
    sources[0]['content'] = 'Nearby<br/>source'
    sources[1]['content'] = r'{\i1}Translate{\i0}\Nthis'
    assert client.find_displaced_cues('http://cue-guard:8088', sources, sources,
                                      {10: '<i>译文</i>', 11: '__OMIT_HI_CUE__'}) == expected
    assert sources[1]['content'] == r'{\i1}Translate{\i0}\Nthis'


def test_braveheart_latin_phrase_compared_as_spoken():
    assert client._dialogue(r'Grant them {\i1}prima nocte.{\i0}') == 'Grant them prima nocte.'
    assert client._dialogue(r'{\an8\i1}{\i0}') == ''
    assert client._dialogue('A &amp; B {literal}') == 'A & B {literal}'
