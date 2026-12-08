"""Extract a text subtitle stream for use as an LLM translation source."""

import collections
import hashlib
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile


_NON_DIALOGUE_STYLE_RE = re.compile(
    r'(?:^|[\s._-])(?:op|ed|opening|ending|romaji|roma|karaoke|kara|kfx|song|songs|'
    r'lyrics?|signs?|titles?|credits?|typeset\w*|notes?|eyecatch|logo|banner|board|'
    r'edro|eden|opro)(?:[\s._-]|$)|(?:^|[\s._-])(?:op|ed)[-_ ]?(?:rom|en|jp|kanji)(?:[\s._-]|$)',
    re.I,
)
_VECTOR_DRAWING_TAG_RE = re.compile(r'\\p[1-9]\b')
_VECTOR_DRAWING_TEXT_RE = re.compile(
    r'^\s*m\s+-?\d+(?:\.\d+)?\s+-?\d+(?:\.\d+)?(?:\s+[lbspc]\s+-?\d+(?:\.\d+)?)+',
    re.I,
)
_POSITION_TAG_RE = re.compile(r'\\(?:pos|move|org|i?clip)\s*\(', re.I)
_ASS_OVERRIDE_RE = re.compile(r'\{[^}]*\}')


def _normalize_plain(text):
    cleaned = _ASS_OVERRIDE_RE.sub('', str(text or ''))
    cleaned = cleaned.replace('\r\n', '\n').replace('\r', '\n').replace(r'\N', '\n').replace(r'\n', '\n')
    lines = [' '.join(part.split()) for part in cleaned.split('\n')]
    lines = [line for line in lines if line and not _VECTOR_DRAWING_TEXT_RE.match(line)]
    return r'\N'.join(lines).strip()


def _collapse_consecutive_duplicates(events, max_gap_ms=250):
    collapsed = []
    for event in events:
        if (collapsed and
                collapsed[-1].text == event.text and
                event.start - collapsed[-1].end <= max_gap_ms):
            collapsed[-1].end = max(collapsed[-1].end, event.end)
            continue
        collapsed.append(event)
    return collapsed


def _clean_ass_to_srt(ass_path, srt_path):
    import pysubs2

    try:
        subs = pysubs2.load(str(ass_path), encoding='utf-8')
    except UnicodeDecodeError:
        from charset_normalizer import detect
        raw = Path(ass_path).read_bytes()
        encoding = (detect(raw) or {}).get('encoding') or 'utf-8'
        subs = pysubs2.load(str(ass_path), encoding=encoding)

    non_comment = [ev for ev in subs if not ev.is_comment]
    base_events = []
    for ev in non_comment:
        if _VECTOR_DRAWING_TAG_RE.search(ev.text):
            continue
        plain = _normalize_plain(ev.text)
        if not plain:
            continue
        base_events.append((ev, plain))

    # Identify frame-by-frame animated styles (e.g. moving signs / karaoke syllables)
    by_style = collections.defaultdict(list)
    for ev, plain in base_events:
        by_style[ev.style].append((ev, plain))

    animated_styles = set()
    for style, entries in by_style.items():
        if len(entries) < 20:
            continue
        durations = [max(0, ev.end - ev.start) for ev, _ in entries]
        top_repeat = collections.Counter(plain for _, plain in entries).most_common(1)[0][1]
        if statistics.median(durations) <= 150 or top_repeat >= 10:
            animated_styles.add(style)

    dialogue_events = []
    for ev, plain in base_events:
        if ev.style in animated_styles or _NON_DIALOGUE_STYLE_RE.search(ev.style or ''):
            continue
        if _POSITION_TAG_RE.search(ev.text):
            continue
        dialogue_events.append(pysubs2.SSAEvent(start=ev.start, end=ev.end, text=plain))

    # Guard: only use the filtered dialogue set if it keeps meaningful dialogue.
    if len(dialogue_events) >= 10 or (base_events and len(dialogue_events) / len(base_events) >= 0.2):
        chosen = dialogue_events
    else:
        chosen = [pysubs2.SSAEvent(start=ev.start, end=ev.end, text=plain) for ev, plain in base_events]

    chosen.sort(key=lambda ev: (ev.start, ev.end))
    chosen = _collapse_consecutive_duplicates(chosen)
    if not chosen:
        raise ValueError('Cleaned ASS subtitle has no dialogue cues')

    output = pysubs2.SSAFile()
    output.events = chosen
    output.save(str(srt_path), format_='srt', encoding='utf-8')


def _clean_extracted_srt(srt_path):
    raw_text = Path(srt_path).read_text(encoding='utf-8', errors='replace')
    has_ass_markup = bool(re.search(r'\{\\[A-Za-z]|\{=\d+\}', raw_text))
    has_vector = bool(_VECTOR_DRAWING_TEXT_RE.search(raw_text))
    if not has_ass_markup and not has_vector:
        # Fast path: check only if there are >= 5 consecutive identical cues
        import pysubs2
        try:
            subs = pysubs2.SSAFile.from_string(raw_text, format_='srt')
        except Exception:
            return
        run = 1
        has_long_run = False
        for index in range(1, len(subs)):
            if subs[index].text == subs[index - 1].text:
                run += 1
                if run >= 5:
                    has_long_run = True
                    break
            else:
                run = 1
        if not has_long_run:
            return
    else:
        import pysubs2
        try:
            subs = pysubs2.SSAFile.from_string(raw_text, format_='srt')
        except Exception:
            return

    cleaned = []
    for ev in subs:
        plain = _normalize_plain(ev.text)
        if not plain:
            continue
        cleaned.append(pysubs2.SSAEvent(start=ev.start, end=ev.end, text=plain))
    cleaned = _collapse_consecutive_duplicates(cleaned)
    if not cleaned:
        return
    output = pysubs2.SSAFile()
    output.events = cleaned
    output.save(str(srt_path), format_='srt', encoding='utf-8')


def extract_embedded_subtitle(video_path, track_id, cache_dir, binary, language='en', codec=None):
    video = Path(video_path).resolve(strict=True)
    stat = video.stat()
    normalized_codec = str(codec or '').strip().lower()
    is_ass = normalized_codec in {'ass', 'ssa'}
    identity = 'v2:%s:%s:%s:%s:%s' % (video, stat.st_size, stat.st_mtime_ns, track_id, normalized_codec)
    language = ''.join(character for character in str(language) if character.isalnum() or character in '-_') or 'und'
    destination = Path(cache_dir) / (hashlib.sha256(identity.encode()).hexdigest() + f'.{language}.srt')
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and destination.stat().st_size:
        return str(destination)

    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.srt', delete=False) as handle:
        temporary = Path(handle.name)
    ass_temporary = None
    try:
        if is_ass:
            with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.ass', delete=False) as ass_handle:
                ass_temporary = Path(ass_handle.name)
            subprocess.run(
                [binary('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(video),
                 '-map', '0:%s' % track_id, '-c:s', 'copy', '-f', 'ass', '-y', str(ass_temporary)],
                check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            _clean_ass_to_srt(ass_temporary, temporary)
        else:
            subprocess.run(
                [binary('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(video),
                 '-map', '0:%s' % track_id, '-c:s', 'srt', '-f', 'srt', '-y', str(temporary)],
                check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            _clean_extracted_srt(temporary)
        if not temporary.is_file() or not 32 <= temporary.stat().st_size <= 2_000_000:
            raise ValueError('Embedded subtitle extraction produced invalid output')
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
        if ass_temporary is not None:
            ass_temporary.unlink(missing_ok=True)
    return str(destination)
