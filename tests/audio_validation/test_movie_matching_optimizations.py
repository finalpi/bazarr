"""Regression tests for movie matching, 5.1/PGS timing validation, and SubHD verification handling."""

import ast
import importlib.util
import json
import logging
import operator
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest
from subliminal import Movie
from subzero.language import Language

from subliminal_patch.providers.subhd import SubhdProvider, SubhdSubtitle, SubhdVerificationRequired
from subliminal_patch.movie_fallback import trial_candidates


ROOT = Path(__file__).resolve().parents[2]


def load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


timing = load_module('audio_validation_opt', 'bazarr/subtitles/audio_validation.py')
translation_priority = load_module('translation_priority_opt', 'bazarr/subtitles/translation_priority.py')


def _synthetic_media(seed=27):
    rng = np.random.default_rng(seed)
    intervals, now = [], 0.0
    while now < 3600:
        now += rng.uniform(0.3, 3.0)
        end = now + rng.uniform(0.5, 5.0)
        intervals.append((now, end))
        now = end
    intervals = np.array(intervals)
    starts = np.round((3600 - timing.WINDOW_SECONDS) * np.array(timing.FRACTIONS), 1)
    activity = []
    for start in starts:
        times = start + np.arange(timing.WINDOW_SECONDS * timing.HZ) / timing.HZ
        sample = np.any((times[:, None] >= intervals[:, 0]) & (times[:, None] < intervals[:, 1]), axis=1)
        activity.append(sample.astype(float))
    return 3600.0, starts, np.array(activity), intervals


def test_51_audio_uses_center_channel_and_min_stream_duration(tmp_path, monkeypatch):
    video = tmp_path / 'odyssey.mkv'
    video.write_bytes(b'video')
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command[0] == 'ffprobe':
            return json.dumps({
                'format': {'duration': '10606.944'},
                'streams': [
                    {'codec_type': 'video', 'tags': {'DURATION': '02:52:35.679000000'}},
                    {'codec_type': 'audio', 'channels': 6, 'channel_layout': '5.1(side)',
                     'tags': {'DURATION': '02:56:46.944000000'}},
                    {'codec_type': 'audio', 'channels': 6, 'channel_layout': '5.1',
                     'tags': {'DURATION': '02:52:35.711000000'}},
                ],
            }).encode()
        return b'\0' * (timing.WINDOW_SECONDS * 16000 * 2)

    monkeypatch.setattr(timing, '_run', run)
    duration, starts, _ = timing.extract_activity(video, tmp_path / 'cache', str, audio_stream=1)
    assert duration == pytest.approx(10355.679, abs=0.01)
    ffmpeg_cmds = [cmd for cmd in commands if cmd[0] == 'ffmpeg']
    assert len(ffmpeg_cmds) == 5
    for cmd in ffmpeg_cmds:
        assert '-af' in cmd
        assert cmd[cmd.index('-af') + 1] == timing._CENTER_AUDIO_FILTER
        assert '-ac' not in cmd


def test_51_center_filter_falls_back_to_mono_on_ffmpeg_error(tmp_path, monkeypatch):
    video = tmp_path / 'odd51.mkv'
    video.write_bytes(b'video')
    ffmpeg_cmds = []

    def run(command, **kwargs):
        if command[0] == 'ffprobe':
            return json.dumps({
                'format': {'duration': '2400'},
                'streams': [{'codec_type': 'audio', 'channels': 6, 'channel_layout': '5.1'}],
            }).encode()
        ffmpeg_cmds.append(command)
        if '-af' in command:
            raise subprocess.CalledProcessError(1, command, stderr=b'Invalid channel FC')
        return b'\0' * (timing.WINDOW_SECONDS * 16000 * 2)

    monkeypatch.setattr(timing, '_run', run)
    timing.extract_activity(video, tmp_path / 'cache', str, audio_stream=0)
    assert len(ffmpeg_cmds) == 6  # 1 failed -af + 5 mono fallbacks
    assert '-af' in ffmpeg_cmds[0]
    assert all('-ac' in cmd and '-af' not in cmd for cmd in ffmpeg_cmds[1:])


def test_single_silent_interior_window_accepted_when_edges_confirmed():
    duration, starts, audio, intervals = _synthetic_media()
    changed = audio.copy()
    # Replace interior window 2 with uncorrelated random activity (simulating battle/music).
    rng = np.random.default_rng(99)
    changed[2] = (rng.random(changed.shape[1]) > 0.5).astype(float)
    result = timing.evaluate_activity(duration, starts, changed, intervals)
    assert result['accepted']


def test_drifted_ending_window_is_still_rejected():
    duration, starts, audio, intervals = _synthetic_media()
    changed = audio.copy()
    rng = np.random.default_rng(101)
    # Last window uncorrelated / drifted ending must NEVER be accepted.
    changed[-1] = (rng.random(changed.shape[1]) > 0.5).astype(float)
    result = timing.evaluate_activity(duration, starts, changed, intervals)
    assert not result['accepted']


def test_contradictory_shifted_interior_window_is_still_rejected():
    duration, starts, audio, intervals = _synthetic_media()
    changed = audio.copy()
    # Shift interior window by 15s (strong conflicting peak at != 0s).
    changed[2] = np.roll(changed[2], 150)
    result = timing.evaluate_activity(duration, starts, changed, intervals)
    assert not result['accepted']


def test_bitmap_pgs_packets_and_stream_selection(monkeypatch):
    package = ModuleType('bitmap_pkg')
    package.__path__ = [str(ROOT / 'bazarr/subtitles')]
    monkeypatch.setitem(sys.modules, package.__name__, package)
    spec = importlib.util.spec_from_file_location(
        package.__name__ + '.audio_validation', ROOT / 'bazarr/subtitles/audio_validation.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    streams = [
        {'index': 2, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle',
         'tags': {'language': 'hin', 'title': 'Hindi'}, 'disposition': {}},
        {'index': 3, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle',
         'tags': {'language': 'eng', 'title': 'English Forced'}, 'disposition': {'forced': 1}},
        {'index': 4, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle',
         'tags': {'language': 'eng', 'title': 'English PSDH'}, 'disposition': {'hearing_impaired': 1}},
    ]
    selected = mod._select_bitmap_subtitle_stream(streams, 'eng')
    assert selected is not None and selected[1] == 4 and selected[2] == 'hdmv_pgs_subtitle'

    packets = [
        {'pts_time': '10.0', 'size': '4500'},
        {'pts_time': '12.5', 'size': '25'},
        {'pts_time': '15.0', 'size': '3200'},
        {'pts_time': '17.0', 'size': '19'},
    ]
    assert mod._bitmap_packets_to_intervals(packets, 'hdmv_pgs_subtitle', 0.0) == [(10.0, 12.5), (15.0, 17.0)]


def test_pure_chinese_subtitle_uses_embedded_pgs_activity_when_vad_inconclusive(monkeypatch, tmp_path):
    duration, starts, pgs_activity, intervals = _synthetic_media(seed=33)
    subs = timing.pysubs2.SSAFile()
    for left, right in intervals:
        subs.append(timing.pysubs2.SSAEvent(start=round(left * 1000), end=round(right * 1000), text='中文字幕对白'))
    text = subs.to_string('srt')

    monkeypatch.setitem(sys.modules, 'app.config', SimpleNamespace(
        settings=SimpleNamespace(audio_validation=SimpleNamespace(enabled=True))))
    monkeypatch.setitem(sys.modules, 'app.get_args', SimpleNamespace(args=SimpleNamespace(config_dir=str(tmp_path))))
    monkeypatch.setitem(sys.modules, 'utilities.binaries', SimpleNamespace(get_binary=str))
    monkeypatch.setattr(timing, 'select_audio_reference', lambda *a, **kw: {
        'audio_index': 1, 'stream_index': 2, 'language': 'eng', 'title': 'English'})
    monkeypatch.setattr(timing, 'extract_activity', lambda *a, **kw: (
        duration, starts, np.ones_like(pgs_activity)))  # VAD saturated by loud music
    monkeypatch.setattr(timing, '_reference_verification', lambda *a, **kw: (
        None, {'accepted': False, 'reason': 'reference_inconclusive',
               'detail': 'insufficient_original_language_dialogue'}))
    monkeypatch.setattr(timing, 'extract_bitmap_subtitle_activity', lambda *a, **kw: pgs_activity)

    video = SimpleNamespace(original_path='video.mkv', duration=duration)
    subtitle = SimpleNamespace(text=text, content=text.encode(), encoding='utf-8',
                               _guessed_encoding='utf-8', language=SimpleNamespace(forced=False))
    assert timing.validate_download(video, subtitle)
    assert subtitle.audio_timing_validated is True
    assert subtitle.audio_timing_method == 'embedded_subtitle_activity'


def test_validated_movie_fallback_accepts_subthreshold_bluray_and_skips_cam():
    source = (ROOT / 'custom_libs/subliminal_patch/core.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'download_best_subtitles']
    node = next(n for n in nodes if n.args.args and n.args.args[0].arg == 'self')
    node.decorator_list = []

    class DummyEpisode:
        pass

    class DummyMovie:
        name = 'The Odyssey (2026).mkv'

    class DummyLang:
        basename = 'zh'
        def __str__(self):
            return 'zh'

    scores_map = {'imax_bad': 132, 'cam_sub': 103, 'bluray_good': 102, 'low_sub': 60}
    ns = {
        'Episode': DummyEpisode,
        'MAX_SCORES': {'episode': 360, 'movie': 180},
        'compute_score': lambda matches, sub, video, hi=None: (scores_map[sub.id], scores_map[sub.id]),
        'operator': operator,
        'logger': logging.getLogger('test-fallback'),
        'trial_candidates': trial_candidates,
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'core.py', 'exec'), ns)
    fn = ns['download_best_subtitles']

    lang = DummyLang()
    subs = [
        SimpleNamespace(id='imax_bad', language=lang, matches={'imdb_id', 'title', 'year', 'edition'},
                        hearing_impaired_verifiable=False, hash_verifiable=False,
                        release_info='The.Odyssey.2026.IMAX.1080p.BluRay', provider_name='opensubtitlescom'),
        SimpleNamespace(id='cam_sub', language=lang, matches={'imdb_id', 'title', 'year'},
                        hearing_impaired_verifiable=False, hash_verifiable=False,
                        release_info='The.Odyssey.2026.1080p.CAM.x264-OnlyFlix', provider_name='subdl'),
        SimpleNamespace(id='bluray_good', language=lang, matches={'imdb_id', 'title', 'year'},
                        hearing_impaired_verifiable=False, hash_verifiable=False,
                        release_info='The.Odyssey.2026.2160p.UHD.BluRay.Remux', provider_name='opensubtitlescom'),
        SimpleNamespace(id='low_sub', language=lang, matches={'title'},
                        hearing_impaired_verifiable=False, hash_verifiable=False,
                        release_info='The.Odyssey', provider_name='assrt'),
    ]
    downloaded = []
    pool = SimpleNamespace(download_subtitle=lambda s: downloaded.append(s.id) or True,
                           providers=['opensubtitlescom', 'subdl', 'assrt'])
    def validate(video, sub):
        sub.audio_timing_validated = sub.id == 'bluray_good'
        return sub.audio_timing_validated

    result = fn(pool, subs, DummyMovie(), {lang}, min_score=126,
                allow_movie_trials=True, subtitle_validator=validate)
    assert [s.id for s in result] == ['bluray_good']
    # CAM release was skipped; low_sub never needed.
    assert downloaded == ['imax_bad', 'bluray_good']

    # Without subtitle_validator, fallback must NOT bypass min_score.
    downloaded.clear()
    no_val = fn(pool, subs[1:], DummyMovie(), {lang}, min_score=126, subtitle_validator=None)
    assert no_val == []
    assert downloaded == []

    # Upgrades and disabled timing checks keep the original threshold.
    assert not fn(pool, subs[1:], DummyMovie(), {lang}, min_score=126,
                  allow_movie_trials=False, subtitle_validator=validate)
    assert not downloaded
    # A stale flag or a validator that returns True without actually checking
    # timing cannot promote a subthreshold download.
    assert not fn(pool, subs[1:], DummyMovie(), {lang}, min_score=126,
                  allow_movie_trials=True, subtitle_validator=lambda *_: True)
    assert downloaded == ['bluray_good']


def test_movie_trials_diversify_eligible_providers_and_ignore_duplicates_and_wrong_year():
    def entry(provider, subid, score, year=2026, matches=('title', 'year')):
        sub = SimpleNamespace(provider_name=provider, id=subid, language='zh', release_info='BluRay',
                              hearing_impaired_verifiable=False, year=year)
        return sub, score, score, set(matches), set(matches)

    ranked = [entry('a', 'wrong-year', 115, year=1997), entry('a', 'weak', 114, matches=('title',)),
              *[entry('a', n, 113 - n) for n in range(6)], entry('subhd', 's6sIf8', 104),
              entry('subhd', 's6sIf8', 104), entry('other', 'too-low', 80)]
    candidates = list(trial_candidates(ranked, SimpleNamespace(year=2026), 126, 180, {'zh'}, 'prefer'))
    assert [r[0].id for r in candidates] == [0, 's6sIf8', 1, 2, 3, 4, 5]
    assert candidates[1][1] == 104


def test_subhd_movie_identity_from_release_not_upload_date_or_search_keyword():
    video = Movie('movie.mkv', '奥德赛', year=2026, alternative_titles=['The Odyssey'])
    video.search_keyword = 'Wrong Film'
    def matches(release):
        return SubhdSubtitle(Language('zho'), 'id', 'https://subhd.me/a/id', release, video).get_matches(video)
    actual = matches('奥德赛 The.Odyssey.2026.1080p.Bluray.10bit.DDP5.1.X265-NeoNoir.V2')
    assert {'title', 'year'} <= actual
    assert not actual.intersection({'edition', 'streaming_service'})
    assert 'year' not in matches('The Odyssey 1997 1080p BluRay 2026-01-10')
    assert 'title' not in matches('The Odyssey of Life 2026 BluRay')
    assert 'title' not in matches('Wrong Film 2026 BluRay')


def test_folder_title_extraction_and_alternative_title_merge():
    source = (ROOT / 'bazarr/subtitles/refiners/database.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    helpers = [n for n in tree.body if isinstance(n, (ast.Assign, ast.FunctionDef))
               and getattr(n, 'name', '') in ('_extract_folder_title', '_merge_alternative_titles')
               or (isinstance(n, ast.Assign) and any(
                   getattr(t, 'id', '') in ('_FOLDER_YEAR_RE', '_GENERIC_FOLDERS') for t in n.targets))]
    ns = {'os': os, 're': __import__('re')}
    exec(compile(ast.Module(body=helpers, type_ignores=[]), 'database.py', 'exec'), ns)
    assert ns['_extract_folder_title']('/movies/The Odyssey (2026)/奥德赛 (2026).mkv') == 'The Odyssey'
    assert ns['_extract_folder_title']('/movies/奥德赛 (2026).mkv') is None
    merged = ns['_merge_alternative_titles']('奥德赛', ['奧德賽', 'La Odisea'], ['奥德赛', 'The Odyssey'])
    assert 'The Odyssey' in merged
    assert merged.count('奥德赛') == 0


def test_bitmap_embedded_track_does_not_block_original_language_download():
    existing_pgs = [{'code2': 'en', 'embedded_track_id': 3, 'forced': False, 'path': None, 'format': 'PGS'}]
    langs, supplemental = translation_priority.append_original_language(
        [('zh', 'False', 'False')], 'en', existing_pgs)
    assert langs == [('zh', 'False', 'False'), ('en', 'False', 'False')]
    assert supplemental == ('en', 'False', 'False')

    existing_srt = [{'code2': 'en', 'embedded_track_id': 3, 'forced': False, 'path': None, 'format': 'SRT'}]
    langs2, supplemental2 = translation_priority.append_original_language(
        [('zh', 'False', 'False')], 'en', existing_srt)
    assert langs2 == [('zh', 'False', 'False')]
    assert supplemental2 is None


def test_subhd_wechat_verification_does_not_switch_proxy_or_retry():
    provider = SubhdProvider()
    provider._proxy_url = 'http://127.0.0.1:7890'
    provider._wait = lambda: None
    err = subprocess.CalledProcessError(
        22, ['curl'],
        output=b'{"success":false,"msg":"verify","pass":false,"url":null,"wechatRequired":true}',
        stderr=b'curl: (22) The requested URL returned error: 403')
    video = Movie('/tmp/Odyssey.mkv', 'The Odyssey', year=2026)
    sub = SubhdSubtitle(Language('zho', 'CN'), 's6sIf8', 'https://subhd.tv/a/s6sIf8', 'The Odyssey 2026', video)

    with patch.object(SubhdProvider, '_curl', side_effect=[b'{"success":true}', b'<html></html>', err]) as mock_curl:
        provider.download_subtitle(sub)
    assert mock_curl.call_count == 3  # prepare + down page + 1 failed /api/sub/down (NO retries, NO proxy retry)
    assert provider._use_proxy is False
    assert sub.content is None
    assert sub.download_failure_reason == 'verification_required'


def test_subhd_proxy_transport_error_resets_use_proxy():
    provider = SubhdProvider()
    provider._proxy_url = 'http://127.0.0.1:7890'
    provider._use_proxy = True
    provider._wait = lambda: None
    tls_err = subprocess.CalledProcessError(35, ['curl'], stderr=b'TLS connect error')
    with patch.object(SubhdProvider, '_curl', side_effect=tls_err):
        with pytest.raises(subprocess.CalledProcessError):
            provider._request('https://subhd.tv/api/sub/prepare-download')
    assert provider._use_proxy is False
