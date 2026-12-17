# coding=utf-8
import io
import json
import os
import subprocess
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from flask import Flask
from subliminal.video import Episode
from subzero.language import Language
from subliminal_patch.core import save_subtitles
from subliminal_patch.providers import assrt as assrt_module
from subliminal_patch.providers.assrt import AssrtProvider, AssrtSubtitle, pack_season, search_query
from subliminal_patch.providers.embeddedsubtitles import _MemoizedFFprobeVideoContainer
from subliminal_patch.providers.utils import SubtitleTooLarge
from subzero.modification.main import SubtitleModifications


def test_assrt_pack_season_and_search_query():
    assert pack_season('KonoSuba! 2 [Ma10p_1080p]') == 2
    assert pack_season('Frieren [Ma10p]') == 1
    assert pack_season('Example 第三季') == 3
    assert pack_season('Example 1+2+剧场版') is None
    assert search_query("KonoSuba – God’s blessing!! S02E03") == "KonoSuba God s blessing S02E03"


def test_assrt_nameless_and_title_only_season_pack_matching():
    video = Episode(
        'KonoSuba.S02E03.mkv',
        'KonoSuba – God’s blessing on this wonderful world!!',
        2,
        3,
        alternative_series=['Kono Subarashii Sekai ni Shukufuku wo! 2', 'Kono Subarashii Sekai ni Shukufuku wo!'],
    )
    nameless = AssrtSubtitle(Language('zho'), '1', None, Mock(), 'tok', 5)
    assert nameless.get_matches(video) == set()

    pack_s2 = AssrtSubtitle(Language('zho'), '2', '[VCB-Studio] Kono Subarashii Sekai ni Shukufuku wo! 2 [Ma10p_1080p]', Mock(), 'tok', 5)
    pack_s2.title_only = True
    assert {'series', 'season', 'episode'}.issubset(pack_s2.get_matches(video))

    pack_s1 = AssrtSubtitle(Language('zho'), '3', '[VCB-Studio] Kono Subarashii Sekai ni Shukufuku wo! [Ma10p_1080p]', Mock(), 'tok', 5)
    pack_s1.title_only = True
    assert 'series' not in pack_s1.get_matches(video)


def test_assrt_extract_from_archive_enforces_size_cap(monkeypatch):
    import subliminal_patch.providers.utils as utils_module

    assrt_module._archive_cache.clear()
    monkeypatch.setattr(assrt_module, 'throttle', lambda *_: None)
    monkeypatch.setattr(
        assrt_module,
        'read_archive_member',
        lambda archive, name: utils_module.read_archive_member(archive, name, max_size=100),
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('ep01.srt', b'A' * 500)
    archive_bytes = buf.getvalue()

    provider = AssrtProvider(token='tok')
    provider.max_request_per_minute = 10
    provider.session = Mock()
    provider.session.get.return_value = SimpleNamespace(
        content=archive_bytes, raise_for_status=lambda: None)

    subtitle = AssrtSubtitle(Language('zho'), '10', 'Show S01', provider.session, 'tok', 10)
    subtitle._archive_url = 'https://example.test/pack.zip'
    subtitle._detail = {'f': 'ep01.srt', 'url': 'https://example.test/ep01.srt'}

    with pytest.raises(SubtitleTooLarge):
        provider._extract_from_archive(subtitle)


def test_embedded_memoized_container_caches_until_file_changes(tmp_path):
    video = tmp_path / 'video.mkv'
    video.write_bytes(b'x' * 100)

    def _probe_stdout(*langs):
        streams = [
            {'index': idx, 'codec_type': 'subtitle', 'codec_name': 'subrip',
             'tags': {'language': lang, 'title': lang}}
            for idx, lang in enumerate(langs, start=2)
        ]
        return SimpleNamespace(stdout=json.dumps({'streams': streams}).encode())

    with patch('fese.container.subprocess.run', side_effect=[
        subprocess.CalledProcessError(1, 'ffprobe'),
        _probe_stdout('eng'),
        _probe_stdout('eng', 'spa'),
    ]) as run:
        container = _MemoizedFFprobeVideoContainer(str(video))
        with pytest.raises(Exception):
            container.get_subtitles()
        first = container.get_subtitles()
        second = container.get_subtitles()
        assert len(first) == 1 and len(second) == 1 and first is not second
        assert run.call_count == 2

        video.write_bytes(b'x' * 101)
        third = container.get_subtitles()
        assert len(third) == 2
        assert run.call_count == 3


def test_forced_subtitle_is_never_tagged_hi_on_save(tmp_path):
    video = tmp_path / 'Movie.mkv'
    video.write_bytes(b'')
    srt_content = b'1\n00:00:01,000 --> 00:00:03,000\n[DOOR SLAMS] Hello\n'
    subtitle = SimpleNamespace(
        content=srt_content,
        text=srt_content.decode('utf-8'),
        format='srt',
        mods=[],
        language=Language('eng', forced=True),
        provider_name='opensubtitlescom',
        get_modified_content=Mock(return_value=srt_content),
    )
    saved = save_subtitles(str(video), [subtitle], formats=('srt',))
    assert len(saved) == 1
    assert not saved[0].language.hi
    assert saved[0].storage_path.endswith('.en.forced.srt')


def test_subzero_srt_timecode_dialogue_fallback():
    content = (
        "1\r\n"
        "00:00:01,000 --> 00:00:04,000\r\n"
        "00:00:33:20\r\n\r\n"
        "2\r\n"
        "00:00:05,000 --> 00:00:08,000\r\n"
        "Hello world\r\n"
    )
    sm = SubtitleModifications()
    assert sm.load(content=content, language=Language('eng')) is True
    assert len(sm.f) == 2


def test_remove_superseded_subtitle_guards(tmp_path):
    import ast
    import importlib.util
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    tp_spec = importlib.util.spec_from_file_location(
        'translation_priority_standalone', repo_root / 'bazarr' / 'subtitles' / 'translation_priority.py')
    tp_mod = importlib.util.module_from_spec(tp_spec)
    tp_spec.loader.exec_module(tp_mod)
    is_llm_subtitle = tp_mod.is_llm_subtitle

    source = (repo_root / 'bazarr' / 'subtitles' / 'download.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    func_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_remove_superseded_subtitle')
    ns = {'os': os, 'is_llm_subtitle': is_llm_subtitle}
    exec(compile(ast.Module(body=[func_node], type_ignores=[]), '<download>', 'exec'), ns)
    remove_superseded = ns['_remove_superseded_subtitle']

    # Protected .llm subtitle is never deleted
    llm_sub = tmp_path / 'Show.llm.zh.ass'
    llm_sub.write_text('llm', encoding='utf-8')
    new_sub = tmp_path / 'Show.zh.srt'
    new_sub.write_text('new', encoding='utf-8')
    remove_superseded(str(llm_sub), [SimpleNamespace(language=Language('zho'), storage_path=str(new_sub))], {'srt'})
    assert llm_sub.exists()

    # Forced subtitle is never deleted by a non-forced replacement
    forced_sub = tmp_path / 'Show.zh.forced.srt'
    forced_sub.write_text('forced', encoding='utf-8')
    remove_superseded(str(forced_sub), [SimpleNamespace(language=Language('zho'), storage_path=str(new_sub))], {'srt'})
    assert forced_sub.exists()

    # Same-path upgrade does not delete the newly written file
    remove_superseded(str(new_sub), [SimpleNamespace(language=Language('zho'), storage_path=str(new_sub))], {'srt'})
    assert new_sub.exists()

    # Different-path normal upgrade deletes old file
    old_sub = tmp_path / 'Show.zh.ass'
    old_sub.write_text('old', encoding='utf-8')
    remove_superseded(str(old_sub), [SimpleNamespace(language=Language('zho'), storage_path=str(new_sub))], {'srt'})
    assert not old_sub.exists()


def test_ui_cross_site_request_guard():
    import ast
    from functools import wraps
    from pathlib import Path
    from typing import Any, Callable
    from urllib.parse import urlparse
    from flask import request

    source = (Path(__file__).resolve().parents[2] / 'bazarr' / 'app' / 'ui.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    funcs = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in ('is_cross_site_request', 'reject_cross_site')
    ]
    ns = {'request': request, 'urlparse': urlparse, 'wraps': wraps, 'Any': Any, 'Callable': Callable}
    exec(compile(ast.Module(body=funcs, type_ignores=[]), '<ui>', 'exec'), ns)
    is_cross_site_request = ns['is_cross_site_request']

    app = Flask(__name__)
    with app.test_request_context('/test/http/127.0.0.1', headers={'Sec-Fetch-Site': 'cross-site'}):
        assert is_cross_site_request() is True
    with app.test_request_context('/test/http/127.0.0.1', headers={'Sec-Fetch-Site': 'same-origin'}):
        assert is_cross_site_request() is False
    with app.test_request_context('/test/http/127.0.0.1', headers={'Origin': 'https://evil.example'}, base_url='http://localhost:6767'):
        assert is_cross_site_request() is True
    with app.test_request_context('/test/http/127.0.0.1', headers={'Origin': 'http://localhost:6767'}, base_url='http://localhost:6767'):
        assert is_cross_site_request() is False
    with app.test_request_context('/test/http/127.0.0.1'):
        assert is_cross_site_request() is False
