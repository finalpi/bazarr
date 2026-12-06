"""Offline speech-timing filter. It checks timing evidence, not dialogue identity."""

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time

import numpy as np
import pysubs2
import webrtcvad


VERSION = 4
BITMAP_REF_VERSION = 1
HZ = 10
WINDOW_SECONDS = 180
MAX_OFFSET = 120
FRACTIONS = (0.12, 0.31, 0.50, 0.69, 0.88)
RATES = (1.0, 1000 / 1001, 1001 / 1000, 24 / 25, 25 / 24, 24000 / 25025, 25025 / 24000)
LOCKS = [threading.Lock() for _ in range(16)]
FAILURES = {}
TEXT_SUBTITLE_CODECS = {'ass', 'mov_text', 'ssa', 'srt', 'subrip', 'text', 'webvtt'}
BITMAP_SUBTITLE_CODECS = {'hdmv_pgs_subtitle', 'dvd_subtitle'}
VALIDATION_SECONDS = 180
_CENTER_AUDIO_FILTER = 'pan=mono|c0=FC,highpass=f=200,lowpass=f=3400'
_BITMAP_EXCLUDED_TITLE = re.compile(
    r'comment(?:ary|aire)?|director|\bforced\b|\bsigns\s*(?:&|and|\+|/)\s*songs\b|'
    r'\b(?:signs|songs|lyrics)[\s_-]*only\b|\bonly[\s_-]*(?:signs|songs|lyrics)\b|\bkaraoke\b|'
    r'解说|評論|评论|强制|強制', re.I)
_BITMAP_SDH_TITLE = re.compile(r'\b(?:sdh|hi|cc)\b|hearing[ _-]?impaired|closed[ _-]?caption', re.I)


def _parse_duration_seconds(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) and value > 0 else None
    text = str(value).strip()
    if not text:
        return None
    try:
        numeric = float(text)
        return numeric if math.isfinite(numeric) and numeric > 0 else None
    except ValueError:
        pass
    match = re.fullmatch(r'(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)', text)
    if not match:
        return None
    seconds = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _stream_duration_seconds(stream):
    if not isinstance(stream, dict):
        return None
    duration = _parse_duration_seconds(stream.get('duration'))
    if duration is not None:
        return duration
    tags = stream.get('tags') or {}
    for key, value in tags.items():
        if str(key).casefold() == 'duration':
            parsed = _parse_duration_seconds(value)
            if parsed is not None:
                return parsed
    return None


def _has_center_channel(stream):
    if not isinstance(stream, dict):
        return False
    try:
        channels = int(stream.get('channels') or 0)
    except (TypeError, ValueError):
        channels = 0
    layout = str(stream.get('channel_layout') or '').strip().lower()
    if not channels and not layout:
        return False
    if 'fc' in re.split(r'[+() ,]+', layout):
        return True
    if any(token in layout for token in ('quad', '2.1', 'stereo', 'mono')):
        return False
    return channels >= 5 or any(layout.startswith(prefix) for prefix in ('3.0', '3.1', '4.1', '5.', '6.', '7.'))


def _safe_log_value(value):
    if value is None:
        return None
    text = str(value)
    text = re.sub(r'https?://\S+', '[redacted-url]', text, flags=re.I)
    text = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [redacted]', text)
    text = re.sub(r'(?i)\b(token|api[_-]?key|password|cookie|authorization|secret|skey)\s*[=:]\s*\S+',
                  r'\1=[redacted]', text)
    return re.sub(r'\s+', ' ', text).strip()[:500]


def _timeout(deadline, limit):
    remaining = limit if deadline is None else min(limit, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError('Timing validation budget exhausted')
    return remaining


def _progress(callback, stage, details=None):
    if callback is not None:
        try:
            callback(stage, details or {})
        except Exception as error:
            logging.warning('BAZARR Timing progress callback failed at %s (%s)', stage, type(error).__name__)


def _run(command, timeout=90):
    return subprocess.run(command, capture_output=True, check=True, timeout=timeout,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout


def _run_with_budget(command, deadline=None, limit=90):
    if deadline is None:
        return _run(command)
    return _run(command, timeout=_timeout(deadline, limit))


def select_audio_reference(video, binary, deadline=None):
    """Select a dialogue reference from the media's original language, not track order."""
    from .audio_reference import select_original_audio_stream

    probe = json.loads(_run_with_budget([
        binary('ffprobe'), '-v', 'error', '-select_streams', 'a', '-show_entries',
        'format=duration:stream=index,codec_type:stream_tags=language,title:stream_disposition=default,comment,visual_impaired,dub',
        '-of', 'json', str(video.original_path)], deadline, 15))
    try:
        duration = float(probe.get('format', {}).get('duration'))
        if math.isfinite(duration) and duration > 0:
            video.duration = duration
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        reference = select_original_audio_stream(
            probe.get('streams', []), getattr(video, 'original_language', None))
    except ValueError:
        logging.warning('BAZARR No original dialogue audio reference for %s (original language: %s)',
                        video.original_path, getattr(video, 'original_language', None))
        raise
    logging.info('BAZARR Original audio reference for %s: %s',
                 _safe_log_value(video.original_path),
                 json.dumps({key: _safe_log_value(value) if isinstance(value, str) else value
                             for key, value in reference.items()}))
    return reference


def extract_activity(path, cache_dir, binary, audio_stream=0, deadline=None, progress=None):
    started = time.monotonic()
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    identity = [VERSION, str(path), stat.st_size, stat.st_mtime_ns, audio_stream]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / ('timing-' + key + '.npz')
    lock = LOCKS[int(key[:2], 16) % len(LOCKS)]
    if not lock.acquire(timeout=_timeout(deadline, VALIDATION_SECONDS)):
        raise TimeoutError('Timed out waiting for audio cache')
    try:
        if FAILURES.get(key, 0) > time.monotonic():
            raise ValueError('Audio extraction temporarily unavailable')
        if cache.exists():
            try:
                with np.load(cache, allow_pickle=False) as saved:
                    duration, starts, activity = float(saved['duration']), saved['starts'], saved['activity']
                    if not math.isfinite(duration) or not 1200 <= duration <= 14400 or \
                            starts.shape != (len(FRACTIONS),) or \
                            activity.shape != (len(FRACTIONS), WINDOW_SECONDS * HZ) or \
                            not np.isfinite(starts).all() or not np.isfinite(activity).all():
                        raise ValueError('Invalid timing cache')
                    logging.info('BAZARR Audio timing cache hit for %s: audio_stream=%s duration=%.3f windows=%s elapsed=%.3fs',
                                 path, audio_stream, duration, len(starts), time.monotonic() - started)
                    _progress(progress, 'audio_cache', {'cache_hit': True, 'total': len(starts)})
                    return duration, starts, activity
            except (OSError, ValueError, KeyError):
                logging.warning('BAZARR Audio timing cache invalid for %s; resampling audio_stream=%s', path, audio_stream)
        logging.info('BAZARR Audio timing cache miss for %s: audio_stream=%s size_bytes=%s', path, audio_stream, stat.st_size)
        _progress(progress, 'audio_cache', {'cache_hit': False, 'total': len(FRACTIONS)})
        # Back off on extraction errors instead of timing out once per provider candidate.
        FAILURES[key] = time.monotonic() + 300
        for expired in [item for item, deadline in list(FAILURES.items()) if deadline < time.monotonic()]:
            FAILURES.pop(expired, None)
        probe = json.loads(_run_with_budget([
            binary('ffprobe'), '-v', 'error', '-show_entries',
            'format=duration:stream=codec_type,duration,channels,channel_layout:stream_tags=DURATION',
            '-of', 'json', str(path)], deadline, 15))
        duration = float(probe['format']['duration'])
        streams = probe.get('streams') or []
        audio_streams = [s for s in streams if isinstance(s, dict) and s.get('codec_type') == 'audio']
        video_streams = [s for s in streams if isinstance(s, dict) and s.get('codec_type') == 'video']
        selected_audio = audio_streams[audio_stream] if 0 <= audio_stream < len(audio_streams) else None
        duration_candidates = [duration] if math.isfinite(duration) and 1200 <= duration <= 14400 else []
        for stream in (selected_audio, video_streams[0] if video_streams else None):
            stream_duration = _stream_duration_seconds(stream)
            if stream_duration is not None and 1200 <= stream_duration <= 14400:
                duration_candidates.append(stream_duration)
        if duration_candidates:
            duration = min(duration_candidates)
        if not math.isfinite(duration) or not 1200 <= duration <= 14400:
            raise ValueError('Duration outside timing-filter range (20 minutes to 4 hours)')
        use_center = _has_center_channel(selected_audio)
        starts = np.array([round((duration - WINDOW_SECONDS) * fraction, 1) for fraction in FRACTIONS])
        activity = []
        for index, start in enumerate(starts, 1):
            sampled = time.monotonic()
            _progress(progress, 'audio_sample', {'index': index, 'total': len(starts), 'start_seconds': float(start)})
            logging.info('BAZARR Audio sample started for %s: window=%s/%s start=%.3f duration=%s audio_stream=%s center=%s remaining=%.3fs',
                         path, index, len(starts), start, WINDOW_SECONDS, audio_stream, use_center,
                         _timeout(deadline, VALIDATION_SECONDS))
            base_cmd = [binary('ffmpeg'), '-nostdin', '-v', 'error', '-ss', str(start),
                        '-i', str(path), '-map', '0:a:%d' % audio_stream, '-t', str(WINDOW_SECONDS), '-vn']
            tail_cmd = ['-ar', '16000', '-f', 's16le', '-c:a', 'pcm_s16le', 'pipe:1']
            if use_center:
                try:
                    raw = _run_with_budget(base_cmd + ['-af', _CENTER_AUDIO_FILTER] + tail_cmd, deadline, 35)
                except subprocess.CalledProcessError:
                    use_center = False
                    raw = _run_with_budget(base_cmd + ['-ac', '1'] + tail_cmd, deadline, 35)
            else:
                raw = _run_with_budget(base_cmd + ['-ac', '1'] + tail_cmd, deadline, 35)
            # WebRTC supports 20 ms PCM frames; average five frames into each 100 ms bin.
            expected = WINDOW_SECONDS * 16000 * 2
            if len(raw) < expected - 3200:
                raise ValueError('Incomplete audio sample')
            raw = raw[:expected].ljust(expected, b'\0')
            vad = webrtcvad.Vad(3)
            frames = [vad.is_speech(raw[i:i + 640], 16000) for i in range(0, expected, 640)]
            activity.append(np.asarray(frames, dtype=np.float64).reshape(-1, 5).mean(axis=1))
            logging.info('BAZARR Audio sample finished for %s: window=%s/%s bytes=%s speech_ratio=%.4f elapsed=%.3fs',
                         path, index, len(starts), len(raw), activity[-1].mean(), time.monotonic() - sampled)
        activity = np.asarray(activity)
        # Limit stale per-video entries without persisting media audio or subtitle text.
        entries = sorted(cache_dir.glob('timing-*.npz'), key=lambda file: file.stat().st_mtime)
        for old in entries[:-511]:
            old.unlink(missing_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache_dir, suffix='.npz', delete=False) as temp:
            temporary = Path(temp.name)
        try:
            np.savez_compressed(temporary, duration=duration, starts=starts, activity=activity)
            os.replace(temporary, cache)
        finally:
            temporary.unlink(missing_ok=True)
        FAILURES.pop(key, None)
        logging.info('BAZARR Audio timing cache stored for %s: audio_stream=%s windows=%s elapsed=%.3fs',
                     path, audio_stream, len(starts), time.monotonic() - started)
        return duration, starts, activity
    finally:
        lock.release()


def parse_intervals(text):
    if not isinstance(text, str) or not text or len(text) > 2_000_000:
        raise ValueError('Missing or excessive subtitle content')
    from subliminal_patch.subtitle_coverage import _subtitle_text_for_parse
    cues = pysubs2.SSAFile.from_string(_subtitle_text_for_parse(text))
    intervals = [(cue.start / 1000, cue.end / 1000) for cue in cues
                 if not cue.is_comment and cue.plaintext.strip() and 0 < cue.end - cue.start <= 20000
                 and cue.start >= 0]
    if len(intervals) < 30:
        raise ValueError('Too few dialogue cues')
    return np.asarray(intervals, dtype=np.float64)


def _correlations(audio, subtitle_window):
    centered = audio - audio.mean()
    n = len(audio)
    sums = np.concatenate(([0.0], np.cumsum(subtitle_window)))
    squares = np.concatenate(([0.0], np.cumsum(subtitle_window ** 2)))
    mean_sum = sums[n:] - sums[:-n]
    variance = np.maximum(squares[n:] - squares[:-n] - mean_sum ** 2 / n, 0)
    denominator = np.sqrt(np.sum(centered ** 2) * variance)
    numerator = np.correlate(subtitle_window, centered, mode='valid')
    return np.divide(numerator, denominator, out=np.zeros_like(numerator), where=denominator > 1e-9)


def evaluate_activity(duration, starts, activity, intervals, search=False):
    """Measure speech-activity timing; a low score alone is inconclusive."""
    valid = np.array([0.08 < sample.mean() < 0.92 and sample.std() > 0.12 for sample in activity])
    if valid.sum() < 3:
        return {'accepted': False, 'reason': 'insufficient_speech', 'windows': int(valid.sum())}
    offsets = MAX_OFFSET - np.arange(MAX_OFFSET * HZ * 2 + 1) / HZ
    candidates = []
    for rate in RATES if search else (1.0,):
        length = int(math.ceil((duration + MAX_OFFSET + WINDOW_SECONDS) * HZ)) + 2
        changes = np.zeros(length + 1)
        scaled = np.rint(intervals * rate * HZ).astype(np.int64)
        left, right = np.clip(scaled[:, 0], 0, length), np.clip(scaled[:, 1], 0, length)
        np.add.at(changes, left, 1)
        np.add.at(changes, right, -1)
        timeline = (np.cumsum(changes[:-1]) > 0).astype(float)
        scores = []
        for start, audio in zip(starts[valid], activity[valid]):
            first = int(round((start - MAX_OFFSET) * HZ))
            indices = first + np.arange(len(audio) + MAX_OFFSET * HZ * 2)
            window = np.zeros(len(indices))
            mask = (indices >= 0) & (indices < length)
            window[mask] = timeline[indices[mask]]
            scores.append(_correlations(audio, window))
        scores = np.array(scores)
        combined = scores.mean(axis=0)
        best = int(combined.argmax()) if search else MAX_OFFSET * HZ
        background = combined[np.abs(offsets - offsets[best]) > 10]
        peak_z = float((combined[best] - background.mean()) / max(background.std(), 0.001))
        candidates.append({'score': float(combined[best]), 'offset_seconds': float(offsets[best]),
                           'rate': rate, 'peak_z': peak_z,
                           'local_offsets_seconds': offsets[scores.argmax(axis=1)].tolist(),
                           'window_scores': scores[:, best].tolist(),
                           '_scores': scores})
    best = max(candidates, key=lambda candidate: candidate['score'])
    best_scores = best.pop('_scores')
    window_scores = np.asarray(best['window_scores'])
    strong_peak = best['score'] >= 0.18 and best['peak_z'] >= 5
    strong_correlation = best['score'] >= 0.25 and best['peak_z'] >= 4
    best_offset = best['offset_seconds']
    near_mask = np.abs(offsets - best_offset) <= 1.5
    far_mask = np.abs(offsets - best_offset) > 3.0
    supported = []
    conflicting = []
    for idx, (w_score, local_offset) in enumerate(zip(window_scores, best['local_offsets_seconds'])):
        row = best_scores[idx]
        far_values = row[far_mask]
        far_max = float(far_values.max()) if len(far_values) else 0.0
        far_mean = float(far_values.mean()) if len(far_values) else 0.0
        far_std = max(float(far_values.std()), 0.001) if len(far_values) else 0.001
        near_score = float(row[near_mask].max()) if near_mask.any() else float(w_score)
        near_z = (near_score - far_mean) / far_std
        far_z = (far_max - far_mean) / far_std
        strict_ok = bool(w_score >= 0.15 and abs(local_offset - best_offset) <= 1.5)
        local_peak_ok = bool(w_score >= 0.18 and near_z >= 3.0 and near_score >= far_max - 0.05)
        supported.append(strict_ok or local_peak_ok)
        conflicting.append(bool(not (strict_ok or local_peak_ok) and far_max >= 0.30 and far_z >= 4.0))
    all_supported = all(supported)
    # Tolerate at most one uninformative interior window (e.g. prolonged battle/music)
    # only when both earliest and latest valid windows are strongly confirmed and the
    # interior outlier shows no contradictory shift peak.
    interior_outlier_ok = bool(
        len(supported) >= 4
        and sum(supported) == len(supported) - 1
        and supported[0] and supported[-1]
        and not any(conflicting)
        and all(window_scores[i] >= 0.18 for i, ok in enumerate(supported) if ok)
        and float(np.mean([window_scores[i] for i, ok in enumerate(supported) if ok])) >= 0.25
    )
    best['accepted'] = bool((strong_peak or strong_correlation) and (all_supported or interior_outlier_ok))
    best['reason'] = 'timing_match' if best['accepted'] else 'timing_not_confirmed'
    best['windows'] = int(valid.sum())
    return best


def _activity_from_intervals(duration, starts, intervals):
    length = int(math.ceil(duration * HZ)) + 2
    changes = np.zeros(length + 1)
    scaled = np.rint(intervals * HZ).astype(np.int64)
    left, right = np.clip(scaled[:, 0], 0, length), np.clip(scaled[:, 1], 0, length)
    np.add.at(changes, left, 1)
    np.add.at(changes, right, -1)
    timeline = (np.cumsum(changes[:-1]) > 0).astype(float)
    width = WINDOW_SECONDS * HZ
    windows = []
    for start in starts:
        first = int(round(start * HZ))
        window = np.zeros(width)
        available = timeline[first:min(first + width, len(timeline))]
        window[:len(available)] = available
        windows.append(window)
    return np.asarray(windows)


def evaluate_reference_alignment(duration, starts, reference_intervals, candidate_intervals):
    """Compare cue activity against a subtitle track muxed with the video."""
    reference_activity = _activity_from_intervals(duration, starts, reference_intervals)
    return evaluate_activity(duration, starts, reference_activity, candidate_intervals)


def _select_bitmap_subtitle_stream(streams, expected_language):
    from .audio_reference import normalize_audio_language

    wanted = normalize_audio_language(expected_language)
    eligible = []
    for stream in streams or []:
        if not isinstance(stream, dict):
            continue
        codec = str(stream.get('codec_name') or '').strip().casefold()
        if stream.get('codec_type') != 'subtitle' or codec not in BITMAP_SUBTITLE_CODECS:
            continue
        tags = {str(key).casefold(): value for key, value in (stream.get('tags') or {}).items()}
        lang = normalize_audio_language(tags.get('language'))
        if wanted and lang != wanted:
            continue
        if not wanted and not lang:
            continue
        title = str(tags.get('title') or '')
        disposition = stream.get('disposition') or {}
        if (disposition.get('forced') in (1, '1', True)
                or disposition.get('comment') in (1, '1', True)
                or _BITMAP_EXCLUDED_TITLE.search(title)):
            continue
        index = stream.get('index')
        if isinstance(index, bool) or not isinstance(index, (int, str)) or not str(index).isdigit():
            continue
        sdh = disposition.get('hearing_impaired') in (1, '1', True) or bool(_BITMAP_SDH_TITLE.search(title))
        eligible.append(((sdh, int(index)), int(index), codec, title))
    return min(eligible, default=None)


def _bitmap_packets_to_intervals(packets, codec, origin):
    items = []
    for packet in packets or []:
        try:
            pts = float(packet['pts_time']) - origin
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(pts) or pts < 0:
            continue
        dur = _parse_duration_seconds(packet.get('duration_time'))
        try:
            size = int(packet.get('size') or 0)
        except (TypeError, ValueError):
            size = 0
        items.append((pts, dur, size))
    items.sort(key=lambda item: item[0])
    intervals = []
    if codec == 'hdmv_pgs_subtitle':
        current_start = None
        for pts, dur, size in items:
            if size > 100:
                if current_start is not None and 0 < pts - current_start <= 20:
                    intervals.append((current_start, pts))
                current_start = pts
            else:
                if current_start is not None:
                    if 0 < pts - current_start <= 20:
                        intervals.append((current_start, pts))
                    current_start = None
    else:
        for pts, dur, _ in items:
            if dur is not None and 0 < dur <= 20:
                intervals.append((pts, pts + dur))
    return intervals


def extract_bitmap_subtitle_activity(video_path, cache_dir, binary, audio_reference, starts, duration, deadline=None):
    """Build bounded cue-activity windows from an embedded PGS/VobSub stream without OCR."""
    if not video_path or not isinstance(audio_reference, dict):
        return None
    try:
        path = Path(video_path).resolve(strict=True)
        if not path.is_file():
            return None
        stat = path.stat()
    except (OSError, ValueError, TypeError):
        return None
    try:
        probe = json.loads(_run_with_budget([
            binary('ffprobe'), '-v', 'error', '-select_streams', 's', '-show_entries',
            'format=start_time:stream=index,codec_type,codec_name:stream_tags=language,title:'
            'stream_disposition=forced,comment,hearing_impaired', '-of', 'json', str(path)], deadline, 15))
    except (TimeoutError, subprocess.TimeoutExpired):
        raise
    except Exception:
        return None
    selected = _select_bitmap_subtitle_stream(probe.get('streams'), audio_reference.get('language'))
    if selected is None:
        return None
    _, stream_index, codec, _ = selected
    raw_origin = (probe.get('format') or {}).get('start_time')
    try:
        origin = float(raw_origin) if raw_origin is not None and not isinstance(raw_origin, bool) else 0.0
    except (TypeError, ValueError, OverflowError):
        origin = 0.0
    if not math.isfinite(origin):
        origin = 0.0
    starts_arr = np.asarray(starts, dtype=np.float64)
    identity = [BITMAP_REF_VERSION, str(path), stat.st_size, stat.st_mtime_ns, stream_index,
                codec, origin, [round(float(s), 2) for s in starts_arr]]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / ('bitmap-ref-' + key + '.npz')
    lock = LOCKS[int(key[:2], 16) % len(LOCKS)]
    if not lock.acquire(timeout=_timeout(deadline, VALIDATION_SECONDS)):
        raise TimeoutError('Timed out waiting for bitmap subtitle reference cache')
    try:
        if cache.exists():
            try:
                with np.load(cache, allow_pickle=False) as saved:
                    activity = saved['activity']
                    if activity.shape == (len(starts_arr), WINDOW_SECONDS * HZ) and np.isfinite(activity).all():
                        return activity
            except (OSError, ValueError, KeyError):
                pass
        width = WINDOW_SECONDS * HZ
        windows = []
        for start in starts_arr:
            begin = origin + max(0.0, float(start) - 15.0)
            end = origin + float(start) + WINDOW_SECONDS + 15.0
            sample = json.loads(_run_with_budget([
                binary('ffprobe'), '-v', 'error', '-select_streams', str(stream_index),
                '-read_intervals', '%.3f%%%.3f' % (begin, end),
                '-show_entries', 'packet=pts_time,duration_time,size',
                '-of', 'json', str(path)], deadline, 25))
            intervals = _bitmap_packets_to_intervals(sample.get('packets'), codec, origin)
            window = np.zeros(width, dtype=np.float64)
            for left_s, right_s in intervals:
                left_i = max(0, int(round((left_s - float(start)) * HZ)))
                right_i = min(width, int(round((right_s - float(start)) * HZ)))
                if right_i > left_i:
                    window[left_i:right_i] = 1.0
            windows.append(window)
        activity = np.asarray(windows, dtype=np.float64)
        with tempfile.NamedTemporaryFile(dir=cache_dir, suffix='.npz', delete=False) as temp:
            temporary = Path(temp.name)
        try:
            np.savez_compressed(temporary, activity=activity)
            os.replace(temporary, cache)
        finally:
            temporary.unlink(missing_ok=True)
        logging.info('BAZARR Embedded bitmap subtitle reference cached for %s: stream=%s codec=%s windows=%s',
                     _safe_log_value(path), stream_index, codec, len(windows))
        return activity
    finally:
        lock.release()


def _bitmap_reference_verification(video, text, intervals, audio_reference, duration, starts, binary,
                                   cache_dir, deadline):
    """Fallback speech-activity check against an embedded PGS/VobSub track."""
    activity = extract_bitmap_subtitle_activity(
        getattr(video, 'original_path', None), cache_dir, binary, audio_reference, starts, duration,
        deadline=deadline)
    if activity is None:
        return None, None
    initial = evaluate_activity(duration, starts, activity, intervals)
    logging.info('BAZARR Embedded bitmap subtitle timing before sync for %s: %s',
                 _safe_log_value(video.original_path), json.dumps(initial))
    if initial['accepted']:
        return text, initial
    correction = evaluate_activity(duration, starts, activity, intervals, search=True)
    logging.info('BAZARR Embedded bitmap subtitle timing search for %s: %s',
                 _safe_log_value(video.original_path), json.dumps(correction))
    if not correction['accepted']:
        return None, correction
    proposed = apply_timing_transform(text, correction['rate'], correction['offset_seconds'])
    verified = evaluate_activity(duration, starts, activity, parse_intervals(proposed))
    logging.info('BAZARR Embedded bitmap subtitle timing after sync for %s: %s offset_seconds=%.3f rate=%.8f',
                 _safe_log_value(video.original_path), json.dumps(verified),
                 correction['offset_seconds'], correction['rate'])
    if verified['accepted']:
        return proposed, verified
    return None, verified



def apply_timing_transform(text, rate, offset_seconds):
    """Apply only the measured linear correction, preserving ASS/SSA styles."""
    if not math.isfinite(rate) or not math.isfinite(offset_seconds) or rate <= 0:
        raise ValueError('Invalid timing correction')
    subtitles = pysubs2.SSAFile.from_string(text)
    format_ = subtitles.format
    if format_ not in ('srt', 'ass', 'ssa'):
        raise ValueError('Unsupported synchronization format')
    retained = []
    for cue in subtitles:
        cue.start = round(cue.start * rate + offset_seconds * 1000)
        cue.end = round(cue.end * rate + offset_seconds * 1000)
        if cue.end > 0 and cue.end > cue.start:
            cue.start = max(0, cue.start)
            retained.append(cue)
    subtitles.events = retained
    corrected = subtitles.to_string(format_)
    if len(corrected) > 2_000_000:
        raise ValueError('Excessive synchronized subtitle content')
    return corrected


def _reference_verification(video, text, audio_reference, duration, starts, binary, cache_dir,
                            deadline, progress):
    """Use independent dialogue/PTS evidence when a VAD score is inconclusive."""
    from .reference_alignment import verify_dialogue_alignment
    from .reference_sampling import extract_reference_cues

    # English anchors require enough English dialogue; avoid media reads for
    # subtitles containing only translated text, logos or short greetings.
    cues = pysubs2.SSAFile.from_string(text)
    english_cues = sum(len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", cue.plaintext)) >= 4
                       for cue in cues if not cue.is_comment)
    if english_cues < 12:
        return None, {'accepted': False, 'reason': 'reference_inconclusive',
                      'detail': 'insufficient_original_language_dialogue'}
    references, metadata = extract_reference_cues(
        video.original_path, cache_dir, binary, audio_reference, starts, duration,
        deadline=deadline, progress=progress, full_timeline=True)
    if not references:
        return None, {'accepted': False, 'reason': 'reference_inconclusive',
                      'detail': metadata.get('detail') or metadata.get('reason', 'reference_unavailable')}
    if metadata.get('full_timeline'):
        from .segmented_alignment import align_full_dialogue
        candidate, evidence = align_full_dialogue(text, references, duration)
        logging.info('BAZARR Full dialogue timing verification: %s', json.dumps(evidence))
        return candidate, evidence
    result = verify_dialogue_alignment(text, references, duration, rates=RATES, max_offset=MAX_OFFSET)
    result['reference_present'] = True
    result['reference_stream'] = metadata.get('stream_index')
    logging.info('BAZARR Embedded dialogue timing evidence for %s: %s',
                 _safe_log_value(video.original_path), json.dumps({k: v for k, v in result.items() if k != 'anchors'}))
    if not result['accepted']:
        return None, result
    if result['rate'] == 1.0 and result['offset_seconds'] == 0:
        return text, result
    candidate = apply_timing_transform(text, result['rate'], result['offset_seconds'])
    # Recheck the actual serialized timestamps; do not commit a proposed fit.
    verified = verify_dialogue_alignment(candidate, references, duration, rates=(1.0,), max_offset=0)
    verified['reference_stream'] = metadata.get('stream_index')
    logging.info('BAZARR Embedded dialogue timing evidence after correction for %s: %s',
                 _safe_log_value(video.original_path), json.dumps({k: v for k, v in verified.items() if k != 'anchors'}))
    if not verified['accepted'] or verified['rate'] != 1.0 or verified['offset_seconds'] != 0:
        return None, dict(verified, accepted=False, reason='reference_inconclusive')
    return candidate, verified


def validate_download(video, subtitle, progress=None):
    from app.config import settings
    if not settings.audio_validation.enabled:
        return True
    from subliminal_patch.subtitle_coverage import subtitle_coverage

    started = time.monotonic()
    deadline = started + VALIDATION_SECONDS
    context = {'video': _safe_log_value(video.original_path),
               'provider': _safe_log_value(getattr(subtitle, 'provider_name', None)),
               'subtitle_id': _safe_log_value(getattr(subtitle, 'id', '')),
               'member': _safe_log_value(getattr(subtitle, 'selected_archive_member', None)),
               'language': _safe_log_value(getattr(subtitle, 'language', ''))}
    subtitle.audio_timing_validated = False
    subtitle.audio_timing_method = None
    subtitle.audio_timing_failure_reason = None
    subtitle.audio_timing_failure_detail = None
    stage = 'subtitle_coverage'

    def rejected(reason, detail=None):
        subtitle.audio_timing_failure_reason = reason
        subtitle.audio_timing_failure_detail = detail or reason
        logging.warning('BAZARR Timing validation rejected: context=%s stage=%s reason=%s detail=%s elapsed=%.3fs',
                        json.dumps(context, ensure_ascii=False), stage, reason, detail or reason,
                        time.monotonic() - started)
        try:
            from .rejections import record_rejection
            record_rejection(video, subtitle, reason, detail)
        except Exception as error:
            logging.warning('BAZARR Unable to persist subtitle rejection: context=%s error_type=%s',
                            json.dumps(context, ensure_ascii=False), type(error).__name__)
        _progress(progress, 'timing_rejected', {'reason': reason})
        return False

    def check_coverage(duration):
        nonlocal stage
        stage = 'subtitle_coverage'
        result = subtitle_coverage(text, duration,
                                   forced=bool(getattr(getattr(subtitle, 'language', None), 'forced', False)),
                                   partial=getattr(subtitle, 'is_partial', False) is True)
        subtitle.audio_timing_coverage = result
        logging.info('BAZARR Subtitle coverage: context=%s result=%s elapsed=%.3fs',
                     json.dumps(context, ensure_ascii=False), json.dumps(result, ensure_ascii=False),
                     time.monotonic() - started)
        _progress(progress, 'subtitle_coverage', result)
        return result

    try:
        from app.get_args import args
        from utilities.binaries import get_binary
        text = subtitle.text
        if not check_coverage(getattr(video, 'duration', None))['accepted']:
            return rejected(subtitle.audio_timing_coverage['reason'])
        intervals = parse_intervals(text)
        stage = 'original_audio'
        _progress(progress, stage)
        reference = select_audio_reference(video, get_binary, deadline=deadline)
        audio_stream = reference['audio_index']
        if not check_coverage(getattr(video, 'duration', None))['accepted']:
            return rejected(subtitle.audio_timing_coverage['reason'])
        stage = 'audio_sample'
        duration, starts, activity = extract_activity(
            video.original_path, os.path.join(args.config_dir, 'cache', 'audio-validation'),
            get_binary, audio_stream, deadline=deadline, progress=progress)
        if not check_coverage(duration)['accepted']:
            return rejected(subtitle.audio_timing_coverage['reason'])
        stage = 'timing_check'
        _timeout(deadline, VALIDATION_SECONDS)
        _progress(progress, stage)
        initial_result = evaluate_activity(duration, starts, activity, intervals)
        logging.info('BAZARR Audio timing validation before sync for %s: %s elapsed=%.3fs',
                     video.original_path, json.dumps(initial_result), time.monotonic() - started)
        # Search the existing original-audio windows. No repeated full-film reads,
        # subtitle-track extraction, or long-lived ffsubsync/ffmpeg descendants.
        if not initial_result['accepted']:
            stage = 'timing_search'
            _progress(progress, stage)
        _timeout(deadline, VALIDATION_SECONDS)
        correction = (initial_result if initial_result['accepted'] else
                      evaluate_activity(duration, starts, activity, intervals, search=True))
        logging.info('BAZARR Sampled original-audio timing search for %s: %s elapsed=%.3fs',
                     video.original_path, json.dumps(correction), time.monotonic() - started)
        candidate = text if initial_result['accepted'] else None
        if candidate is not None:
            subtitle.audio_timing_method = 'original_audio_activity'
        failure_reason = 'timing_not_confirmed'
        if candidate is None and correction['accepted']:
            proposed = apply_timing_transform(text, correction['rate'], correction['offset_seconds'])
            stage = 'timing_verify'
            _progress(progress, stage)
            _timeout(deadline, VALIDATION_SECONDS)
            result = evaluate_activity(duration, starts, activity, parse_intervals(proposed))
            logging.info('BAZARR Audio timing validation after sampled sync for %s: %s offset_seconds=%.3f rate=%.8f elapsed=%.3fs',
                         video.original_path, json.dumps(result), correction['offset_seconds'], correction['rate'],
                         time.monotonic() - started)
            if result['accepted']:
                candidate = proposed
                subtitle.audio_timing_method = 'original_audio_activity'
            else:
                failure_reason = 'corrected_timing_not_confirmed'
        stage = 'reference_check'
        _progress(progress, stage)
        _timeout(deadline, VALIDATION_SECONDS)
        try:
            referenced_candidate, evidence = _reference_verification(
                video, text, reference, duration, starts, get_binary,
                os.path.join(args.config_dir, 'cache', 'subtitle-reference'), deadline, progress)
        except (TimeoutError, subprocess.TimeoutExpired):
            raise
        except Exception as error:
            logging.warning('BAZARR Embedded dialogue evidence unavailable for %s (%s)',
                            _safe_log_value(video.original_path), type(error).__name__)
            return rejected('timing_not_confirmed', 'Dialogue verification could not complete')
        if referenced_candidate is not None:
            # Independent dialogue evidence takes precedence over a VAD
            # peak, including when the original timestamps already match.
            candidate = referenced_candidate
            subtitle.audio_timing_method = 'embedded_original_dialogue'
        elif candidate is None and not evidence.get('reference_present'):
            bitmap_candidate = None
            try:
                bitmap_candidate, bitmap_evidence = _bitmap_reference_verification(
                    video, text, intervals, reference, duration, starts, get_binary,
                    os.path.join(args.config_dir, 'cache', 'subtitle-reference'), deadline)
            except (TimeoutError, subprocess.TimeoutExpired):
                raise
            except Exception as error:
                logging.warning('BAZARR Embedded bitmap subtitle reference unavailable for %s (%s)',
                                _safe_log_value(video.original_path), type(error).__name__)
                bitmap_evidence = None
            if bitmap_candidate is not None:
                candidate = bitmap_candidate
                subtitle.audio_timing_method = 'embedded_subtitle_activity'
            else:
                logging.info('BAZARR Subtitle timing remains inconclusive for %s: %s',
                             _safe_log_value(video.original_path), json.dumps(evidence))
                return rejected(failure_reason, 'Timing remains unconfirmed: ' +
                                str(evidence.get('detail') or evidence.get('reason') or 'insufficient evidence'))
        elif candidate is None or evidence.get('reference_present'):
            logging.info('BAZARR Subtitle timing remains inconclusive for %s: %s',
                         _safe_log_value(video.original_path), json.dumps(evidence))
            return rejected(failure_reason, 'Timing remains unconfirmed: ' +
                            str(evidence.get('detail') or evidence.get('reason') or 'insufficient evidence'))
        _timeout(deadline, VALIDATION_SECONDS)
        if candidate != text:
            subtitle.content = candidate.encode('utf-8')
            subtitle.encoding = subtitle._guessed_encoding = 'utf-8'
        subtitle.audio_timing_validated = True
        _progress(progress, 'timing_accepted')
        logging.info('BAZARR Timing validation accepted: context=%s method=%s elapsed=%.3fs',
                     json.dumps(context, ensure_ascii=False), subtitle.audio_timing_method, time.monotonic() - started)
        return True
    except (TimeoutError, subprocess.TimeoutExpired):
        return rejected('validation_timeout', 'Original-audio timing validation exceeded its time limit')
    except Exception as error:
        # Exception messages can contain external provider URLs; log safe context
        # and the exception type, never subtitle dialogue or signed URLs.
        return rejected('validation_unavailable', type(error).__name__)
