# coding=utf-8

"""Context-aware subtitle translation for OpenAI-compatible chat APIs."""

import json
import logging
import os
import re
import time
import unicodedata

import pysubs2
import requests
from charset_normalizer import detect

from app.config import settings
from app.jobs_queue import jobs_queue
from languages.get_languages import language_from_alpha2, language_from_alpha3
from sonarr.history import history_log
from radarr.history import history_log_movie
from ..openai_profiles import get_active_openai_profile
from ..core.translator_utils import add_translator_info, create_process_result, get_description


logger = logging.getLogger(__name__)
OMIT_HI_CUE = '__OMIT_HI_CUE__'


def strip_spurious_markup(text):
    """Strip leaked HTML/XML/CDATA/reasoning tags while keeping literal <br> markers."""
    value = str(text or '')
    value = re.sub(
        r'<(?:thought|think|reasoning|analysis)\b[^>]*>.*?</(?:thought|think|reasoning|analysis)\s*>',
        '',
        value,
        flags=re.I | re.S,
    )
    value = re.sub(r'<!\[CDATA\[|\]\]>', '', value)
    value = re.sub(r'</[a-zA-Z][a-zA-Z0-9_:-]*\s*>', '', value)
    value = re.sub(
        r'<(?:i|b|u|s|em|strong|code|pre|blockquote|p|div|span|font|small|big|sub|sup|mark|del|ins|a|'
        r'h[1-6]|li|ul|ol|hr|thought|think|reasoning|analysis|output|response|answer|result|'
        r'translation|subtitle|cue|line|text|ch_punc)(?:\s+[^<>]*)?/?>',
        '',
        value,
        flags=re.I,
    )
    return value

class TranslationConstraintError(ValueError):
    def __init__(self, message, partial_result, invalid_ids, displaced_ids=()):
        super().__init__(message)
        self.partial_result = partial_result
        self.invalid_ids = set(invalid_ids)
        self.displaced_ids = set(displaced_ids)


def _plain(text):
    return re.sub(r'\s+', ' ', text.replace(r'\N', ' ').replace('\n', ' ')).strip()


def normalize_translation(text, to_lang=None):
    """Normalize speaker markers and apply the requested target punctuation policy."""
    text = strip_spurious_markup(text)
    text = re.sub(r'(^|\s)[—–-]\s*(?=\S)', r'\1-', text)
    text = re.sub(r'\s*<br\s*/?>\s*', '<br>', text, flags=re.I)
    if to_lang in {'zho', 'zht'}:
        text = re.sub(r'\.{3,}', '…', text)
        text = re.sub(r'[，。]', ' ', text)
        text = re.sub(r'(?<!\d),(?!\d)', ' ', text)
        text = re.sub(r'(?<![A-Za-z0-9])\.(?![A-Za-z0-9])', ' ', text)
        text = re.sub(r'[？！!?]+(?=\s+-|<br>|$)', '', text)
    text = re.sub(r'[ \t]+', ' ', text).strip()
    if to_lang in {'zho', 'zht'}:
        text = re.sub(r'\s+([？！!?：:；;、”’》）】])', r'\1', text)
        text = re.sub(r'([“‘《（【])\s+', r'\1', text)
    return text


def _speaker_marker_count(text):
    return len(re.findall(r'(^|\s)-(?=\S)', _plain(text)))


def _is_dual_speaker(text):
    return _speaker_marker_count(text) >= 2


def load_subtitles_with_encoding(path):
    try:
        return pysubs2.load(path, encoding='utf-8')
    except UnicodeDecodeError:
        with open(path, 'rb') as source:
            raw = source.read()
        encoding = (detect(raw) or {}).get('encoding')
        if not encoding:
            raise
        logger.info('BAZARR detected %s encoding for translation source %s', encoding, path)
        return pysubs2.load(path, encoding=encoding)


def _display_width(text):
    return sum(2 if unicodedata.east_asian_width(char) in {'F', 'W'} else 1 for char in text)


def _word_char(char):
    return char.isalnum() and unicodedata.east_asian_width(char) not in {'F', 'W'}


def wrap_translation(text, width=48):
    """Use a model break or wrap at a word or punctuation boundary."""
    marked_parts = re.split(r'\s*<br\s*/?>\s*', text, flags=re.I)
    text = marked_parts[0]
    for part in marked_parts[1:]:
        if (text and part and
                (_word_char(text[-1]) or text[-1] in ',.;:!?') and
                (_word_char(part[0]) or part[0] in '¿¡“‘"')):
            text += ' '
        text += part
    text = _plain(text)
    if _display_width(text) <= width:
        return text
    if len(marked_parts) == 2:
        marked_lines = [_plain(part) for part in marked_parts]
        if all(marked_lines) and all(_display_width(line) <= width + 12 for line in marked_lines):
            return r'\N'.join(marked_lines)
    no_start = '，。！？；：、”’》）】,.;:!?'
    no_end = '“‘《（【'
    lines = []
    start = 0
    while _display_width(text[start:]) > width:
        limit = start + 1
        while limit < len(text) and _display_width(text[start:limit + 1]) <= width:
            limit += 1
        candidates = [index for index in range(start + 1, limit + 1)
                      if index < len(text) and
                      (text[index - 1].isspace() or text[index - 1] in '，。！？；：、,.;:!?')
                      and text[index] not in no_start]
        end = candidates[-1] if candidates else limit
        if end < len(text) and _word_char(text[end - 1]) and _word_char(text[end]):
            word_start = end
            while word_start > start and _word_char(text[word_start - 1]):
                word_start -= 1
            if word_start > start:
                end = word_start
            else:
                while end < len(text) and _word_char(text[end]):
                    end += 1
        while end > start + 1 and text[end - 1] in no_end:
            end -= 1
        lines.append(text[start:end].strip())
        start = end
    lines.append(text[start:].strip())
    return r'\N'.join(lines)


def _ass_color(value, fallback):
    """Convert a web color to the RGBA value expected by pysubs2."""
    match = re.fullmatch(r'#?([0-9a-fA-F]{6})', str(value).strip())
    color = match.group(1) if match else fallback.lstrip('#')
    return pysubs2.Color(*(int(color[index:index + 2], 16) for index in (0, 2, 4)))


def _ass_style(prefix, default_font, default_color, margin):
    outline_color = getattr(settings.translator, prefix + '_outline_color')
    return pysubs2.SSAStyle(
        fontname=str(getattr(settings.translator, prefix + '_font_name')).strip() or default_font,
        fontsize=int(getattr(settings.translator, prefix + '_font_size')),
        primarycolor=_ass_color(getattr(settings.translator, prefix + '_primary_color'), default_color),
        outlinecolor=_ass_color(outline_color, '#000000'),
        backcolor=_ass_color(outline_color, '#000000'),
        bold=bool(getattr(settings.translator, prefix + '_bold')),
        outline=int(getattr(settings.translator, prefix + '_outline')),
        shadow=int(getattr(settings.translator, prefix + '_shadow')),
        alignment=pysubs2.Alignment.BOTTOM_CENTER,
        marginl=40,
        marginr=40,
        marginv=margin,
    )


def _ass_note_style():
    fallback_font = (
        str(getattr(settings.translator, 'openai_ass_chinese_font_name', '')).strip()
        or 'Noto Sans CJK SC'
    )
    fontname = str(getattr(settings.translator, 'openai_ass_note_font_name', '')).strip() or fallback_font
    fontsize = int(getattr(settings.translator, 'openai_ass_note_font_size', 46))
    primary = getattr(settings.translator, 'openai_ass_note_primary_color', '#E6F4FF')
    outline_color = getattr(settings.translator, 'openai_ass_note_outline_color', '#000000')
    bold = bool(getattr(settings.translator, 'openai_ass_note_bold', True))
    outline = int(getattr(settings.translator, 'openai_ass_note_outline', 3))
    shadow = int(getattr(settings.translator, 'openai_ass_note_shadow', 2))
    margin_v = int(getattr(settings.translator, 'openai_ass_note_margin_v', 30))
    return pysubs2.SSAStyle(
        fontname=fontname,
        fontsize=fontsize,
        primarycolor=_ass_color(primary, '#E6F4FF'),
        outlinecolor=_ass_color(outline_color, '#000000'),
        backcolor=_ass_color(outline_color, '#000000'),
        bold=bold,
        outline=outline,
        shadow=shadow,
        alignment=pysubs2.Alignment.TOP_CENTER,
        marginl=60,
        marginr=60,
        marginv=margin_v,
    )


def apply_ass_style(subtitles, bilingual=False, cultural_notes=None):
    subtitles.info['PlayResX'] = '1920'
    subtitles.info['PlayResY'] = '1080'
    subtitles.info['ScaledBorderAndShadow'] = 'yes'
    subtitles.info['Collisions'] = 'Reverse'
    margin = int(settings.translator.openai_ass_bilingual_margin_v)
    subtitles.styles['Target'] = _ass_style(
        'openai_ass_chinese', 'Noto Sans CJK SC', '#FFFF80', margin)
    subtitles.styles['Original'] = _ass_style(
        'openai_ass_original', 'Arial', '#FFFFFF', margin)

    if not bilingual:
        for cue in subtitles:
            cue.style = 'Target'
    else:
        events = []
        for cue in subtitles:
            original, separator, target_text = cue.text.partition(r'\N')
            if not separator:
                cue.style = 'Target'
                events.append(cue)
                continue
            original_cue = cue.copy()
            original_cue.text = original
            original_cue.style = 'Original'
            cue.text = target_text
            cue.style = 'Target'
            events.extend((original_cue, cue))
        subtitles.events = events

    if cultural_notes:
        note_style = _ass_note_style()
        subtitles.styles['Note'] = note_style
        note_wrap_width = max(36, min(64, int(1380 // max(18, note_style.fontsize)) * 2))
        sorted_notes = sorted(cultural_notes, key=lambda item: item[0])
        for pos, (start, end, note_text) in enumerate(sorted_notes):
            note_end = max(end, start + 3500)
            if pos + 1 < len(sorted_notes):
                next_start = sorted_notes[pos + 1][0]
                if note_end > next_start - 100:
                    note_end = next_start - 100 if next_start > start + 500 else max(end, start + 500)
            if note_end <= start:
                note_end = start + 500
            subtitles.events.append(pysubs2.SSAEvent(
                layer=5,
                start=start,
                end=note_end,
                style='Note',
                text=wrap_translation(note_text, width=note_wrap_width),
            ))
    return subtitles


def _extract_numbered(content, target_ids, allow_partial=False, context_ids=()):
    content = content.strip()
    if content.startswith('```'):
        content = re.sub(r'^```(?:text)?\s*|\s*```$', '', content, flags=re.I | re.S)
    requested = set(target_ids)
    items = []
    seen = set()
    duplicates = set()
    lines = content.splitlines()
    for line in lines:
        match = re.match(r'^\s*(?:\[(\d+)]|(\d+)[.)、])\s*(.+?)\s*$', line)
        if not match:
            continue
        index = int(match.group(1) or match.group(2))
        translation = match.group(3).strip()
        if not translation:
            raise ValueError('Model returned invalid or duplicate subtitle indices')
        if index in seen:
            duplicates.add(index)
            continue
        seen.add(index)
        items.append((index, translation))
    if not items:
        for line in lines:
            match = re.match(r'^\s*(\d+)\s+(.+?)\s*$', line)
            if not match:
                continue
            index = int(match.group(1))
            translation = match.group(2).strip()
            if index not in requested or not translation:
                continue
            if index in seen:
                duplicates.add(index)
                continue
            seen.add(index)
            items.append((index, translation))
    if duplicates:
        allowed_extras = set(context_ids) - requested
        valid_unique = {
            index: text for index, text in items
            if index in requested and index not in duplicates
        }
        if allow_partial and valid_unique and (seen - requested) <= allowed_extras:
            return valid_unique
        raise ValueError('Model returned invalid or duplicate subtitle indices')
    indices = [item[0] for item in items]
    if set(indices) == requested and len(indices) == len(target_ids):
        return dict(items)
    # A model may translate context despite being instructed not to. Keep only
    # exact requested IDs when every extra ID belongs to the supplied context.
    # Never infer relative numbering from this mixed response.
    extras = seen - requested
    if extras and extras <= (set(context_ids) - requested) and seen & requested:
        selected = {index: text for index, text in items if index in requested}
        if allow_partial or set(selected) == requested:
            return selected
    relative = list(range(len(target_ids)))
    one_based = list(range(1, len(target_ids) + 1))
    shifted = [index + 1 for index in target_ids]
    if len(items) == len(target_ids) and indices in (relative, one_based, shifted):
        return {target: item[1] for target, item in zip(target_ids, items)}
    # Only exact absolute IDs can be retained from incomplete output. Partial
    # relative numbering cannot be mapped safely when an intermediate cue is missing.
    if allow_partial and seen <= requested:
        return dict(items)
    missing = sorted(requested - seen)
    unexpected = sorted(seen - requested)
    raise ValueError('Model did not return every requested subtitle index '
                     '(missing=%s, unexpected=%s)' % (missing, unexpected))


def _numbered(items, include_translation=False, numbered=True):
    lines = []
    for item in items:
        line = '[%d] %s' % (item['index'], item['content']) if numbered else 'Source: ' + item['content']
        if include_translation and item.get('translation'):
            line += ' => ' + item['translation']
        lines.append(line)
    return '\n'.join(lines) or '(none)'


class OpenAICompatibleTranslatorService:

    def __init__(self, source_srt_file, dest_srt_file, to_lang, media_type, sonarr_series_id,
                 sonarr_episode_id, radarr_id, forced, hi, video_path, from_lang, orig_to_lang, **kwargs):
        self.source_srt_file = source_srt_file
        self.dest_srt_file = dest_srt_file
        self.to_lang = to_lang
        self.media_type = media_type
        self.sonarr_series_id = sonarr_series_id
        self.sonarr_episode_id = sonarr_episode_id
        self.radarr_id = radarr_id
        self.forced = forced
        self.hi = hi
        self.video_path = video_path
        self.from_lang = from_lang
        self.orig_to_lang = orig_to_lang
        self.remove_hearing_impaired = bool(kwargs.get('remove_hearing_impaired', False))

    @staticmethod
    def _endpoint(base_url):
        base_url = base_url.rstrip('/')
        return base_url if base_url.endswith('/chat/completions') else base_url + '/chat/completions'

    def _check_cue_alignment(self, targets, context, translations):
        url = os.environ.get('BAZARR_CUE_GUARD_URL', '').strip()
        if not url or str(self.from_lang).lower() not in {'en', 'eng'} or self.to_lang not in {'zho', 'zht'}:
            return set()
        from ..cue_guard import find_displaced_cues
        return find_displaced_cues(url, targets, context, translations)

    def _request(self, targets, context, description):
        profile = get_active_openai_profile()
        source_language = language_from_alpha2(self.from_lang) or self.from_lang
        target_language = language_from_alpha3(self.to_lang) or self.to_lang
        if str(self.from_lang).lower() in {'en', 'eng'}:
            name_instruction = (
                '3. Translate well-known historical figures, real-world public figures '
                '(such as politicians, celebrities, scientists, artists, and athletes), '
                'and characters from history, mythology, religion, or classical literature/epics '
                '(including major and supporting figures like Zeus, Athena, Odysseus, Agamemnon, '
                'Telemachus, or Achilles) into their standard established target-language names, '
                'even when they appear as characters in this show or movie. '
                'Also translate all place names, cities, kingdoms, and landmarks into the target language. '
                'Keep only ordinary fictional or original character names specific to a modern or original '
                'show/movie in their recognizable original Latin spelling; do not translate or transliterate them. '
                'Keep each character name consistent throughout without mixing translated and original forms. '
                'Translate descriptive role labels and occupations into the target language. '
                'Translate all surrounding dialogue; preserving a character name does not mean '
                'copying the whole sentence unchanged.'
            )
        else:
            name_instruction = (
                '3. Keep character names and speaker labels consistent without mixing forms; '
                'translate well-known historical figures, real-world public figures, and characters from '
                'history, mythology, religion, or classical literature/epics into their standard established '
                'target-language names, and translate place names into the target language. '
                'Keep ordinary original in-story character names in their established '
                'target-language form or recognizable source spelling.'
            )
        if self.to_lang in {'zho', 'zht'}:
            punctuation_instruction = (
                '10. For Chinese subtitles, replace commas and periods with one space '
                '(but preserve decimal points and abbreviations); omit question marks and '
                'exclamation marks at the end of each utterance. Keep meaningful internal '
                'punctuation, quotes and ellipses. Prefer display lines of at most 48 columns '
                '(wide characters count as two). Use one literal <br> only at a natural '
                'clause or word boundary when a break is necessary.'
            )
        else:
            punctuation_instruction = (
                '10. Keep punctuation appropriate for the target language. Prefer display '
                'lines of at most 48 columns (wide characters count as two). Use one literal '
                '<br> only at a natural clause or word boundary when a break is necessary.'
            )
        hi_instruction = (
            '13. Remove hearing-impaired descriptions (sound effects, music-playing labels, '
            'laughter, speaker or action labels), including when mixed with speech or lyrics. '
            'Keep and translate sung lyrics as content, even when they have music-note markers; '
            'preserve all spoken dialogue and sung words. If a requested cue contains neither '
            'speech nor lyrics, return exactly '
            '__OMIT_HI_CUE__ after its [number]; never omit or renumber an index.\n'
        ) if self.remove_hearing_impaired else ''
        target_ids = [item['index'] for item in targets]
        target_set = set(target_ids)
        surrounding = [item for item in context if item['index'] not in target_set]
        prompt = (
                'Translate the following audiovisual subtitles from %s into natural %s.\n\n'
                'Translate each numbered cue independently. Use adjacent cues only to understand '
                'pronouns, fragments, tone, jokes and terminology.\n\n'
                'Requirements:\n'
                '1. Write concise, idiomatic dialogue suitable for streaming subtitles.\n'
                '2. Preserve meaning, emotional intensity, speaker changes and technical terms.\n'
                '%s\n'
                '4. Correct malformed wording only when adjacent dialogue strongly supports it; otherwise preserve ambiguity.\n'
                '5. Never add unstated specifications, directions, relationships, actions or plot facts.\n'
                '6. Keep each phrase under its own number, even if it is only half a sentence. '
                'Never split one cue across numbers or move its meaning to a neighboring cue.\n'
                '7. Preserve interruptions, hesitation and unfinished sentences.\n'
                '8. Keep both speakers when two share a cue; prefix each utterance with an ASCII hyphen.\n'
                '9. Preserve wordplay, catchphrases and cultural references in the target language.\n'
                '%s\n'
                '11. Return every requested [number] exactly once on one physical line; '
                '<br> is the only allowed line-break marker.\n'
                '12. Output plain numbered translations only, without Markdown, HTML/XML tags '
                '(other than <br>), explanations or source text.\n\n'
                '%s\n'
                'Media context:\n%s\n\n'
                'Surrounding context (understand only; never output these cues):\n%s\n\n'
                'Return ONLY these requested indices: %s\n'
                'Subtitles to translate:\n%s'
            ) % (source_language, target_language, name_instruction, punctuation_instruction,
                 hi_instruction,
                 description or '(none)', _numbered(surrounding, include_translation=True, numbered=False),
                 ', '.join(str(index) for index in target_ids),
                 _numbered(targets))
        payload = {
            'model': profile['model'],
            'temperature': 0.2 if getattr(self, '_echo_retry_round', False) else 0,
            # Bound verbose/reasoning-capable local models while leaving enough room per cue.
            'max_tokens': max(512, min(8192, len(targets) * 128)),
            'messages': [{'role': 'user', 'content': prompt}],
        }
        headers = {'Content-Type': 'application/json'}
        api_key = profile['api_key']
        if api_key:
            headers['Authorization'] = 'Bearer ' + api_key
        response = requests.post(self._endpoint(profile['base_url']), json=payload,
                                 headers=headers, timeout=int(settings.translator.openai_timeout))
        response.raise_for_status()
        body = response.json()
        choice = body['choices'][0]
        raw_content = choice['message']['content']
        try:
            result = _extract_numbered(raw_content, target_ids, allow_partial=True,
                                       context_ids=[item['index'] for item in surrounding])
        except ValueError:
            if len(target_ids) != 1:
                raise
            only_id = target_ids[0]
            parts = []
            for line in str(raw_content or '').splitlines():
                match = re.match(r'^\s*(?:\[%d]|%d[.)、\s])\s*(.+?)\s*$' % (only_id, only_id), line)
                if match and match.group(1).strip():
                    parts.append(match.group(1).strip())
            if not parts:
                raise
            result = {only_id: ' '.join(parts)}
        missing_ids = target_set - set(result)
        invalid_ids = set(missing_ids)
        for target in targets:
            index = target['index']
            if index not in result:
                continue
            if self.remove_hearing_impaired and result[index] == OMIT_HI_CUE:
                continue
            result[index] = normalize_translation(result[index], self.to_lang)
            if not result[index] or not _plain(result[index].replace('<br>', ' ')):
                invalid_ids.add(index)
                continue
            if (_is_dual_speaker(target['content']) and
                    (_speaker_marker_count(result[index]) < 2 or
                     '<br' in result[index].lower())):
                invalid_ids.add(index)
        speaker_ids = invalid_ids - missing_ids
        echoed_ids = set()
        if self.to_lang in {'zho', 'zht'} and str(self.from_lang).lower() not in {'zh', 'zho', 'zht'}:
            candidate_echoes = {
                target['index']
                for target in targets
                if target['index'] in result and target['index'] not in invalid_ids
                and result[target['index']] != OMIT_HI_CUE
                and self._is_echoed_english_cue(target['content'], result[target['index']])
            }
            valid_count = sum(
                1 for target in targets
                if target['index'] in result and target['index'] not in invalid_ids
                and result[target['index']] != OMIT_HI_CUE
            )
            if len(candidate_echoes) >= 3 or (
                    candidate_echoes and len(candidate_echoes) == valid_count and valid_count >= 2):
                echoed_ids = candidate_echoes
                invalid_ids.update(echoed_ids)
            elif candidate_echoes and len(targets) == 1 and getattr(self, '_echo_retry_round', False):
                logger.warning(
                    'Accepting isolated single-cue echo-recovery translation for %s',
                    sorted(candidate_echoes))
        displaced_ids = self._check_cue_alignment(
            targets, context, {index: text for index, text in result.items() if index not in invalid_ids})
        if (displaced_ids and len(targets) == 1 and not invalid_ids and
                getattr(self, '_allow_isolated_single_cue', False)):
            logger.warning(
                'Accepting isolated single-cue recovery translation despite cue-guard suspect %s',
                sorted(displaced_ids))
            displaced_ids = set()
        invalid_ids.update(displaced_ids)
        if invalid_ids:
            partial_result = {index: text for index, text in result.items() if index not in invalid_ids}
            raise TranslationConstraintError(
                'Model cue verification failed: missing=%s, speaker_invalid=%s, echoed=%s, displaced=%s, '
                'finish_reason=%s, returned=%d/%d' % (
                    sorted(missing_ids), sorted(speaker_ids), sorted(echoed_ids), sorted(displaced_ids),
                    choice.get('finish_reason', 'unknown'), len(result), len(target_ids)),
                partial_result, invalid_ids, displaced_ids)
        return result

    @staticmethod
    def _is_echoed_english_cue(source_text, target_text):
        if re.search(r'[\u4e00-\u9fff]', target_text):
            return False
        word_pattern = r"(?<![A-Za-z0-9])[A-Za-z]+(?:'[A-Za-z]+)?(?![A-Za-z0-9])"
        src_words = re.findall(word_pattern, source_text.replace('’', "'").lower())
        tgt_words = re.findall(word_pattern, target_text.replace('’', "'").lower())
        if len(src_words) < 4 or len(tgt_words) < 4:
            return False
        src_set = set(src_words)
        if len(src_set) < 3:
            return False
        return (len(src_set & set(tgt_words)) / len(src_set)) >= 0.75

    def _translate_batch(self, targets, context, description):
        error = None
        translated = {}
        pending = list(targets)
        working_context = [dict(item) for item in context]
        suspect_alignment = False
        suspect_echo = False
        for attempt in range(3):
            # Each recovery round uses smaller requests, but retains the scene
            # context and all previously accepted translations.
            chunk_size = max(1, len(targets) // (2 ** attempt))
            if suspect_alignment:
                chunk_size = 8 if attempt == 1 else 1
            elif suspect_echo and attempt == 2 and len(pending) <= 4:
                chunk_size = 1
            for start in range(0, len(pending), chunk_size):
                chunk = pending[start:start + chunk_size]
                request_context = working_context
                if suspect_alignment:
                    nearby = {item['index'] + distance for item in chunk for distance in range(-4, 5)}
                    request_context = [item for item in working_context if item['index'] in nearby]
                try:
                    self._allow_isolated_single_cue = attempt >= 1 and len(chunk) == 1
                    self._echo_retry_round = attempt >= 1 and suspect_echo
                    translated.update(self._request(chunk, request_context, description))
                except TranslationConstraintError as exc:
                    error = exc
                    translated.update(exc.partial_result)
                    suspect_alignment |= bool(exc.displaced_ids)
                    if 'echoed=[' in str(exc) and 'echoed=[]' not in str(exc):
                        suspect_echo = True
                    logger.warning('Translation recovery round %d/3: %s', attempt + 1, exc)
                except (requests.RequestException, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                    error = exc
                    logger.warning('Translation request failed in round %d/3: %s',
                                   attempt + 1, type(exc).__name__)
                finally:
                    self._allow_isolated_single_cue = False
                    self._echo_retry_round = False
                for item in working_context:
                    if item['index'] in translated:
                        item['translation'] = translated[item['index']]
            pending = [item for item in targets if item['index'] not in translated]
            if not pending:
                return translated
            if attempt < 2:
                time.sleep(2 ** attempt)
        raise RuntimeError(f'OpenAI-compatible translation failed after 3 attempts: {error}') from error

    CULTURAL_NOTE_WINDOW_SIZE = 80
    CULTURAL_NOTE_MAX_PER_WINDOW = 5
    CULTURAL_NOTE_STOP_EN = {
        'the', 'and', 'for', 'with', 'this', 'that', 'from', 'your', 'you', 'are', 'was',
        'not', 'all', 'but', 'have', 'has', 'one', 'out', 'his', 'her', 'its', 'they',
        'them', 'who', 'what', 'when', 'where', 'why', 'how', 'can', 'will', 'just',
        'dont', 'really', 'give', 'into', 'about', 'like', 'very', 'more', 'some',
        'there', 'here', 'film', 'festival', 'movie', 'park', 'south', 'little', 'big',
    }

    @classmethod
    def _note_en_stems(cls, text):
        stems = set()
        for word in re.findall(r"[A-Za-z][A-Za-z']{2,}", str(text or '').lower()):
            word = word.strip("'")
            if word.endswith("'s"):
                word = word[:-2]
            if len(word) > 4 and word.endswith('s') and not word.endswith(('ss', 'us')):
                word = word[:-1]
            if len(word) >= 3 and word not in cls.CULTURAL_NOTE_STOP_EN:
                stems.add(word)
        return stems

    @staticmethod
    def _clean_cultural_note(raw_note):
        note = _plain(strip_spurious_markup(raw_note))
        note = re.sub(r'^[〔【\[（(]?\s*注\s*[〕】\]）):：]?\s*', '', note).strip()
        note = note.rstrip('。.')
        if not note or len(note) > 120:
            return ''
        return '〔注〕' + note

    @staticmethod
    def _parse_cultural_notes_response(content):
        text = str(content or '').strip()
        if text.startswith('```'):
            text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.I | re.S)
        match = re.search(r'\[.*\]', text, flags=re.S)
        if not match:
            return []
        try:
            parsed = json.loads(match.group(0))
        except (ValueError, TypeError):
            return []
        return parsed if isinstance(parsed, list) else []

    def _build_cultural_notes_messages(self, window_pairs, description, already_terms):
        chinese_variant = '繁體中文' if self.to_lang == 'zht' else '简体中文'
        system_prompt = (
            '你是一位资深影视字幕组校对兼注释编辑。你拿到一段已经翻译好的双语字幕，任务是'
            '只挑出真正值得在屏幕顶部加小字注释的语言梗与文化典故，帮助观众秒懂原意。\n\n'
            '【注释优先级（包含对白与 ♪ 歌词）】\n'
            '1. 最高优先 — 语言双关与俚语梗：\n'
            '   - 双关语 / 成人一语双关（看似正经的食物/物件名实则暗指身体部位或荤段子，直接点明兼指 A 与 B）\n'
            '   - 谐音梗 / 押韵听岔梗 / 委婉粗口谐音（用无害词谐音脏话，或对话中因读音相近导致的听错梗）\n'
            '   - 直译会丢失原意的地道俚语、习语、缩写梗\n'
            '2. 次优先 — 剧情关键的文化恶搞与典故：\n'
            '   - 明显致敬/恶搞的经典影视台词、现实品牌/机构/事件/地名讽刺（仅当理解该背景能直接看懂笑点时才注）\n\n'
            '【绝对不要加注释的情况】\n'
            '- 普通日常对话、直白粗口、角色普通口头禅/打招呼、单靠中文字幕就能看懂的笑话\n'
            '- 单纯提到名人/演员名字时，不要写“著名演员，代表作《XXX》”这类百科简介（除非台词在调侃特定梗）\n'
            '- 过于大众常识的词（如好莱坞、圣诞节、ICU）\n'
            '- 同一个梗/同一个词根在本段或前文已注过：连续多句使用同一谐音词根时，只在首次出现那句写一条总注，后续变体与后文呼应绝不重复注\n\n'
            '【防幻觉与质量铁律】\n'
            '- 严禁脑补与年代穿越：只解释客观确凿的词义或典故；禁止引用晚于本片首播/上映年份的电影、剧集或流行梗；不确定宁可不注。\n'
            '- 直白精炼：每条注释 12~30 个汉字，使用%s，一针见血点破双关两层意思或典故出处，不要带“注：”前缀。\n'
            '- 克制密度：每 80 句通常只需 0~3 条高价值注释；没有硬梗直接返回空数组 []。\n'
            '- 严格 JSON 输出：只输出 JSON 数组，每项含 index（整数）、term（取自原文的核心词组）、note（简明中文注释）。'
        ) % chinese_variant
        lines = '\n'.join(
            '[%d] SRC: %s | ZH: %s' % (item['index'], item['original'], item['translation'])
            for item in window_pairs
        )
        already_str = ', '.join(already_terms[-30:]) if already_terms else '(无)'
        user_prompt = (
            '影视信息：%s\n'
            '前文已注释过的词条（本段如再出现请勿重复注释）：%s\n\n'
            '请审阅以下 %d 条双语字幕，输出顶部注释 JSON 数组：\n\n%s'
        ) % (description or '(none)', already_str, len(window_pairs), lines)
        return [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ]

    def _filter_cultural_notes(self, raw_items, window_pairs, seen_stems, already_terms):
        by_index = {item['index']: pos for pos, item in enumerate(window_pairs)}
        kept = []
        used_indices = set()
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            index = item.get('index')
            if isinstance(index, bool) or not isinstance(index, int):
                continue
            if index not in by_index or index in used_indices:
                continue
            term = _plain(str(item.get('term') or ''))
            cleaned_note = self._clean_cultural_note(item.get('note'))
            if not cleaned_note:
                continue
            pos = by_index[index]
            term_stems = self._note_en_stems(term)
            if term_stems:
                ctx_slice = window_pairs[max(0, pos - 1):min(len(window_pairs), pos + 2)]
                ctx_stems = self._note_en_stems(' '.join(entry['original'] for entry in ctx_slice))
                if not (term_stems & ctx_stems):
                    continue
                if any(stem in seen_stems and len(stem) >= 4 for stem in term_stems):
                    continue
                seen_stems.update(term_stems)
            elif term:
                term_key = term.lower()
                if term_key in seen_stems:
                    continue
                seen_stems.add(term_key)
            if term:
                already_terms.append(term)
            used_indices.add(index)
            entry = window_pairs[pos]
            kept.append((entry['start'], entry['end'], cleaned_note))
            if len(kept) >= self.CULTURAL_NOTE_MAX_PER_WINDOW:
                break
        return kept

    def _request_cultural_notes(self, window_pairs, description, already_terms):
        profile = get_active_openai_profile()
        payload = {
            'model': profile['model'],
            'temperature': 0.1,
            'max_tokens': 1024,
            'messages': self._build_cultural_notes_messages(window_pairs, description, already_terms),
        }
        headers = {'Content-Type': 'application/json'}
        api_key = profile['api_key']
        if api_key:
            headers['Authorization'] = 'Bearer ' + api_key
        response = requests.post(self._endpoint(profile['base_url']), json=payload,
                                 headers=headers, timeout=int(settings.translator.openai_timeout))
        response.raise_for_status()
        body = response.json()
        content = body['choices'][0]['message']['content']
        return self._parse_cultural_notes_response(content)

    def _generate_cultural_notes(self, kept_pairs, description):
        notes = []
        seen_stems = set()
        already_terms = []
        window_size = self.CULTURAL_NOTE_WINDOW_SIZE
        for start in range(0, len(kept_pairs), window_size):
            window_pairs = kept_pairs[start:start + window_size]
            try:
                raw_items = self._request_cultural_notes(window_pairs, description, already_terms)
                notes.extend(self._filter_cultural_notes(raw_items, window_pairs, seen_stems, already_terms))
            except (requests.RequestException, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                logger.warning('Cultural notes pass skipped for window %d-%d: %s',
                               window_pairs[0]['index'], window_pairs[-1]['index'], type(exc).__name__)
        return notes

    def translate(self, job_id):
        profile = get_active_openai_profile()
        subtitles = load_subtitles_with_encoding(self.source_srt_file)
        subtitles.remove_miscellaneous_events()
        if not subtitles:
            raise ValueError('Subtitle file has no dialogue cues')
        batch_size = int(settings.translator.openai_batch_size)
        overlap = int(settings.translator.openai_context_lines)
        description = get_description('movies' if self.media_type == 'movie' else self.media_type,
                                      self.radarr_id, self.sonarr_series_id)
        jobs_queue.update_job_progress(job_id=job_id, progress_max=len(subtitles),
                                       progress_message=self.source_srt_file)
        originals = [_plain(cue.text) for cue in subtitles]
        translated = {}
        for start in range(0, len(subtitles), batch_size):
            end = min(start + batch_size, len(subtitles))
            context_start, context_end = max(0, start - overlap), min(len(subtitles), end + overlap)
            targets = [{'index': index, 'content': originals[index]} for index in range(start, end)]
            context = [{'index': index, 'content': originals[index],
                        'translation': translated.get(index)}
                       for index in range(context_start, context_end)]
            translated.update(self._translate_batch(targets, context, description))
            jobs_queue.update_job_progress(job_id=job_id, progress_value=end,
                                           progress_message=self.source_srt_file)
        bilingual = bool(settings.translator.openai_bilingual)
        kept_events = []
        kept_pairs = []
        for index, cue in enumerate(subtitles):
            if self.remove_hearing_impaired and translated[index] == OMIT_HI_CUE:
                continue
            target_text = normalize_translation(translated[index], self.to_lang)
            kept_pairs.append({
                'index': index,
                'start': cue.start,
                'end': cue.end,
                'original': originals[index],
                'translation': _plain(target_text.replace('<br>', ' ')),
            })
            if not _is_dual_speaker(originals[index]):
                target_text = wrap_translation(target_text)
            cue.text = originals[index] + r'\N' + target_text if bilingual else target_text
            kept_events.append(cue)
        subtitles.events = kept_events
        if not subtitles:
            raise ValueError('No dialogue remains after hearing-impaired cue removal')
        styled_ass = bool(settings.translator.openai_styled_ass)
        cultural_notes = []
        if (styled_ass and
                bool(getattr(settings.translator, 'openai_cultural_notes', False)) and
                self.to_lang in {'zho', 'zht'} and
                str(self.from_lang).lower() not in {'zh', 'zho', 'zht'}):
            cultural_notes = self._generate_cultural_notes(kept_pairs, description)
        if styled_ass:
            apply_ass_style(subtitles, bilingual=bilingual, cultural_notes=cultural_notes)
            if settings.translator.translator_info:
                first_start = subtitles[0].start
                info_end = min(first_start, 5000)
                info_start = 1000 if info_end == 5000 else 0
                subtitles.insert(0, pysubs2.SSAEvent(
                    start=info_start,
                    end=info_end,
                    text='# Subtitles translated with %s # ' % profile['model'],
                    style='Original',
                ))
        temporary = self.dest_srt_file + '.tmp'
        try:
            subtitles.save(temporary, format_='ass' if styled_ass else 'srt', encoding='utf-8')
            os.replace(temporary, self.dest_srt_file)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
        if settings.translator.translator_info and not styled_ass:
            add_translator_info(self.dest_srt_file,
                                '# Subtitles translated with %s # ' % profile['model'])
        message = '%s subtitles translated to %s.' % (
            language_from_alpha2(self.from_lang), language_from_alpha3(self.to_lang))
        result = create_process_result(message, self.video_path, self.orig_to_lang, self.forced, self.hi,
                                       self.dest_srt_file, self.media_type)
        if self.media_type == 'episode':
            history_log(action=6, sonarr_series_id=self.sonarr_series_id,
                        sonarr_episode_id=self.sonarr_episode_id, result=result)
        else:
            history_log_movie(action=6, radarr_id=self.radarr_id, result=result)
        return self.dest_srt_file
