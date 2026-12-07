"""Client for the optional local subtitle correspondence verifier."""

import html
import logging
import re

import requests


logger = logging.getLogger(__name__)


def _dialogue(text):
    """Normalize only the guard's copy; styling remains available to the renderer."""
    text = re.sub(r'\{\\[^{}]*\}|</?(?:i|b|u|s|font)(?:\s+[^<>]*)?>', '', text, flags=re.I)
    text = re.sub(r'<br\s*/?>|\\[Nnh]', ' ', text, flags=re.I)
    return ' '.join(html.unescape(text).split())[:800]


def find_displaced_cues(url, targets, context, translations):
    translated = {index: dialogue for index, text in translations.items()
                  if text != '__OMIT_HI_CUE__' and (dialogue := _dialogue(text))}
    if not translated:
        return set()
    nearby = {index + delta for index in translated for delta in range(-4, 5)}
    originals = {item['index']: dialogue for item in (*context, *targets)
                 if item['index'] in nearby and (dialogue := _dialogue(item['content']))}
    translated = {index: text for index, text in translated.items() if index in originals}
    if len(originals) < 2 or not translated:
        return set()
    try:
        with requests.Session() as session:
            # Do not send private subtitle excerpts to an HTTP proxy or redirect.
            session.trust_env = False
            response = session.post(url.rstrip('/') + '/check', json={
                'sources': list(originals.items()), 'translations': list(translated.items()),
            }, timeout=(2, 8), allow_redirects=False)
        if response.status_code != 200:
            raise ValueError('Cue guard returned an unexpected status')
        result = response.json()['suspects']
        if not isinstance(result, list) or any(type(i) is not int or i not in translated for i in result):
            raise ValueError('Cue guard returned invalid IDs')
        return set(result)
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        # Optional offline verification is unavailable. Existing schema checks
        # still apply, and no paid fallback review is needed.
        logger.warning('BAZARR Local subtitle cue guard unavailable (%s)', type(exc).__name__)
        return set()
