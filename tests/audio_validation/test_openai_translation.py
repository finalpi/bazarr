import ast
import importlib.util
import json
import logging
import os
from pathlib import Path
import re
import sys
import unicodedata
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'libs'))

import pysubs2
import pytest
from charset_normalizer import detect


def load_translation_namespace(settings):
    source = ROOT / 'bazarr/subtitles/tools/translate/services/openai_translator.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    wanted = {'TranslationConstraintError', 'strip_spurious_markup', '_plain', 'normalize_translation',
              '_display_width', '_word_char', '_speaker_marker_count', '_is_dual_speaker',
              'load_subtitles_with_encoding', 'wrap_translation', '_ass_color', '_ass_style',
              '_ass_note_style', 'apply_ass_style', '_extract_numbered', '_numbered',
              'OpenAICompatibleTranslatorService'}
    nodes = [node for node in tree.body if getattr(node, 'name', None) in wanted]
    namespace = {
        'json': json, 'logging': logging, 'logger': logging.getLogger(__name__), 'os': os, 're': re,
        'time': __import__('time'), 'unicodedata': unicodedata, 'detect': detect,
        'pysubs2': pysubs2, 'requests': SimpleNamespace(RequestException=Exception),
        'settings': settings, 'jobs_queue': SimpleNamespace(update_job_progress=lambda **kwargs: None),
        'get_description': lambda *args: 'Criminal Minds season 1',
        'add_translator_info': lambda *args: None,
        'create_process_result': lambda *args: object(),
        'OMIT_HI_CUE': '__OMIT_HI_CUE__',
        'language_from_alpha2': str, 'language_from_alpha3': str,
        'history_log': lambda **kwargs: None, 'history_log_movie': lambda **kwargs: None,
        'get_active_openai_profile': lambda: {
            'id': 'default', 'name': 'Default',
            'base_url': settings.translator.openai_base_url,
            'api_key': settings.translator.openai_api_key,
            'model': settings.translator.openai_model,
        },
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), namespace)
    return namespace


def translator_settings(**overrides):
    values = dict(openai_model='qwen-test', openai_batch_size=2, openai_context_lines=1,
                  openai_bilingual=True, openai_api_key='',
                  openai_base_url='http://host.docker.internal:11434/v1', openai_timeout=300,
                  translator_info=False, openai_styled_ass=False, openai_cultural_notes=False,
                  openai_ass_font_name='Noto Sans CJK SC', openai_ass_font_size=52,
                  openai_ass_primary_color='#FFFFFF', openai_ass_outline_color='#000000',
                  openai_ass_bold=True, openai_ass_outline=3, openai_ass_shadow=1,
                  openai_ass_margin_v=54,
                  openai_ass_chinese_font_name='Noto Sans CJK SC',
                  openai_ass_chinese_font_size=52,
                  openai_ass_chinese_primary_color='#FFFF80',
                  openai_ass_chinese_outline_color='#000000',
                  openai_ass_chinese_bold=True, openai_ass_chinese_outline=3,
                  openai_ass_chinese_shadow=0,
                  openai_ass_original_font_name='Arial', openai_ass_original_font_size=32,
                  openai_ass_original_primary_color='#FFFFFF',
                  openai_ass_original_outline_color='#000000',
                  openai_ass_original_bold=False, openai_ass_original_outline=2,
                  openai_ass_original_shadow=0, openai_ass_bilingual_margin_v=60)
    values.update(overrides)
    return SimpleNamespace(translator=SimpleNamespace(**values))


def make_service(namespace, source, destination):
    return namespace['OpenAICompatibleTranslatorService'](
        source_srt_file=str(source), dest_srt_file=str(destination), to_lang='zho',
        media_type='episode', sonarr_series_id=1, sonarr_episode_id=22, radarr_id=None,
        forced=False, hi=False, video_path='video.mp4', from_lang='en', orig_to_lang='zh')


def test_wraps_text_by_display_width_and_parses_numbered_output():
    namespace = load_translation_namespace(translator_settings())
    wrapped = namespace['wrap_translation']('这是一句比较长的中文字幕，需要在合适的位置自动断句。', width=12)
    assert r'\N' in wrapped
    assert wrapped.replace(r'\N', '') == '这是一句比较长的中文字幕，需要在合适的位置自动断句。'
    quoted = namespace['wrap_translation']('看来大学生们已经不再喜欢我的“胡志鳅”角色了。', width=18)
    assert not any(line.startswith(tuple('，。！？；：、”’》）】')) for line in quoted.split(r'\N'))
    assert not any(line.endswith(tuple('“‘《（【')) for line in quoted.split(r'\N'))
    invented = namespace['wrap_translation']('呵，什么都这么“drivelous”。', width=10)
    assert r'dr\Nivelous' not in invented
    sentence = '好，很好。你开始能感知别人而不只是自己的感受了。'
    assert r'\N' not in namespace['wrap_translation'](sentence)
    assert namespace['wrap_translation']('这句很短<br>不应换行') == '这句很短不应换行'
    assert namespace['wrap_translation']('See you<br>tomorrow') == 'See you tomorrow'
    assert namespace['wrap_translation']('mañana<br>amigo') == 'mañana amigo'
    assert namespace['wrap_translation']('Hola, amigo.<br>¿Cómo estás?') == 'Hola, amigo. ¿Cómo estás?'
    model_wrapped = namespace['wrap_translation'](
        '你已经开始理解其他人的真实感受<br>而不再只是关注自己的想法和处境。')
    assert model_wrapped == (
        '你已经开始理解其他人的真实感受' + r'\N' + '而不再只是关注自己的想法和处境。')
    clause = namespace['wrap_translation'](sentence, width=18)
    assert r'别\N人' not in clause
    english = namespace['wrap_translation'](
        'We should leave before it gets dark, and meet everyone outside the station.')
    assert r'\N' in english
    assert all(namespace['_display_width'](line) <= 48 for line in english.split(r'\N'))
    assert r'sta\Ntion' not in english
    spanish = namespace['wrap_translation']('Mañana nos encontraremos cerca de la estación central, después de almorzar.')
    assert all(namespace['_display_width'](line) <= 48 for line in spanish.split(r'\N'))
    assert r'estaci\Nón' not in spanish
    assert namespace['_extract_numbered']('```text\n[2] 你好\n[3] 再见\n```', [2, 3]) == {
        2: '你好', 3: '再见'}
    assert namespace['_extract_numbered']('2. 你好\n3) 再见', [2, 3]) == {
        2: '你好', 3: '再见'}
    assert namespace['_extract_numbered']('1. 二十\n2. 二十一', [20, 21]) == {
        20: '二十', 21: '二十一'}


def test_preserves_other_punctuation_and_cleans_chinese_endings():
    namespace = load_translation_namespace(translator_settings())
    normalize = namespace['normalize_translation']
    assert normalize('你好，朋友。你还好吗？') == '你好，朋友。你还好吗？'
    assert normalize('你好，朋友。你还好吗？', 'zho') == '你好 朋友 你还好吗'
    assert normalize('价格是3.5元，编号F.B.I.。', 'zht') == '价格是3.5元 编号F.B.I.'
    assert normalize('— 你好吗？ — 我很好！', 'zho') == '-你好吗 -我很好'
    assert normalize('我…我的意思是...', 'zho') == '我…我的意思是…'
    assert normalize('你还好吗？我很好！', 'zho') == '你还好吗？我很好'
    assert normalize('什么？！<br>我不知道？', 'zht') == '什么<br>我不知道'
    assert namespace['_is_dual_speaker']('-How are you? -I am fine.')
    assert namespace['_speaker_marker_count']('-你好吗？ -我很好') == 2


def test_loads_legacy_encoded_translation_source(tmp_path):
    namespace = load_translation_namespace(translator_settings())
    source = tmp_path / 'legacy.srt'
    chinese = '不，伙计。这是一段用于检测中文字幕编码的测试内容。'
    source.write_bytes(
        f'1\n00:00:01,000 --> 00:00:02,000\n{chinese}\nNo, dude.\n'.encode('gb18030'))

    subtitles = namespace['load_subtitles_with_encoding'](str(source))

    assert len(subtitles) == 1
    assert subtitles[0].text == chinese + r'\N' + 'No, dude.'


def test_context_batches_and_bilingual_output_preserve_cue_timing(tmp_path):
    settings = translator_settings()
    namespace = load_translation_namespace(settings)
    source, destination = tmp_path / 'source.srt', tmp_path / 'translated.srt'
    subtitles = pysubs2.SSAFile()
    for index, text in enumerate(['Previously', 'What did he say?', 'I do not know.', 'Let us leave.', 'All right.']):
        subtitles.append(pysubs2.SSAEvent(start=index * 2000, end=index * 2000 + 1500, text=text))
    subtitles.save(source, format_='srt', encoding='utf-8')
    service = make_service(namespace, source, destination)
    batches = []
    def translate_batch(targets, context, description):
        batches.append((targets, context, description))
        return {item['index']: '这是结合前后文翻译后的自然中文句子。' for item in targets}
    service._translate_batch = translate_batch
    assert service.translate(job_id=1) == str(destination)
    result = pysubs2.load(destination, encoding='utf-8')
    assert [(cue.start, cue.end) for cue in result] == [(cue.start, cue.end) for cue in subtitles]
    assert result[0].text.startswith(r'Previously\N这是')
    assert r'\N' in result[0].text
    assert [len(batch[0]) for batch in batches] == [2, 2, 1]
    assert [item['index'] for item in batches[1][1]] == [1, 2, 3, 4]
    assert batches[1][1][0]['translation'] == '这是结合前后文翻译后的自然中文句子。'
    assert batches[1][1][-1]['translation'] is None


def test_styled_ass_output_uses_configured_appearance(tmp_path):
    settings = translator_settings(
        openai_styled_ass=True,
        openai_ass_chinese_font_name='PingFang SC', openai_ass_chinese_font_size=58,
        openai_ass_chinese_primary_color='#FFE66D', openai_ass_chinese_outline_color='#102030',
        openai_ass_chinese_bold=False, openai_ass_chinese_outline=4,
        openai_ass_chinese_shadow=2,
        openai_ass_original_font_name='Helvetica', openai_ass_original_font_size=30,
        openai_ass_original_primary_color='#FFFFFF', openai_ass_original_outline_color='#203040',
        openai_ass_original_bold=True, openai_ass_original_outline=2,
        openai_ass_original_shadow=1, openai_ass_bilingual_margin_v=72)
    namespace = load_translation_namespace(settings)
    source, destination = tmp_path / 'source.srt', tmp_path / 'episode.llm.zh.ass'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text='Hello'))
    subtitles.save(source, format_='srt', encoding='utf-8')
    service = make_service(namespace, source, destination)
    service._translate_batch = lambda targets, context, description: {
        item['index']: '你好' for item in targets}

    assert service.translate(job_id=1) == str(destination)
    result = pysubs2.load(destination, encoding='utf-8')
    chinese_style = result.styles['Target']
    original_style = result.styles['Original']
    assert result.info['PlayResX'] == '1920'
    assert result.info['PlayResY'] == '1080'
    assert result.info['Collisions'] == 'Reverse'
    assert chinese_style.fontname == 'PingFang SC'
    assert chinese_style.fontsize == 58
    assert chinese_style.primarycolor == pysubs2.Color(255, 230, 109)
    assert chinese_style.outlinecolor == pysubs2.Color(16, 32, 48)
    assert chinese_style.bold is False
    assert chinese_style.outline == 4
    assert chinese_style.shadow == 2
    assert original_style.fontname == 'Helvetica'
    assert original_style.fontsize == 30
    assert original_style.primarycolor == pysubs2.Color(255, 255, 255)
    assert original_style.outlinecolor == pysubs2.Color(32, 48, 64)
    assert original_style.bold is True
    assert original_style.outline == 2
    assert original_style.shadow == 1
    assert chinese_style.marginv == original_style.marginv == 72
    assert [(cue.style, cue.text) for cue in result] == [
        ('Original', 'Hello'), ('Target', '你好')]
    assert result[0].start == result[1].start == 1000
    assert result[0].end == result[1].end == 2500


def test_styled_ass_chinese_only_does_not_duplicate_events(tmp_path):
    settings = translator_settings(openai_styled_ass=True, openai_bilingual=False)
    namespace = load_translation_namespace(settings)
    source, destination = tmp_path / 'source.srt', tmp_path / 'episode.llm.zh.ass'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text='Hello'))
    subtitles.save(source, format_='srt', encoding='utf-8')
    service = make_service(namespace, source, destination)
    service._translate_batch = lambda targets, context, description: {
        item['index']: '你好' for item in targets}

    service.translate(job_id=1)
    result = pysubs2.load(destination, encoding='utf-8')
    assert [(cue.style, cue.text) for cue in result] == [('Target', '你好')]


def test_request_bounds_model_output_and_validates_indices():
    settings = translator_settings()
    namespace = load_translation_namespace(settings)
    captured = {}
    class Response:
        @staticmethod
        def raise_for_status():
            return None
        @staticmethod
        def json():
            return {'choices': [{'message': {'content':
                    '[0] 你好'}}]}
    def post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return Response()
    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service = make_service(namespace, 'source.srt', 'translated.srt')
    target = [{'index': 0, 'content': 'Hello'}]
    assert service._request(target, [target[0]], '') == {0: '你好'}
    assert captured['json']['max_tokens'] == 512
    assert captured['json']['temperature'] == 0
    assert captured['json']['messages'][0]['role'] == 'user'
    assert 'Never add unstated specifications' in captured['json']['messages'][0]['content']
    assert 'For Chinese subtitles, replace commas and periods' in captured['json']['messages'][0]['content']
    assert captured['timeout'] == 300


def test_hearing_impaired_prompt_omits_only_non_dialogue_cues(tmp_path):
    namespace = load_translation_namespace(translator_settings())
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content':
                    '[0] __OMIT_HI_CUE__\n[1] 快走\n[2] 噢，宝贝，你'}}]}

    def post(*args, **kwargs):
        captured.update(kwargs)
        return Response()

    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    source, destination = tmp_path / 'source.srt', tmp_path / 'translated.srt'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2000, text='[DOOR SLAMS]'))
    subtitles.append(pysubs2.SSAEvent(start=3000, end=4000, text='[LAUGHS] Run!'))
    subtitles.append(pysubs2.SSAEvent(start=5000, end=6000, text='OH, BABY, YOU'))
    subtitles.save(source, format_='srt', encoding='utf-8')
    service = make_service(namespace, source, destination)
    targets = [{'index': 0, 'content': '[DOOR SLAMS]'},
               {'index': 1, 'content': '[LAUGHS] Run!'},
               {'index': 2, 'content': 'OH, BABY, YOU'}]

    service._request(targets, targets, '')
    assert 'Keep and translate sung lyrics' not in captured['json']['messages'][0]['content']
    service.remove_hearing_impaired = True
    assert service._request(targets, targets, '') == {
        0: '__OMIT_HI_CUE__', 1: '快走', 2: '噢 宝贝 你'}
    prompt = captured['json']['messages'][0]['content']
    assert 'Keep and translate sung lyrics' in prompt
    assert 'neither speech nor lyrics' in prompt
    assert 'never omit or renumber an index' in prompt
    service._translate_batch = lambda targets, *args: {
        item['index']: {0: '__OMIT_HI_CUE__', 1: '快走', 2: '噢 宝贝 你'}[item['index']]
        for item in targets}
    assert service.translate(job_id=1) == str(destination)
    result = pysubs2.load(destination, encoding='utf-8')
    assert [(cue.start, cue.end) for cue in result] == [(3000, 4000), (5000, 6000)]
    assert '快走' in result[0].text
    assert '噢 宝贝 你' in result[1].text


def test_request_normalizes_and_requires_dual_speaker_markers():
    settings = translator_settings()
    namespace = load_translation_namespace(settings)
    content = {'value': '[0] —你好吗， —我很好。'}

    class Response:
        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {'choices': [{'message': {'content': content['value']}}]}

    namespace['requests'] = SimpleNamespace(
        post=lambda *args, **kwargs: Response(), RequestException=Exception)
    service = make_service(namespace, 'source.srt', 'translated.srt')
    target = [{'index': 0, 'content': '-How are you? -I am fine.'}]

    assert service._request(target, target, '') == {0: '-你好吗 -我很好'}

    content['value'] = '[0] 你好吗 我很好'
    with pytest.raises(ValueError, match=r'speaker_invalid=\[0\]'):
        service._request(target, target, '')


def test_request_prompts_name_policy_by_source_language_without_enforcement():
    settings = translator_settings()
    namespace = load_translation_namespace(settings)
    content = {'value': '[0] Marge 过来一下'}
    captured = {}

    class Response:
        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {'choices': [{'message': {'content': content['value']}}]}

    def post(*args, **kwargs):
        captured.update(kwargs)
        return Response()

    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service = make_service(namespace, 'source.srt', 'translated.srt')
    target = [{'index': 0, 'content': 'Marge, come here.'}]

    assert service._request(target, target, '') == {0: 'Marge 过来一下'}
    prompt_en = captured['json']['messages'][0]['content']
    assert 'do not translate or transliterate them' in prompt_en
    assert 'historical figures, real-world public figures' in prompt_en
    assert 'mythology, religion, or classical literature/epics' in prompt_en
    assert 'place names' in prompt_en

    content['value'] = '[0] 玛姬 过来一下'
    assert service._request(target, target, '') == {0: '玛姬 过来一下'}

    service.from_lang = 'ja'
    assert service._request(target, target, '') == {0: '玛姬 过来一下'}
    prompt_ja = captured['json']['messages'][0]['content']
    assert 'historical figures, real-world public figures' in prompt_ja
    assert 'mythology, religion, or classical literature/epics' in prompt_ja
    assert 'established target-language form' in prompt_ja

    service.to_lang = 'zht'
    assert service._request(target, target, '') == {0: '玛姬 过来一下'}
    assert 'For Chinese subtitles, replace commas and periods' in captured['json']['messages'][0]['content']


def test_non_chinese_request_uses_target_language_and_preserves_punctuation():
    namespace = load_translation_namespace(translator_settings())
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': '[0] Hola, amigo.<br>¿Cómo estás?'}}]}

    def post(*args, **kwargs):
        captured.update(kwargs)
        return Response()

    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service = make_service(namespace, 'source.srt', 'translated.srt')
    service.to_lang = 'spa'
    targets = [{'index': 0, 'content': 'Hello, friend. How are you?'}]
    assert service._request(targets, targets, '') == {0: 'Hola, amigo.<br>¿Cómo estás?'}
    prompt = captured['json']['messages'][0]['content']
    assert 'from en into natural spa' in prompt
    assert 'Do not use commas or periods in Chinese' not in prompt
    assert 'Keep punctuation appropriate for the target language' in prompt


def test_non_chinese_styled_ass_uses_target_style(tmp_path):
    namespace = load_translation_namespace(translator_settings(openai_styled_ass=True))
    source, destination = tmp_path / 'source.srt', tmp_path / 'translated.ass'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text='Hello'))
    subtitles.save(source, format_='srt', encoding='utf-8')
    service = make_service(namespace, source, destination)
    service.to_lang = 'spa'
    service.orig_to_lang = 'es'
    service._translate_batch = lambda targets, context, description: {0: 'Hola, amigo.'}
    assert service.translate(job_id=1) == str(destination)
    result = pysubs2.load(destination, encoding='utf-8')
    assert [(cue.style, cue.text) for cue in result] == [
        ('Original', 'Hello'), ('Target', 'Hola, amigo.')]
    assert result.styles['Target'].fontname == 'Noto Sans CJK SC'


def test_constraint_retry_only_resubmits_invalid_lines():
    namespace = load_translation_namespace(translator_settings())
    service = make_service(namespace, 'source.srt', 'translated.srt')
    calls = []

    def request(targets, context, description):
        calls.append([item['index'] for item in targets])
        if len(calls) == 1:
            raise namespace['TranslationConstraintError'](
                'one invalid line', {0: '合格'}, {1})
        return {1: '修复'}

    service._request = request
    targets = [{'index': 0, 'content': 'Good'}, {'index': 1, 'content': 'Bad'}]
    context = [dict(item, translation=None) for item in targets]

    assert service._translate_batch(targets, context, '') == {0: '合格', 1: '修复'}
    assert calls == [[0, 1], [1]]


def test_incomplete_numbered_output_only_retains_exact_ids():
    ns = load_translation_namespace(translator_settings())
    parse = ns['_extract_numbered']
    assert parse('[20] First\n[22] Third', [20, 21, 22], allow_partial=True) == {
        20: 'First', 22: 'Third'}
    with pytest.raises(ValueError, match='missing='):
        parse('[1] First\n[3] Third', [20, 21, 22], allow_partial=True)
    with pytest.raises(ValueError, match='duplicate'):
        parse('[20] First\n[20] Other', [20, 21], allow_partial=True)
    assert parse('', [20, 21], allow_partial=True) == {}


def test_numbered_context_extras_preserve_exact_targets_without_remapping():
    parse = load_translation_namespace(translator_settings())['_extract_numbered']
    assert parse('[19] Context\n[20] First\n[21] Second\n[22] Context',
                 [20, 21], context_ids=[19, 22]) == {20: 'First', 21: 'Second'}
    assert parse('[19] Context\n[21] Second', [20, 21], allow_partial=True,
                 context_ids=[19, 22]) == {21: 'Second'}
    with pytest.raises(ValueError, match='unexpected='):
        parse('[20] First\n[21] Second\n[99] Unknown', [20, 21], context_ids=[19, 22])
    with pytest.raises(ValueError, match='duplicate'):
        parse('[19] Context\n[20] First\n[20] Again', [20, 21], context_ids=[19])


def test_request_context_has_no_output_numbers_and_extra_context_is_ignored():
    ns = load_translation_namespace(translator_settings())
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'message': {'content': '[19] 上文\n[20] 你好\n[21] 下文'}}]})
    ns['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service = make_service(ns, 'source.srt', 'translated.srt')
    targets = [{'index': 20, 'content': 'Hello'}]
    context = [{'index': 19, 'content': 'Before'}, *targets, {'index': 21, 'content': 'After'}]
    assert service._request(targets, context, '') == {20: '你好'}
    prompt = calls[0]['json']['messages'][0]['content']
    assert '[19]' not in prompt and '[21]' not in prompt
    assert 'Source: Before' in prompt and 'Source: After' in prompt


def test_english_output_does_not_trigger_language_or_name_review():
    ns = load_translation_namespace(translator_settings())
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(raise_for_status=lambda: None,
            json=lambda: {'choices': [{'message': {'content': '[20] Marge\n[21] Blue-Haired Lawyer'}}]})
    ns['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service = make_service(ns, 'source.srt', 'translated.srt')
    targets = [{'index': 20, 'content': 'Marge'}, {'index': 21, 'content': 'Blue-Haired Lawyer'}]
    assert service._translate_batch(targets, targets, '') == {20: 'Marge', 21: 'Blue-Haired Lawyer'}
    assert len(calls) == 1


def test_echoed_english_batch_triggers_retry_with_temperature_bump(monkeypatch):
    ns = load_translation_namespace(translator_settings())
    monkeypatch.setattr(ns['time'], 'sleep', lambda _: None)
    service = make_service(ns, 'source.srt', 'translated.srt')
    responses = iter([
        "[600] ♪ But then love goes away ♪\n"
        "[601] ♪ No matter what it doesn't stay as strong ♪\n"
        "[602] ♪ And then you're left with nothing ♪\n"
        "[603] 好的",
        "[600] ♪ 但爱终会消逝 ♪\n[601] ♪ 无论如何它都不再坚固 ♪",
        "[602] ♪ 然后你便一无所有 ♪",
    ])
    temps = []

    def post(*args, **kwargs):
        temps.append(kwargs['json']['temperature'])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'finish_reason': 'stop', 'message': {'content': next(responses)}}]})

    ns['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    targets = [
        {'index': 600, 'content': '♪ But then love goes away ♪'},
        {'index': 601, 'content': "♪ No matter what it doesn't stay as strong ♪"},
        {'index': 602, 'content': "♪ And then you're left with nothing ♪"},
        {'index': 603, 'content': 'Okay'},
    ]
    assert service._translate_batch(targets, targets, '') == {
        600: '♪ 但爱终会消逝 ♪',
        601: '♪ 无论如何它都不再坚固 ♪',
        602: '♪ 然后你便一无所有 ♪',
        603: '好的',
    }
    assert temps[0] == 0
    assert temps[1:] == [0.2, 0.2]


def test_repeated_name_chants_and_codec_metadata_are_not_flagged_as_echoed():
    ns = load_translation_namespace(translator_settings())
    service = make_service(ns, 'source.srt', 'translated.srt')
    calls = []

    def post(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'finish_reason': 'stop', 'message': {'content': (
                '[515] ♪ Timmy Timmy Timmy Timmy ♪\n'
                '[516] ♪ Timmy Timmy Timmy ♪\n'
                '[517] ♪ Timmy Timmy Timmy Timmy ♪\n'
                '[518] ♪ Timmy Timmy Timmy Timmy Timmy ♪\n'
                '[519] movie info: DX50 720x400 30.0fps 32.9 MB\n'
                '[520] 伙计 Timmy 快点'
            )}}]})

    ns['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    targets = [
        {'index': 515, 'content': '♪ Timmy, Timmy, Timmy, Timmy ♪'},
        {'index': 516, 'content': '♪ Timmy, Timmy, Timmy ♪'},
        {'index': 517, 'content': '♪ Timmy, Timmy, Timmy, Timmy ♪'},
        {'index': 518, 'content': '♪ Timmy, Timmy, Timmy, Timmy, Timmy ♪'},
        {'index': 519, 'content': 'movie info: DX50  720x400 30.0fps 32.9 MB'},
        {'index': 520, 'content': 'Dude, Timmy, come on.'},
    ]
    result = service._translate_batch(targets, targets, '')
    assert result[515] == '♪ Timmy Timmy Timmy Timmy ♪'
    assert result[518] == '♪ Timmy Timmy Timmy Timmy Timmy ♪'
    assert result[520] == '伙计 Timmy 快点'
    assert len(calls) == 1


def test_small_persistent_echo_group_splits_to_single_cues_on_final_round(monkeypatch):
    ns = load_translation_namespace(translator_settings())
    monkeypatch.setattr(ns['time'], 'sleep', lambda _: None)
    service = make_service(ns, 'source.srt', 'translated.srt')
    calls = []
    responses = iter([
        '[0] Stan Kyle Cartman Kenny\n'
        '[1] Butters Token Clyde Craig\n'
        '[2] Wendy Bebe Red Heidi\n'
        '[3] 好的\n[4] 走吧\n[5] 快点\n[6] 来了\n[7] 明白',
        '[0] Stan Kyle Cartman Kenny\n'
        '[1] Butters Token Clyde Craig\n'
        '[2] Wendy Bebe Red Heidi',
        '[0] Stan Kyle Cartman Kenny',
        '[1] Butters Token Clyde Craig',
        '[2] Wendy Bebe Red Heidi',
    ])

    def post(*args, **kwargs):
        calls.append(kwargs['json']['messages'][0]['content'])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'finish_reason': 'stop', 'message': {'content': next(responses)}}]})

    ns['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    targets = [
        {'index': 0, 'content': 'Stan, Kyle, Cartman, Kenny'},
        {'index': 1, 'content': 'Butters, Token, Clyde, Craig'},
        {'index': 2, 'content': 'Wendy, Bebe, Red, Heidi'},
        {'index': 3, 'content': 'Okay.'},
        {'index': 4, 'content': "Let's go."},
        {'index': 5, 'content': 'Hurry up.'},
        {'index': 6, 'content': 'Coming.'},
        {'index': 7, 'content': 'Got it.'},
    ]
    result = service._translate_batch(targets, targets, '')
    assert result[0] == 'Stan Kyle Cartman Kenny'
    assert result[1] == 'Butters Token Clyde Craig'
    assert result[2] == 'Wendy Bebe Red Heidi'
    assert result[3] == '好的'
    assert len(calls) == 5
    assert 'Return ONLY these requested indices: 0\n' in calls[2]
    assert 'Return ONLY these requested indices: 1\n' in calls[3]
    assert 'Return ONLY these requested indices: 2\n' in calls[4]


def test_large_persistent_echo_batch_still_fails(monkeypatch):
    ns = load_translation_namespace(translator_settings())
    monkeypatch.setattr(ns['time'], 'sleep', lambda _: None)
    service = make_service(ns, 'source.srt', 'translated.srt')
    targets = [
        {'index': i, 'content': f'This is real English sentence number {word} today.'}
        for i, word in enumerate(['one', 'two', 'three', 'four', 'five', 'six',
                                  'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'])
    ]

    def post(*args, **kwargs):
        prompt = kwargs['json']['messages'][0]['content']
        marker = 'Subtitles to translate:\n'
        echoed_block = prompt.split(marker, 1)[1]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'finish_reason': 'stop', 'message': {'content': echoed_block}}]})

    ns['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    with pytest.raises(RuntimeError, match='echoed='):
        service._translate_batch(targets, targets, '')


def test_right_ids_with_neighboring_meanings_retry_only_displaced_cues(monkeypatch):
    namespace = load_translation_namespace(translator_settings())
    service = make_service(namespace, 'source.srt', 'translated.srt')
    monkeypatch.setattr(namespace['time'], 'sleep', lambda _: None)
    responses = iter(['[18] 把灯关了\n[19] 好极了\n[20] 这太蠢了\n[21] 让星星出来',
                      '[19] 这太蠢了\n[20] 好极了'])
    calls, verification = [], []

    def post(*args, **kwargs):
        calls.append(kwargs['json']['messages'][0]['content'])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'message': {'content': next(responses)}}]})

    def check(targets, context, translations):
        verification.append(list(translations))
        return {19, 20} if translations[19] == '好极了' else set()

    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service._check_cue_alignment = check
    targets = [{'index': i, 'content': line} for i, line in enumerate(
        ['Turn off the light.', 'This is stupid.', 'That is wonderful.', 'Let the stars come out.'], 18)]
    assert service._translate_batch(targets, targets, '') == {
        18: '把灯关了', 19: '这太蠢了', 20: '好极了', 21: '让星星出来'}
    assert len(calls) == 2
    assert 'Return ONLY these requested indices: 19, 20\n' in calls[1]
    assert verification == [[18, 19, 20, 21], [19, 20]]


def test_isolated_single_cue_recovery_accepts_persistent_cue_guard_suspect(monkeypatch):
    namespace = load_translation_namespace(translator_settings())
    service = make_service(namespace, 'source.srt', 'translated.srt')
    monkeypatch.setattr(namespace['time'], 'sleep', lambda _: None)
    responses = iter([
        '[190] 这十字架真沉\n[191] 天哪 这实在太逊了\n[195] 哦 Peter 真逊',
        '[191] 天哪 这实在太逊了',
    ])
    calls = []

    def post(*args, **kwargs):
        calls.append(kwargs['json']['messages'][0]['content'])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'message': {'content': next(responses)}}]})

    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service._check_cue_alignment = lambda targets, context, translations: (
        {191} if 191 in translations else set())
    targets = [
        {'index': 190, 'content': 'This cross is seriously heavy'},
        {'index': 191, 'content': 'Oh man, this is totally weak.'},
        {'index': 195, 'content': 'Oh Peter, weak. Peter, lame.'},
    ]
    assert service._translate_batch(targets, targets, '') == {
        190: '这十字架真沉', 191: '天哪 这实在太逊了', 195: '哦 Peter 真逊'}
    assert len(calls) == 2
    assert 'Return ONLY these requested indices: 191\n' in calls[1]


def test_final_displacement_round_splits_multi_cue_group_to_single_cues(monkeypatch):
    namespace = load_translation_namespace(translator_settings())
    service = make_service(namespace, 'source.srt', 'translated.srt')
    monkeypatch.setattr(namespace['time'], 'sleep', lambda _: None)
    responses = iter([
        '[317] 好的\n[318] 呜呜哇\n[319] 没错 很好',
        '[318] 呜呜哇\n[319] 没错 很好',
        '[318] 呜呜哇',
        '[319] 没错 很好',
    ])
    calls = []

    def post(*args, **kwargs):
        calls.append(kwargs['json']['messages'][0]['content'])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'choices': [{'message': {'content': next(responses)}}]})

    namespace['requests'] = SimpleNamespace(post=post, RequestException=Exception)
    service._check_cue_alignment = lambda targets, context, translations: (
        {idx for idx in (318, 319) if idx in translations})
    targets = [
        {'index': 317, 'content': 'Okay.'},
        {'index': 318, 'content': 'Booo-woop!'},
        {'index': 319, 'content': 'Fine, just fine.'},
    ]
    assert service._translate_batch(targets, targets, '') == {
        317: '好的', 318: '呜呜哇', 319: '没错 很好'}
    assert len(calls) == 4
    assert 'Return ONLY these requested indices: 318, 319\n' in calls[1]
    assert 'Return ONLY these requested indices: 318\n' in calls[2]
    assert 'Return ONLY these requested indices: 319\n' in calls[3]


def test_first_displacement_retry_keeps_a_small_group_in_one_request(monkeypatch):
    ns = load_translation_namespace(translator_settings())
    service = make_service(ns, 'source.srt', 'translated.srt')
    monkeypatch.setattr(ns['time'], 'sleep', lambda _: None)
    targets = [{'index': index, 'content': str(index)} for index in range(8)]
    calls = []

    def request(batch, context, description):
        ids = [cue['index'] for cue in batch]
        calls.append(ids)
        if len(calls) == 1:
            raise ns['TranslationConstraintError']('displaced', {0: 'first', 7: 'last'}, range(1, 7), range(1, 7))
        return dict.fromkeys(ids, 'corrected')

    service._request = request
    result = service._translate_batch(targets, targets, '')
    assert calls == [list(range(8)), list(range(1, 7))]
    assert result[0] == 'first' and result[7] == 'last'


def test_missing_index_recovery_preserves_valid_cues_and_context():
    ns = load_translation_namespace(translator_settings())
    service = make_service(ns, 'source.srt', 'translated.srt')
    calls = []

    def request(targets, context, description):
        calls.append([t['index'] for t in targets])
        if len(calls) == 1:
            raise ns['TranslationConstraintError']('missing=[21]', {20: 'first', 22: 'third'}, {21})
        assert next(t for t in context if t['index'] == 20)['translation'] == 'first'
        return {21: 'second'}

    service._request = request
    targets = [{'index': i, 'content': str(i)} for i in (20, 21, 22)]
    assert service._translate_batch(targets, [dict(t) for t in targets], '') == {
        20: 'first', 21: 'second', 22: 'third'}
    assert calls == [[20, 21, 22], [21]]


def test_request_partial_response_keeps_only_valid_normalized_lines():
    ns = load_translation_namespace(translator_settings())
    ns['requests'] = SimpleNamespace(post=lambda *a, **k: SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: {'choices': [{'finish_reason': 'length', 'message': {
            'content': '[20] Hello，friend。\n[22] One speaker'}}]}))
    service = make_service(ns, 'source.srt', 'translated.srt')
    targets = [{'index': 20, 'content': 'Hello'}, {'index': 21, 'content': 'Missing'},
               {'index': 22, 'content': '-Hello -Bye'}]
    with pytest.raises(ns['TranslationConstraintError'], match='finish_reason=length') as err:
        service._request(targets, targets, '')
    assert err.value.partial_result == {20: 'Hello friend'}
    assert err.value.invalid_ids == {21, 22}


def test_malformed_batch_recovery_reduces_request_size(monkeypatch):
    ns = load_translation_namespace(translator_settings())
    monkeypatch.setattr(ns['time'], 'sleep', lambda _: None)
    service = make_service(ns, 'source.srt', 'translated.srt')
    calls = []

    def request(targets, *args):
        calls.append(len(targets))
        if len(targets) > 1:
            raise ValueError('bad numbering')
        return {t['index']: 'ok' for t in targets}

    service._request = request
    targets = [{'index': i, 'content': str(i)} for i in range(4)]
    assert service._translate_batch(targets, targets, '') == dict.fromkeys(range(4), 'ok')
    assert calls == [4, 2, 2, 1, 1, 1, 1]


def processing_function(name, namespace):
    source = ROOT / 'bazarr/subtitles/processing.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
    return namespace[name]


def test_auto_translation_queues_only_when_chinese_is_missing(tmp_path, monkeypatch):
    queued = []
    settings = SimpleNamespace(translator=SimpleNamespace(auto_translate_missing_chinese=True))
    metadata = SimpleNamespace(sonarrEpisodeId=22, sonarrSeriesId=1)
    chinese = tmp_path / 'episode.llm.zh.srt'
    english = tmp_path / 'episode.en.srt'
    english.write_text('source', encoding='utf-8')
    modules = {
        'app.database': SimpleNamespace(get_subtitles=lambda **kwargs: []),
        'subzero.language': SimpleNamespace(Language=lambda code: code),
        'subliminal_patch.core': SimpleNamespace(get_subtitle_path=lambda *args, **kwargs: str(chinese)),
        'utilities.helper': SimpleNamespace(get_target_folder=lambda path: None),
        'subtitles.tools.translate.main': SimpleNamespace(
            translate_subtitles_file=lambda **kwargs: queued.append(kwargs)),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    function = processing_function('_queue_missing_chinese_translation',
                                   {'settings': settings, 'logging': logging, 'os': os,
                                    'is_llm_subtitle': lambda path: '.llm.' in path,
                                    'mark_as_llm_subtitle': lambda path, video: path})
    assert function('video.mp4', str(english), 'en', False, 'series', metadata)
    assert queued[0]['to_lang'] == 'zh'
    assert queued[0]['low_priority'] is True
    queued.clear()
    modules['app.database'].get_subtitles = lambda **kwargs: [
        {'code2': 'zh', 'embedded_track_id': 0, 'path': None}]
    assert not function('video.mp4', str(english), 'en', False, 'series', metadata)
    assert not queued
    assert not function('video.mp4', str(english), 'en', True, 'series', metadata)


def test_authoritative_traditional_chinese_blocks_llm_translation(tmp_path, monkeypatch):
    queued = []
    settings = SimpleNamespace(translator=SimpleNamespace(auto_translate_missing_chinese=True))
    metadata = SimpleNamespace(sonarrEpisodeId=22, sonarrSeriesId=1)
    traditional = tmp_path / 'episode.zh-TW.srt'
    traditional.write_text('existing', encoding='utf-8')
    simplified = tmp_path / 'episode.zh.srt'
    modules = {
        'app.database': SimpleNamespace(get_subtitles=lambda **kwargs: [
            {'code2': 'zt', 'embedded_track_id': None, 'path': str(traditional)}]),
        'subzero.language': SimpleNamespace(Language=lambda code: code),
        'subliminal_patch.core': SimpleNamespace(get_subtitle_path=lambda *args, **kwargs: str(simplified)),
        'utilities.helper': SimpleNamespace(get_target_folder=lambda path: None),
        'subtitles.tools.translate.main': SimpleNamespace(
            translate_subtitles_file=lambda **kwargs: queued.append(kwargs)),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    function = processing_function('_queue_missing_chinese_translation',
                                   {'settings': settings, 'logging': logging, 'os': os,
                                    'is_llm_subtitle': lambda path: '.llm.' in path,
                                    'mark_as_llm_subtitle': lambda path, video: path})
    assert not function('video.mp4', None, None, False, 'series', metadata)
    assert not queued


def test_embedded_chinese_blocks_llm_but_embedded_english_is_preferred(tmp_path, monkeypatch):
    queued = []
    settings = SimpleNamespace(translator=SimpleNamespace(auto_translate_missing_chinese=True))
    metadata = SimpleNamespace(sonarrEpisodeId=22, sonarrSeriesId=1)
    destination = tmp_path / 'episode.llm.zh.srt'
    extracted = tmp_path / 'embedded.en.srt'
    extracted.write_text('embedded source', encoding='utf-8')
    current = {'items': [
        {'code2': 'en', 'embedded_track_id': 4, 'forced': False, 'hi': False, 'path': None},
    ]}
    modules = {
        'app.database': SimpleNamespace(get_subtitles=lambda **kwargs: current['items']),
        'app.get_args': SimpleNamespace(args=SimpleNamespace(config_dir=str(tmp_path))),
        'utilities.binaries': SimpleNamespace(get_binary=str),
        'subtitles.embedded_translation': SimpleNamespace(
            extract_embedded_subtitle=lambda *args, **kwargs: str(extracted)),
        'subzero.language': SimpleNamespace(Language=lambda code: code),
        'subliminal_patch.core': SimpleNamespace(get_subtitle_path=lambda *args, **kwargs: str(destination)),
        'utilities.helper': SimpleNamespace(get_target_folder=lambda path: None),
        'subtitles.tools.translate.main': SimpleNamespace(
            translate_subtitles_file=lambda **kwargs: queued.append(kwargs)),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    function = processing_function('_queue_missing_chinese_translation',
                                   {'settings': settings, 'logging': logging, 'os': os,
                                    'is_llm_subtitle': lambda path: '.llm.' in path,
                                    'mark_as_llm_subtitle': lambda path, video: path})
    assert function('video.mp4', None, None, False, 'series', metadata)
    assert queued[0]['source_srt_file'] == str(extracted)
    queued.clear()
    current['items'].append(
        {'code2': 'zt', 'embedded_track_id': 5, 'forced': False, 'hi': False, 'path': None})
    assert not function('video.mp4', None, None, False, 'series', metadata)
    assert not queued


def test_llm_and_embedded_chinese_do_not_satisfy_external_chinese_search():
    source = ROOT / 'bazarr/subtitles/translation_priority.py'
    namespace = {'os': os}
    exec(compile(ast.parse(source.read_text(encoding='utf-8')), str(source), 'exec'), namespace)
    counts = namespace['counts_as_available_subtitle']
    assert not counts({'path': 'episode.llm.zh.srt', 'code2': 'zh'}, True)
    assert not counts({'path': None, 'code2': 'zh', 'embedded_track_id': 3}, True)
    assert counts({'path': None, 'code2': 'en', 'embedded_track_id': 4}, True)
    assert counts({'path': 'episode.zh.srt', 'code2': 'zh'}, True)
    mark = namespace['mark_as_llm_subtitle']
    assert mark('/media/episode.zh.srt', '/media/episode.mkv') == '/media/episode.llm.zh.srt'
    assert mark('/media/episode.zh-TW.srt', '/media/episode.mkv') == '/media/episode.llm.zh-TW.srt'


def test_original_language_search_is_added_only_without_an_existing_source():
    source = ROOT / 'bazarr/subtitles/translation_priority.py'
    namespace = {'os': os}
    exec(compile(ast.parse(source.read_text(encoding='utf-8')), str(source), 'exec'), namespace)
    append = namespace['append_original_language']
    languages, supplemental = append([('zh', 'False', 'False')], 'ja', [])
    assert languages == [('zh', 'False', 'False'), ('ja', 'False', 'False')]
    assert supplemental == ('ja', 'False', 'False')
    for existing in (
            [{'code2': 'ja', 'embedded_track_id': 3, 'forced': False, 'path': None}],
            [{'code2': 'ja', 'embedded_track_id': None, 'forced': False, 'path': 'episode.ja.srt'}]):
        languages, supplemental = append([('zh', 'False', 'False')], 'ja', existing)
        assert languages == [('zh', 'False', 'False')]
        assert supplemental is None


def test_original_language_translation_precedes_english(tmp_path, monkeypatch):
    queued = []
    settings = SimpleNamespace(translator=SimpleNamespace(auto_translate_missing_chinese=True))
    metadata = SimpleNamespace(sonarrEpisodeId=22, sonarrSeriesId=1, originalLanguage='Japanese')
    destination = tmp_path / 'episode.llm.zh.srt'
    japanese = tmp_path / 'episode.ja.srt'
    english = tmp_path / 'episode.en.srt'
    japanese.write_text('Japanese source', encoding='utf-8')
    english.write_text('English source', encoding='utf-8')
    existing = [
        {'code2': 'en', 'embedded_track_id': None, 'forced': False, 'path': str(english)},
        {'code2': 'ja', 'embedded_track_id': None, 'forced': False, 'path': str(japanese)},
    ]
    modules = {
        'app.database': SimpleNamespace(get_subtitles=lambda **kwargs: existing),
        'languages.get_languages': SimpleNamespace(
            alpha2_from_language=lambda name: {'Japanese': 'ja'}.get(name)),
        'subzero.language': SimpleNamespace(Language=lambda code: code),
        'subliminal_patch.core': SimpleNamespace(get_subtitle_path=lambda *args, **kwargs: str(destination)),
        'utilities.helper': SimpleNamespace(get_target_folder=lambda path: None),
        'subtitles.tools.translate.main': SimpleNamespace(
            translate_subtitles_file=lambda **kwargs: queued.append(kwargs)),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    function = processing_function('_queue_missing_chinese_translation',
                                   {'settings': settings, 'logging': logging, 'os': os,
                                    'is_llm_subtitle': lambda path: '.llm.' in path,
                                    'mark_as_llm_subtitle': lambda path, video: path})
    assert function('video.mp4', None, None, False, 'series', metadata)
    assert queued[0]['source_srt_file'] == str(japanese)
    assert queued[0]['from_lang'] == 'ja'


def test_embedded_subtitle_extraction_uses_selected_track_and_cache(tmp_path, monkeypatch):
    source = ROOT / 'bazarr/subtitles/embedded_translation.py'
    spec = importlib.util.spec_from_file_location('embedded_translation_test', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    video = tmp_path / 'episode.mkv'
    video.write_bytes(b'video')
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).write_text(
            '1\n00:00:01,000 --> 00:00:02,000\nEmbedded English subtitle\n', encoding='utf-8')

    monkeypatch.setattr(module.subprocess, 'run', run)
    first = module.extract_embedded_subtitle(video, 4, tmp_path / 'cache', lambda name: name, language='ja')
    second = module.extract_embedded_subtitle(video, 4, tmp_path / 'cache', lambda name: name, language='ja')
    assert first == second
    assert first.endswith('.ja.srt')
    assert len(commands) == 1
    assert commands[0][commands[0].index('-map') + 1] == '0:4'


def test_embedded_ass_extraction_filters_karaoke_vectors_and_animated_signs(tmp_path, monkeypatch):
    source = ROOT / 'bazarr/subtitles/embedded_translation.py'
    spec = importlib.util.spec_from_file_location('embedded_translation_ass_test', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    video = tmp_path / 'anime.mkv'
    video.write_bytes(b'video')
    commands = []

    ass_file = pysubs2.SSAFile()
    # 25 frame-by-frame animated sign frames with custom style name
    for frame in range(25):
        ass_file.append(pysubs2.SSAEvent(
            start=1000 + frame * 42, end=1042 + frame * 42, style='devilsword',
            text=r'{\pos(320,120)}Devil Sword'))
    # OP karaoke + vector drawing + Signs styles
    for frame in range(5):
        ass_file.append(pysubs2.SSAEvent(
            start=2000 + frame * 50, end=2050 + frame * 50, style='OP-Rom', text=r'{\an8}ko'))
    ass_file.append(pysubs2.SSAEvent(
        start=3000, end=4000, style='Dagashi EDRO', text=r'{\p1}m 0 0 l 1.5 0 1.5 150 0 150'))
    ass_file.append(pysubs2.SSAEvent(
        start=4000, end=5000, style='Signs', text=r'{\an5}{\b1}Shikada Sweet Shop{\b0}'))
    # Actual dialogue cues (including consecutive duplicate that should merge)
    for idx in range(12):
        ass_file.append(pysubs2.SSAEvent(
            start=10000 + idx * 2000, end=11500 + idx * 2000, style='Default',
            text=r'{\i1}Dialogue line %d{\i0}' % idx))
    ass_file.append(pysubs2.SSAEvent(start=40000, end=40500, style='Default-Alt', text='Repeated'))
    ass_file.append(pysubs2.SSAEvent(start=40550, end=41200, style='Default-Alt', text='Repeated'))

    def run(command, **kwargs):
        commands.append(command)
        ass_file.save(command[-1], format_='ass', encoding='utf-8')

    monkeypatch.setattr(module.subprocess, 'run', run)
    extracted = module.extract_embedded_subtitle(
        video, 3, tmp_path / 'cache', lambda name: name, language='en', codec='ass')
    assert len(commands) == 1
    assert commands[0][commands[0].index('-f') + 1] == 'ass'
    cleaned = pysubs2.load(extracted, encoding='utf-8')
    texts = [cue.text for cue in cleaned]
    assert len(texts) == 13
    assert texts[0] == 'Dialogue line 0'
    assert texts[-1] == 'Repeated'
    assert cleaned[-1].start == 40000 and cleaned[-1].end == 41200
    assert not any('Devil Sword' in t or 'Shikada' in t or 'm 0 0' in t or t == 'ko' for t in texts)


def test_extract_numbered_recovers_partial_valid_lines_on_duplicate_and_bare_numbers():
    ns = load_translation_namespace(translator_settings())
    parse = ns['_extract_numbered']
    # Keeps non-duplicate requested lines when allow_partial=True
    assert parse('[20] 第一句\n[21] 重复A\n[21] 重复B\n[22] 第三句',
                 [20, 21, 22], allow_partial=True) == {20: '第一句', 22: '第三句'}
    # Accepts bare space-separated numbers when model drops brackets
    assert parse('200 第一句\n201 第二句', [200, 201], allow_partial=True) == {
        200: '第一句', 201: '第二句'}
    # Single-cue retry joins duplicated lines for the sole target instead of failing
    service = make_service(ns, 'source.srt', 'translated.srt')
    ns['requests'] = SimpleNamespace(post=lambda *a, **k: SimpleNamespace(
        raise_for_status=lambda: None,
        json=lambda: {'choices': [{'finish_reason': 'stop', 'message': {
            'content': '[21] 第一半\n[21] 第二半'}}]}))
    assert service._request([{'index': 21, 'content': 'Split line'}],
                            [{'index': 21, 'content': 'Split line'}], '') == {21: '第一半 第二半'}


def test_local_simplified_to_traditional_conversion_preserves_srt(tmp_path, monkeypatch):
    source = ROOT / 'bazarr/subtitles/tools/translate/traditional.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    namespace = {'os': os, 'Path': Path}
    exec(compile(tree, str(source), 'exec'), namespace)

    class FakeOpenCC:
        def __init__(self, config):
            assert config == 's2twp'

        @staticmethod
        def convert(text):
            return text.replace('简体字幕', '繁體字幕')

    monkeypatch.setitem(sys.modules, 'opencc', SimpleNamespace(OpenCC=FakeOpenCC))
    source_file = tmp_path / 'episode.zh.srt'
    destination = tmp_path / 'episode.zh-TW.srt'
    content = '1\n00:00:01,000 --> 00:00:02,000\nEnglish\\N简体字幕\n'
    source_file.write_text(content, encoding='utf-8')
    assert namespace['convert_simplified_file'](source_file, destination) == str(destination)
    assert destination.read_text(encoding='utf-8') == content.replace('简体字幕', '繁體字幕')
    assert not list(tmp_path.glob('*.tmp'))


def test_styled_ass_cultural_notes_adds_top_note_style_dedups_and_clamps_timing(tmp_path):
    settings = translator_settings(openai_styled_ass=True, openai_cultural_notes=True)
    namespace = load_translation_namespace(settings)
    source, destination = tmp_path / 'source.srt', tmp_path / 'episode.llm.zh.ass'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text="Well, Fudge 'Em!"))
    subtitles.append(pysubs2.SSAEvent(start=2600, end=3800, text='Try Go Fudge Yourself.'))
    subtitles.append(pysubs2.SSAEvent(start=3900, end=5200, text='What are we, the Goonies?'))
    subtitles.save(source, format_='srt', encoding='utf-8')

    captured_requests = []

    class FakeResponse:
        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {
                'choices': [{
                    'message': {
                        'content': '```json\n' + json.dumps([
                            {'index': 0, 'term': "Fudge 'Em", 'note': "注：谐音粗口 fuck 'em（去他的）。"},
                            {'index': 1, 'term': 'Go Fudge Yourself', 'note': '谐音粗口 go fuck yourself'},
                            {'index': 2, 'term': 'nonexistent', 'note': '不应通过落点校验'},
                            {'index': 2, 'term': 'the Goonies', 'note': '〔注〕指1985年冒险电影《七宝奇谋》'},
                        ], ensure_ascii=False) + '\n```'
                    }
                }]
            }

    def fake_post(url, **kwargs):
        captured_requests.append((url, kwargs))
        return FakeResponse()

    namespace['requests'] = SimpleNamespace(post=fake_post, RequestException=Exception)
    service = make_service(namespace, source, destination)
    service._translate_batch = lambda targets, context, description: {
        0: '那就去他的吧',
        1: '尝尝滚蛋曲奇',
        2: '我们算什么 七宝奇谋吗',
    }

    assert service.translate(job_id=1) == str(destination)
    assert len(captured_requests) == 1
    assert 'Criminal Minds season 1' in captured_requests[0][1]['json']['messages'][1]['content']

    result = pysubs2.load(destination, encoding='utf-8')
    assert 'Note' in result.styles
    note_style = result.styles['Note']
    assert note_style.alignment == pysubs2.Alignment.TOP_CENTER
    assert note_style.fontsize == 46
    assert note_style.primarycolor == pysubs2.Color(230, 244, 255)
    assert note_style.bold is True
    assert note_style.outline == 3
    assert note_style.shadow == 2
    assert note_style.marginv == 30

    note_events = [cue for cue in result if cue.style == 'Note']
    assert len(note_events) == 2
    assert note_events[0].layer == 5
    assert note_events[0].text == "〔注〕谐音粗口 fuck 'em（去他的）"
    assert note_events[0].start == 1000
    assert note_events[0].end == 3800  # clamped to next note start (3900) - 100ms
    assert note_events[1].layer == 5
    assert note_events[1].text == '〔注〕指1985年冒险电影《七宝奇谋》'
    assert note_events[1].start == 3900
    assert note_events[1].end == 7400  # extended to min 3500ms duration


def test_cultural_notes_failures_degrade_gracefully_without_failing_translation(tmp_path):
    settings = translator_settings(openai_styled_ass=True, openai_cultural_notes=True)
    namespace = load_translation_namespace(settings)
    source, destination = tmp_path / 'source.srt', tmp_path / 'episode.llm.zh.ass'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text='Hello there'))
    subtitles.save(source, format_='srt', encoding='utf-8')

    def failing_post(url, **kwargs):
        raise RuntimeError('note endpoint down')

    namespace['requests'] = SimpleNamespace(post=failing_post, RequestException=RuntimeError)
    service = make_service(namespace, source, destination)
    service._translate_batch = lambda targets, context, description: {0: '你好'}

    assert service.translate(job_id=1) == str(destination)
    result = pysubs2.load(destination, encoding='utf-8')
    assert 'Note' not in result.styles
    assert [(cue.style, cue.text) for cue in result] == [('Original', 'Hello there'), ('Target', '你好')]


def test_cultural_notes_skipped_for_srt_or_disabled_or_non_chinese(tmp_path):
    for overrides, to_lang in [
        ({'openai_styled_ass': False, 'openai_cultural_notes': True}, 'zho'),
        ({'openai_styled_ass': True, 'openai_cultural_notes': False}, 'zho'),
        ({'openai_styled_ass': True, 'openai_cultural_notes': True}, 'fra'),
    ]:
        settings = translator_settings(**overrides)
        namespace = load_translation_namespace(settings)
        source = tmp_path / f'source_{to_lang}_{overrides["openai_styled_ass"]}.srt'
        dest = tmp_path / f'dest_{to_lang}_{overrides["openai_styled_ass"]}.ass'
        subtitles = pysubs2.SSAFile()
        subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text='Hello'))
        subtitles.save(source, format_='srt', encoding='utf-8')

        called = []
        namespace['requests'] = SimpleNamespace(
            post=lambda *args, **kwargs: called.append(args),
            RequestException=Exception,
        )
        service = namespace['OpenAICompatibleTranslatorService'](
            source_srt_file=str(source), dest_srt_file=str(dest), to_lang=to_lang,
            media_type='episode', sonarr_series_id=1, sonarr_episode_id=22, radarr_id=None,
            forced=False, hi=False, video_path='video.mp4', from_lang='en', orig_to_lang=to_lang)
        service._translate_batch = lambda targets, context, description: {0: '译文'}
        service.translate(job_id=1)
        assert called == []


def test_upgrade_and_download_never_target_or_delete_llm_subtitles():
    repo_root = Path(__file__).resolve().parents[2]
    download_source = (repo_root / 'bazarr' / 'subtitles' / 'download.py').read_text(encoding='utf-8')
    upgrade_source = (repo_root / 'bazarr' / 'subtitles' / 'upgrade.py').read_text(encoding='utf-8')
    assert 'not is_llm_subtitle(' in download_source
    assert 'is_llm_subtitle(subtitle_to_upgrade.subtitles_path)' in upgrade_source
    assert "is_llm_subtitle(item['subtitles_path'])" in upgrade_source
    assert upgrade_source.count('is_llm_subtitle(subtitle_to_upgrade.subtitles_path)') == 2
    assert upgrade_source.count("is_llm_subtitle(item['subtitles_path'])") == 2


def test_normalize_translation_strips_leaked_html_xml_and_cdata_tags():
    namespace = load_translation_namespace(translator_settings())
    normalize = namespace['normalize_translation']
    clean_note = namespace['OpenAICompatibleTranslatorService']._clean_cultural_note

    assert normalize('等一下</code>', 'zho') == '等一下'
    assert normalize('你来试试]]></thought>', 'zho') == '你来试试'
    assert normalize('就是说啊 我来教你游泳]]></ch_punc>', 'zho') == '就是说啊 我来教你游泳'
    assert normalize('给我适可而止点</blockquote>', 'zho') == '给我适可而止点'
    assert normalize('还有转投 <i>Jets</i> 的 Steve Atwater', 'zho') == '还有转投 Jets 的 Steve Atwater'
    assert normalize('希望你在“关系号”上<b>趣味盎然。', 'zho') == '希望你在“关系号”上趣味盎然'
    assert normalize('<thought>internal</thought>第一行<br>第二行</code>', 'zho') == '第一行<br>第二行'
    assert normalize('<sighs> 太解脱了', 'zho') == '<sighs> 太解脱了'
    assert clean_note('注：双关梗</code></thought>') == '〔注〕双关梗'


def test_markup_only_translation_triggers_recovery(tmp_path):
    namespace = load_translation_namespace(translator_settings())
    source = tmp_path / 'source.srt'
    destination = tmp_path / 'dest.ass'
    subtitles = pysubs2.SSAFile()
    subtitles.append(pysubs2.SSAEvent(start=1000, end=2500, text='Now, wait a minute.'))
    subtitles.save(source, format_='srt', encoding='utf-8')

    responses = iter(['[0] </code>', '[0] 等一下'])

    def fake_post(url, **kwargs):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {'choices': [{'message': {'content': next(responses)}, 'finish_reason': 'stop'}]},
        )

    namespace['requests'] = SimpleNamespace(post=fake_post, RequestException=Exception)
    service = make_service(namespace, source, destination)
    assert service._translate_batch([{'index': 0, 'content': 'Now, wait a minute.'}],
                                    [{'index': 0, 'content': 'Now, wait a minute.'}], '') == {0: '等一下'}


