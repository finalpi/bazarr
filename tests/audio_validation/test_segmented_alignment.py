import importlib
from pathlib import Path
import random
import sys
from types import ModuleType

import pysubs2
import pytest

ROOT = Path(__file__).resolve().parents[2]
package = ModuleType('segmented_test')
package.__path__ = [str(ROOT / 'bazarr/subtitles')]
sys.modules[package.__name__] = package
alignment = importlib.import_module('segmented_test.segmented_alignment')


def fixture(offset=lambda t: 0, missing=(), cut_gap=False):
    rng = random.Random(51)
    words = 'garden station harbor railway telescope violin evening kitchen river captain lantern window'.split()
    s = pysubs2.SSAFile()
    refs = []
    for i, t in enumerate(range(12, 1188, 6)):
        if cut_gap and 588 <= t < 600:
            continue
        text = ' '.join(rng.sample(words, 9))
        s.append(pysubs2.SSAEvent(start=t*1000, end=(t+2)*1000, text=text + r'\N中文对白'))
        if int(t//120) not in missing:
            refs.append(dict(start=t+offset(t), end=t+2+offset(t), text=text, window=int(t//120)))
    return s.to_string('srt'), refs


def test_aligned_dialogue_is_unchanged():
    text, refs = fixture()
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert result['accepted'] and out == text
    assert not result['correction_required']


def test_constant_shift_has_independent_local_holdout_validation():
    text, refs = fixture(lambda t: 7)
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert result['accepted'] and result['correction_required']
    assert result['segments'][0]['heldout_count'] > 20
    assert pysubs2.SSAFile.from_string(out)[0].start == 19000


def test_piecewise_shift_requires_a_locatable_edit_gap():
    text, refs = fixture(lambda t: 7 if t < 600 else 11, cut_gap=True)
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert result['accepted'], result
    assert len(result['segments']) == 2
    original, corrected = pysubs2.SSAFile.from_string(text), pysubs2.SSAFile.from_string(out)
    assert [e.text for e in original] == [e.text for e in corrected]
    for old, new in zip(original, corrected):
        assert new.start-old.start == (7000 if old.start < 600000 else 11000)


def test_uncertain_edit_does_not_smear_shift_across_dialogue():
    text, refs = fixture(lambda t: 7 if t < 600 else 11)
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert out is None and not result['accepted']


@pytest.mark.parametrize('missing', [(0,), (5,), (9,)])
def test_unobserved_opening_middle_or_ending_cannot_pass(missing):
    text, refs = fixture(missing=missing)
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert out is None and result['detail'] == 'insufficient_dialogue_coverage'


def test_other_episode_cannot_pass_by_timestamps():
    text, refs = fixture()
    for ref in refs:
        ref['text'] = 'Unrelated dialogue about completely different people and events.'
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert out is None and not result['accepted']


def test_bad_heldout_dialogue_is_not_used_to_fit_its_own_correction():
    text, refs = fixture(lambda t: 7)
    for i in range(75, 95, 2):
        refs[i]['start'] += 3
        refs[i]['end'] += 3
    out, result = alignment.align_full_dialogue(text, refs, 1200)
    assert out is None and not result['accepted']
