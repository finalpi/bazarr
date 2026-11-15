"""Conservative full-dialogue alignment with held-out, local timing checks."""

from statistics import median
import math
import pysubs2

from .reference_alignment import _english, _units, _matches, _percentile


def _entries(cues, reference=False):
    entries = []
    for index, cue in enumerate(cues):
        start, end, text = (cue['start'], cue['end'], cue['text']) if reference else (
            cue.start / 1000, cue.end / 1000, cue.plaintext)
        normalized, words = _english(text)
        if normalized and math.isfinite(start) and math.isfinite(end) and 0 < end - start <= 20:
            entries.append(dict(start=start, end=end, normalized=normalized, words=words,
                                ids=(index,), window=int(start // 120)))
    return entries


def _model(anchors):
    # Robust slope from well-separated pairs, keeping subtitle reading-duration
    # differences out of the fitted start-time transform.
    slopes = []
    stride = max(1, len(anchors) // 24)
    sampled = anchors[::stride]
    for i, left in enumerate(sampled):
        for right in sampled[i + 1:]:
            span = right['candidate_start'] - left['candidate_start']
            if span >= 30:
                slopes.append((right['reference_start'] - left['reference_start']) / span)
    rate = median(slopes) if slopes else 1.0
    offset = median(a['reference_start'] - rate * a['candidate_start'] for a in anchors)
    return rate, offset


def align_full_dialogue(text, references, duration):
    """Return (serialized subtitle or None, numeric evidence); no network or writes.

    Segments may change offset only across a known subtitle-free gap. Sparse
    evidence, uncertain edit boundaries and unsupported languages remain unverified.
    """
    evidence = dict(accepted=False, reason='reference_inconclusive', reference_present=True,
                    correction_required=False, segments=[], detail='insufficient_dialogue_coverage')
    subtitles = pysubs2.SSAFile.from_string(text)
    candidate_entries = _entries(subtitles)
    reference_entries = _entries(references, True)
    candidates, _ = _units(candidate_entries)
    refs, _ = _units(reference_entries)
    anchors, _ = _matches(candidates, refs)
    anchors.sort(key=lambda a: a['candidate_start'])
    # A few ambiguous repeated lines can cross otherwise monotonic matches.
    # Drop both sides of a crossing, never use them to infer an edit or reorder
    # dialogue. A substantial reorder remains unverified.
    crossed = set()
    for i, (a, b) in enumerate(zip(anchors, anchors[1:])):
        if b['reference_start'] <= a['reference_start']:
            crossed.update((i, i + 1))
    if crossed:
        if len(crossed) > max(2, len(anchors) * .02):
            return None, dict(evidence, detail='non_monotonic_dialogue')
        anchors = [a for i, a in enumerate(anchors) if i not in crossed]
        evidence['ambiguous_crossing_anchors'] = len(crossed)
    evidence['anchor_count'] = len(anchors)
    if len(anchors) < 24 or not candidate_entries or not reference_entries:
        return None, evidence
    # Every dialogue-bearing two-minute region needs independent matches.
    bins = {int(e['start'] // 120) for e in candidate_entries if e['words'] >= 4}
    matched_bins = {int(a['candidate_start'] // 120) for a in anchors}
    matched_cues = {i for a in anchors for i in a['_candidate_ids']}
    usable = {i for e in candidate_entries if e['words'] >= 4 for i in e['ids']}
    reference_ids = {i for a in anchors for i in a['_reference_ids']}
    usable_ref = {i for e in reference_entries if e['words'] >= 4 for i in e['ids']}
    evidence['candidate_coverage'] = len(matched_cues & usable) / max(1, len(usable))
    evidence['reference_coverage'] = len(reference_ids & usable_ref) / max(1, len(usable_ref))
    if (bins - matched_bins or evidence['candidate_coverage'] < .65 or
            evidence['reference_coverage'] < .65 or
            anchors[0]['candidate_start'] - min(e['start'] for e in candidate_entries) > 45 or
            max(e['end'] for e in candidate_entries) - anchors[-1]['candidate_end'] > 45):
        return None, evidence
    if any(b['reference_start'] <= a['reference_start'] for a, b in zip(anchors, anchors[1:])):
        return None, dict(evidence, detail='non_monotonic_dialogue')
    # Already aligned subtitles are returned byte-for-byte. A bad local region
    # cannot hide behind a favorable whole-episode average.
    def residual(a, rate, offset):
        return abs(a['reference_start'] - (a['candidate_start'] * rate + offset))
    def local_ok(rows, rate, offset):
        for region in {int(a['candidate_start'] // 120) for a in rows}:
            chunk = [a for a in rows if int(a['candidate_start'] // 120) == region]
            errors = [residual(a, rate, offset) for a in chunk]
            end_errors = [abs(a['reference_end'] - (a['candidate_end'] * rate + offset)) for a in chunk]
            if (len(chunk) < 2 or _percentile(errors, .9) > .8 or max(errors) > 2 or
                    _percentile(end_errors, .9) > 2.5):
                return False
        return True
    if local_ok(anchors, 1, 0):
        return text, dict(evidence, accepted=True, reason='reference_match', detail='all_regions_verified')
    training, heldout = anchors[::2], anchors[1::2]
    rate, offset = _model(training)
    groups = [training]
    if not (.94 <= rate <= 1.06 and local_ok(heldout, rate, offset)):
        # Detect stable offset jumps from training anchors only. Holdout cues do
        # not select the cut or fit its transform.
        groups = [[]]
        for i, a in enumerate(training):
            if i >= 3 and i + 2 < len(training):
                before = median(x['reference_start'] - x['candidate_start'] for x in training[i-3:i])
                after = median(x['reference_start'] - x['candidate_start'] for x in training[i:i+3])
                adjacent = ((a['reference_start'] - a['candidate_start']) -
                            (training[i-1]['reference_start'] - training[i-1]['candidate_start']))
                if abs(after - before) > 1.5 and abs(adjacent) > 1.5 and len(groups[-1]) >= 6:
                    groups.append([])
            groups[-1].append(a)
    cuts = []
    for left, right in zip(groups, groups[1:]):
        gap_start, gap_end = left[-1]['candidate_end'], right[0]['candidate_start']
        # Do not smear a jump over dialogue or infer a cut across an unobserved scene.
        if not 0 <= gap_end - gap_start <= 30:
            return None, dict(evidence, detail='uncertain_edit_boundary')
        cursor, gaps = gap_start, []
        for e in sorted(candidate_entries, key=lambda e: e['start']):
            if e['end'] <= gap_start or e['start'] >= gap_end:
                continue
            if e['start'] > cursor:
                gaps.append((cursor, e['start']))
            cursor = max(cursor, e['end'])
        if cursor < gap_end:
            gaps.append((cursor, gap_end))
        gaps.sort(key=lambda g: g[1] - g[0], reverse=True)
        if not gaps or gaps[0][1] - gaps[0][0] < 2 or (
                len(gaps) > 1 and gaps[0][1] - gaps[0][0] < gaps[1][1] - gaps[1][0] + 1):
            return None, dict(evidence, detail='uncertain_edit_boundary')
        cuts.append(sum(gaps[0]) / 2)
    models = []
    for i, group in enumerate(groups):
        left = cuts[i-1] if i else 0
        right = cuts[i] if i < len(cuts) else duration + 30
        check = [a for a in heldout if left <= a['candidate_start'] < right]
        if len(group) < 6 or len(check) < 4:
            return None, dict(evidence, detail='insufficient_segment_evidence')
        rate, offset = _model(group)
        if not .94 <= rate <= 1.06 or abs(offset) > 300 or not local_ok(check, rate, offset):
            return None, dict(evidence, detail='heldout_segment_failed')
        models.append(dict(start=left, end=right, rate=rate, offset_seconds=offset,
                           heldout_count=len(check), heldout_p90=_percentile(
                               [residual(a, rate, offset) for a in check], .9)))
    output = pysubs2.SSAFile.from_string(text)
    for cue in output:
        model = next((m for m in models if m['start'] <= cue.start / 1000 < m['end']), None)
        if model is None or cue.end / 1000 > model['end']:
            return None, dict(evidence, detail='cue_crosses_unverified_boundary')
        cue.start = round(cue.start * model['rate'] + 1000 * model['offset_seconds'])
        cue.end = round(cue.end * model['rate'] + 1000 * model['offset_seconds'])
        if cue.start < 0 or cue.end <= cue.start or cue.end / 1000 > duration + 30:
            return None, dict(evidence, detail='invalid_corrected_timestamp')
    # Verify actual serialized output on heldout identities, including cue ends.
    serialized = output.to_string(subtitles.format)
    parsed = pysubs2.SSAFile.from_string(serialized)
    for a in heldout:
        ids = a['_candidate_ids']
        start, end = min(parsed[i].start for i in ids)/1000, max(parsed[i].end for i in ids)/1000
        if abs(start - a['reference_start']) > 2 or abs(end - a['reference_end']) > 3:
            return None, dict(evidence, detail='serialized_holdout_failed')
    return serialized, dict(evidence, accepted=True, reason='reference_segmented_correction',
                            correction_required=True, segments=models, detail='all_regions_verified')
