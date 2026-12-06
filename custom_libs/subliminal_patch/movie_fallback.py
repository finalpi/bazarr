"""Select subthreshold movie candidates for a bounded, timing-verified download."""

import re
from collections import defaultdict
from itertools import zip_longest


_LOW_QUALITY = re.compile(
    r'(?i)(?<![a-z0-9])(?:hdcam|cam|camrip|hdts|ts|telesync|tc|telecine|workprint|scr|dvdscr)(?![a-z0-9])')


def trial_candidates(ranked, video, minimum, maximum, languages, hearing_impaired):
    """Keep score order within a source, with one candidate per source per round."""
    sources = defaultdict(list)
    seen = set()
    for entry in ranked:
        subtitle, score, _, matches, original = entry
        language = str(subtitle.language)
        provider = subtitle.provider_name
        if not maximum * .5 <= score < minimum or language not in languages or provider == 'whisperai':
            continue
        if not ('imdb_id' in original or {'title', 'year'} <= original):
            continue
        if (getattr(video, 'year', None) and getattr(subtitle, 'year', None)
                and str(video.year) != str(subtitle.year)):
            continue
        if (subtitle.hearing_impaired_verifiable and 'hearing_impaired' not in matches
                and hearing_impaired in ('force HI', 'force non-HI')):
            continue
        if _LOW_QUALITY.search(str(getattr(subtitle, 'release_info', '') or '')):
            continue
        identity = (provider, language, subtitle.id)
        if identity in seen:
            continue
        seen.add(identity)
        sources[provider].append(entry)
    for group in zip_longest(*sources.values()):
        yield from (entry for entry in group if entry is not None)
