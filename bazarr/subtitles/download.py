# coding=utf-8
# fmt: off

import os
import sys
import logging
import subliminal
import ast

from subzero.language import Language
from subliminal_patch.core import save_subtitles
from subliminal_patch.core_persistent import download_best_subtitles

from app.config import settings, get_array_from
from app.database import TableEpisodes, TableMovies, TableShows, database, select, get_profiles_list, get_subtitles
from utilities.path_mappings import path_mappings
from utilities.helper import get_target_folder, force_unicode
from languages.get_languages import alpha2_from_alpha3, alpha2_from_language, alpha3_from_alpha2

from .pool import update_pools, _get_pool
from .utils import get_video, _get_lang_obj, _get_scores, _set_forced_providers
from .processing import process_subtitle, _queue_missing_chinese_translation
from .audio_validation import validate_download
from .translation_priority import append_original_language, is_llm_subtitle


def _annotate_embedded_formats(existing, ffprobe_cache):
    if not existing or not ffprobe_cache:
        return existing
    try:
        import pickle
        cached = pickle.loads(ffprobe_cache)
        tracks = (cached.get('ffprobe') or {}).get('subtitle') or []
        formats_by_id = {
            track.get('id'): track.get('format')
            for track in tracks if isinstance(track, dict) and track.get('id') is not None
        }
        if not formats_by_id:
            return existing
        annotated = []
        for item in existing:
            track_id = item.get('embedded_track_id')
            if track_id is not None and track_id in formats_by_id and 'format' not in item:
                annotated.append(dict(item, format=formats_by_id[track_id]))
            else:
                annotated.append(item)
        return annotated
    except Exception:
        return existing


def _add_original_language_download(path, media_type, languages):
    if not settings.translator.auto_download_original_language or settings.general.single_language:
        return list(languages), None
    try:
        if media_type == 'series':
            item = database.execute(
                select(TableShows.originalLanguage, TableEpisodes.sonarrEpisodeId, TableEpisodes.ffprobe_cache)
                .select_from(TableEpisodes).join(TableShows)
                .where(TableEpisodes.path == path_mappings.path_replace_reverse(path))).first()
            existing = get_subtitles(sonarr_episode_id=item.sonarrEpisodeId) if item else []
        else:
            item = database.execute(
                select(TableMovies.originalLanguage, TableMovies.radarrId, TableMovies.ffprobe_cache)
                .where(TableMovies.path == path_mappings.path_replace_reverse_movie(path))).first()
            existing = get_subtitles(radarr_id=item.radarrId) if item else []
        existing = _annotate_embedded_formats(existing, getattr(item, 'ffprobe_cache', None) if item else None)
        original_code2 = alpha2_from_language(item.originalLanguage) if item else None
        return append_original_language(languages, original_code2, existing)
    except Exception:
        logging.exception('BAZARR unable to add an original-language subtitle search for %s', path)
        return list(languages), None


@update_pools
def generate_subtitles(path, languages, audio_language, sceneName, title, media_type, profile_id,
                       forced_minimum_score=None, is_upgrade=False, check_if_still_required=False,
                       previous_subtitles_to_delete=None, job_id=None, fallback_allowed=False):
    if not languages:
        return None

    languages, supplemental_original = _add_original_language_download(path, media_type, languages)
    supplemental_original_code2 = supplemental_original[0] if supplemental_original else None

    logging.debug(f'BAZARR Searching subtitles for this file: {path}')

    if settings.general.utf8_encode:
        os.environ["SZ_KEEP_ENCODING"] = ""
    else:
        os.environ["SZ_KEEP_ENCODING"] = "True"

    pool = _get_pool(media_type, profile_id)
    providers = pool.providers

    language_set = _get_language_obj(languages=languages)
    profile = get_profiles_list(profile_id=profile_id)
    original_format = profile['originalFormat']
    hi_required = "force HI" if all([x.hi for x in language_set]) else "don't prefer"
    also_forced = any([x.forced for x in language_set])
    forced_required = all([x.forced for x in language_set])
    _set_forced_providers(pool=pool, also_forced=also_forced, forced_required=forced_required)

    try:
        video = get_video(force_unicode(path), title, sceneName, providers=providers, media_type=media_type)
    except ValueError as e:
        logging.exception(f'BAZARR Unable to get video object for {path}: {e}')
        return None

    if video:
        minimum_score = settings.general.minimum_score
        minimum_score_movie = settings.general.minimum_score_movie
        min_score, max_score, scores = _get_scores(media_type, minimum_score_movie, minimum_score)

        subz_mods = get_array_from(settings.general.subzero_mods)
        saved_any = False
        translation_source_path = translation_source_language = None

        if providers:
            if forced_minimum_score:
                min_score = int(forced_minimum_score) + 1
            for language in language_set:
                current_language = alpha2_from_alpha3(language.alpha3)
                # confirm if language is still missing or if cutoff has been reached
                if check_if_still_required and current_language != supplemental_original_code2 and \
                        language not in check_missing_languages(path, media_type):
                    # cutoff has been reached
                    logging.debug(f"BAZARR this language ({parse_language_object(language)}) is ignored because cutoff "
                                  f"has been reached during this search.")
                    continue
                else:
                    try:
                        downloaded_subtitles = download_best_subtitles(videos={video},
                                                                       languages={language},
                                                                       pool_instance=pool,
                                                                       min_score=int(min_score),
                                                                       hearing_impaired=hi_required,
                                                                       use_original_format=original_format in (1, "1", "True", True),
                                                                       fallback_allowed=fallback_allowed,
                                                                       allow_movie_trials=(
                                                                           media_type == 'movie' and not is_upgrade
                                                                           and forced_minimum_score is None
                                                                           and settings.audio_validation.enabled),
                                                                       subtitle_validator=validate_download)
                    except Exception as e:
                        logging.exception(f'BAZARR Error downloading Subtitles for this file {path}: {repr(e)}')
                        _queue_missing_chinese_translation(video_path=path, media_type=media_type)
                        return None

                if downloaded_subtitles:
                    for video, subtitles in downloaded_subtitles.items():
                        if not subtitles:
                            continue

                        subtitle_formats = set()
                        for s in subtitles:
                            s.mods = subz_mods
                            subtitle_formats.add(s.format)

                        try:
                            fld = get_target_folder(path)
                            chmod = int(settings.general.chmod, 8) if not sys.platform.startswith(
                                'win') and settings.general.chmod_enabled else None
                            saved_subtitles = save_subtitles(video.original_path, subtitles,
                                                             single=settings.general.single_language,
                                                             tags=None,  # fixme
                                                             directory=fld,
                                                             chmod=chmod,
                                                             formats=subtitle_formats,
                                                             path_decoder=force_unicode
                                                             )
                        except Exception as e:
                            logging.exception(
                                f'BAZARR Error saving Subtitles file to disk for this file {path}: {repr(e)}')
                            pass
                        else:
                            if not saved_subtitles:
                                continue
                            saved_any = True
                            # Remove the replaced subtitle only once its replacement is on disk, never when
                            # the upgrade wrote to the same path, never for .llm subtitles, and never deleting
                            # a .forced subtitle for a non-forced replacement.
                            replacements = [s for s in saved_subtitles if s.language.basename == language.basename]
                            if (is_upgrade and previous_subtitles_to_delete and replacements and
                                    not is_llm_subtitle(previous_subtitles_to_delete)):
                                _remove_superseded_subtitle(previous_subtitles_to_delete, replacements,
                                                            subtitle_formats)
                            for subtitle in saved_subtitles:
                                if "hash" in subtitle.matches:
                                    # make matches set cleaner for history purpose when hash matches
                                    subtitle.matches = {match for match in subtitle.matches
                                                        if match in ("hash", "hearing_impaired")}
                                processed_subtitle = process_subtitle(subtitle=subtitle, media_type=media_type,
                                                                      audio_language=audio_language,
                                                                      is_upgrade=is_upgrade, is_manual=False,
                                                                      path=path, max_score=max_score, job_id=job_id)
                                if not processed_subtitle:
                                    logging.debug(f"BAZARR unable to process this subtitles: {subtitle}")
                                    continue
                                if current_language == 'en' or current_language == supplemental_original_code2:
                                    if current_language != 'en' or translation_source_path is None:
                                        translation_source_path = subtitle.storage_path
                                        translation_source_language = current_language
                                yield processed_subtitle
        else:
            logging.info("BAZARR All providers are throttled")
            _queue_missing_chinese_translation(video_path=path, media_type=media_type)
            return None

        if not saved_any:
            logging.debug(f'BAZARR No Subtitles were found for this file: {path}')
            _queue_missing_chinese_translation(video_path=path, media_type=media_type)
            return None

        _queue_missing_chinese_translation(
            video_path=path, source_path=translation_source_path,
            source_language=translation_source_language, media_type=media_type)

    subliminal.region.backend.sync()

    logging.debug(f'BAZARR Ended searching Subtitles for file: {path}')


def _remove_superseded_subtitle(previous_path: str, saved_subtitles: list, formats) -> None:
    """Remove an upgraded subtitle unless it is a protected .llm file, a .forced file replaced by
    a non-forced subtitle, or the exact same path as one of the newly saved files."""
    if is_llm_subtitle(previous_path):
        return

    previous_is_forced = os.path.splitext(os.path.splitext(previous_path)[0])[1] == '.forced'
    if previous_is_forced and not any(getattr(subtitle.language, 'forced', False) for subtitle in saved_subtitles):
        return

    for subtitle in saved_subtitles:
        stem = os.path.splitext(subtitle.storage_path)[0]
        for fmt in formats:
            saved_path = f"{stem}.{fmt}"
            try:
                if os.path.samefile(previous_path, saved_path):
                    return
            except OSError:
                if os.path.normcase(os.path.abspath(previous_path)) == os.path.normcase(os.path.abspath(saved_path)):
                    return

    try:
        os.remove(previous_path)
    except OSError:
        pass


def _get_language_obj(languages):
    language_set = set()

    if not isinstance(languages, (set, list)):
        languages = [languages]

    for language in languages:
        lang, hi_item, forced_item = language

        # Always use alpha2 in API Request
        lang = alpha3_from_alpha2(lang)

        lang_obj = _get_lang_obj(lang)

        if forced_item == "True":
            lang_obj = Language.rebuild(lang_obj, forced=True)
        if hi_item == "True":
            lang_obj = Language.rebuild(lang_obj, hi=True)

        language_set.add(lang_obj)

    return language_set


def parse_language_object(language):
    if isinstance(language, Language):
        hi = ":hi" if language.hi else ""
        forced = ":forced" if language.forced else ""
        return language.basename + hi + forced
    else:
        return language


def check_missing_languages(path, media_type):
    # confirm if language is still missing or if cutoff has been reached
    if media_type == 'series':
        confirmed_missing_subs = database.execute(
            select(TableEpisodes.missing_subtitles)
            .where(TableEpisodes.path == path_mappings.path_replace_reverse(path)))\
            .first()
    else:
        confirmed_missing_subs = database.execute(
            select(TableMovies.missing_subtitles)
            .where(TableMovies.path == path_mappings.path_replace_reverse_movie(path)))\
            .first()

    if not confirmed_missing_subs:
        reversed_path = path_mappings.path_replace_reverse(path) if media_type == 'series' else \
            path_mappings.path_replace_reverse_movie(path)
        logging.debug(f"BAZARR no media with this path have been found in database: {reversed_path}")
        return []

    languages = []
    for language in ast.literal_eval(confirmed_missing_subs.missing_subtitles):
        if language is not None:
            hi_ = "True" if language.endswith(':hi') else "False"
            forced_ = "True" if language.endswith(':forced') else "False"
            languages.append((language.split(":")[0], hi_, forced_))

    return _get_language_obj(languages=languages)
