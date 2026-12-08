# coding=utf-8
# fmt: off

import logging
import os

from app.config import settings, sync_checker as _defaul_sync_checker
from utilities.path_mappings import path_mappings
from utilities.post_processing import pp_replace, set_chmod
from utilities.autopulse_webhook import call_external_webhook
from languages.get_languages import alpha2_from_alpha3, alpha2_from_language, alpha3_from_language, language_from_alpha3
from app.database import TableShows, TableEpisodes, TableMovies, database, select
from utilities.analytics import event_tracker
from radarr.notify import notify_radarr
from sonarr.notify import notify_sonarr
from plex.operations import plex_set_movie_added_date_now, plex_update_library, plex_set_episode_added_date_now, plex_refresh_item
from jellyfin.operations import jellyfin_refresh_item
from app.event_handler import event_stream

from .utils import _get_download_code3
from .post_processing import postprocessing
from .utils import _get_scores
from .translation_priority import is_llm_subtitle, mark_as_llm_subtitle


class ProcessSubtitlesResult:
    def __init__(self, message, reversed_path, downloaded_language_code2, downloaded_provider, score, forced,
                 subtitle_id, reversed_subtitles_path, hearing_impaired, matched=None, not_matched=None):
        self.message = message
        self.path = reversed_path
        self.provider = downloaded_provider
        self.score = score
        self.subs_id = subtitle_id
        self.subs_path = reversed_subtitles_path
        self.matched = matched
        self.not_matched = not_matched

        if hearing_impaired:
            self.language_code = f"{downloaded_language_code2}:hi"
        elif forced:
            self.language_code = f"{downloaded_language_code2}:forced"
        else:
            self.language_code = downloaded_language_code2


def process_subtitle(subtitle, media_type, audio_language, path, max_score, is_upgrade=False, is_manual=False,
                     job_id=None):
    use_postprocessing = settings.general.use_postprocessing
    postprocessing_cmd = settings.general.postprocessing_cmd

    downloaded_provider = subtitle.provider_name
    uploader = subtitle.uploader
    release_info = subtitle.release_info
    downloaded_language_code3 = _get_download_code3(subtitle)

    downloaded_language = language_from_alpha3(downloaded_language_code3)
    downloaded_language_code2 = alpha2_from_alpha3(downloaded_language_code3)
    audio_language_code2 = alpha2_from_language(audio_language)
    audio_language_code3 = alpha3_from_language(audio_language)
    downloaded_path = subtitle.storage_path
    subtitle_id = subtitle.id
    if subtitle.language.hi:
        modifier_string = " HI"
    elif subtitle.language.forced:
        modifier_string = " forced"
    else:
        modifier_string = ""
    logging.debug(f'BAZARR Subtitles file saved to disk: {downloaded_path}')
    if is_upgrade:
        action = "upgraded"
    elif is_manual:
        action = "manually downloaded"
    else:
        action = "downloaded"

    percent_score = round(subtitle.score * 100 / max_score, 2)
    message = (f"{downloaded_language}{modifier_string} subtitles {action} from {downloaded_provider} with a score of "
               f"{percent_score}%.")

    sync_checker = _defaul_sync_checker
    logging.debug("Sync checker: %s", sync_checker)

    if media_type == 'series':
        episode_metadata = database.execute(
            select(TableShows.imdbId, TableShows.tvdbId, TableShows.originalLanguage,
                   TableEpisodes.sonarrSeriesId,
                   TableEpisodes.sonarrEpisodeId, TableEpisodes.season, TableEpisodes.episode)
                .join(TableShows)\
                .where(TableEpisodes.path == path_mappings.path_replace_reverse(path)))\
            .first()
        if not episode_metadata:
            return
        series_id = episode_metadata.sonarrSeriesId
        episode_id = episode_metadata.sonarrEpisodeId

        if not getattr(subtitle, 'audio_timing_validated', False) and sync_checker(subtitle) is True:
            from .sync import sync_subtitles
            sync_subtitles(video_path=path, srt_path=downloaded_path,
                           forced=subtitle.language.forced,
                           hi=subtitle.language.hi,
                           srt_lang=downloaded_language_code2,
                           percent_score=percent_score,
                           sonarr_series_id=episode_metadata.sonarrSeriesId,
                           sonarr_episode_id=episode_metadata.sonarrEpisodeId,
                           job_id=job_id)
    else:
        movie_metadata = database.execute(
            select(TableMovies.radarrId, TableMovies.imdbId, TableMovies.tmdbId,
                   TableMovies.originalLanguage)
                .where(TableMovies.path == path_mappings.path_replace_reverse_movie(path)))\
            .first()
        if not movie_metadata:
            return
        series_id = ""
        episode_id = movie_metadata.radarrId

        if not getattr(subtitle, 'audio_timing_validated', False) and sync_checker(subtitle) is True:
            from .sync import sync_subtitles
            sync_subtitles(video_path=path, srt_path=downloaded_path,
                           forced=subtitle.language.forced,
                           hi=subtitle.language.hi,
                           srt_lang=downloaded_language_code2,
                           percent_score=percent_score,
                           radarr_id=movie_metadata.radarrId,
                           job_id=job_id)

    if use_postprocessing is True:
        command = pp_replace(postprocessing_cmd, path, downloaded_path, downloaded_language, downloaded_language_code2,
                             downloaded_language_code3, audio_language, audio_language_code2, audio_language_code3,
                             percent_score, subtitle_id, downloaded_provider, uploader, release_info, series_id,
                             episode_id)

        if media_type == 'series':
            use_pp_threshold = settings.general.use_postprocessing_threshold
            pp_threshold = int(settings.general.postprocessing_threshold)
        else:
            use_pp_threshold = settings.general.use_postprocessing_threshold_movie
            pp_threshold = int(settings.general.postprocessing_threshold_movie)

        if not use_pp_threshold or (use_pp_threshold and percent_score < pp_threshold):
            logging.debug(f"BAZARR Using post-processing command: {command}")
            postprocessing(command, path)
            set_chmod(subtitles_path=downloaded_path)
        else:
            logging.debug(f"BAZARR post-processing skipped because subtitles score isn't below this "
                          f"threshold value: {pp_threshold}%")

    if media_type == 'series':
        reversed_path = path_mappings.path_replace_reverse(path)
        reversed_subtitles_path = path_mappings.path_replace_reverse(downloaded_path)
        notify_sonarr(episode_metadata.sonarrSeriesId)
        event_stream(type='series', action='update', payload=episode_metadata.sonarrSeriesId)
        event_stream(type='episode-wanted', action='delete',
                     payload=episode_metadata.sonarrEpisodeId)
        if settings.general.use_plex is True:
            if settings.plex.update_series_library is True:
                # Use specific item refresh instead of full library scan
                plex_refresh_item(episode_metadata.imdbId, is_movie=False, 
                                season=episode_metadata.season, episode=episode_metadata.episode)
            if settings.plex.set_episode_added is True:
                plex_set_episode_added_date_now(episode_metadata)
        if settings.general.use_jellyfin is True:
            if settings.jellyfin.update_series_library is True:
                jellyfin_refresh_item(episode_metadata.imdbId, is_movie=False,
                                      season=episode_metadata.season, episode=episode_metadata.episode,
                                      tvdb_id=episode_metadata.tvdbId)

    else:
        reversed_path = path_mappings.path_replace_reverse_movie(path)
        reversed_subtitles_path = path_mappings.path_replace_reverse_movie(downloaded_path)
        notify_radarr(movie_metadata.radarrId)
        event_stream(type='movie-wanted', action='delete', payload=movie_metadata.radarrId)
        if settings.general.use_plex is True:
            if settings.plex.set_movie_added is True:
                plex_set_movie_added_date_now(movie_metadata)
            if settings.plex.update_movie_library is True:
                # Use specific item refresh instead of full library scan
                plex_refresh_item(movie_metadata.imdbId, is_movie=True)
        if settings.general.use_jellyfin is True:
            if settings.jellyfin.update_movie_library is True:
                jellyfin_refresh_item(movie_metadata.imdbId, is_movie=True,
                                      tmdb_id=movie_metadata.tmdbId)

    # Call external webhook after all processing is complete if enabled
    call_external_webhook(
        subtitle_path=downloaded_path,
        media_path=path,
        language=downloaded_language,
        media_type=media_type
    )

    event_tracker.track_subtitles(provider=downloaded_provider, action=action, language=downloaded_language)

    if is_manual:
        _queue_missing_chinese_translation(
            video_path=path, source_path=downloaded_path,
            source_language=downloaded_language_code2, forced=subtitle.language.forced,
            media_type=media_type,
            metadata=episode_metadata if media_type == 'series' else movie_metadata)

    return ProcessSubtitlesResult(message=message,
                                  reversed_path=reversed_path,
                                  downloaded_language_code2=downloaded_language_code2,
                                  downloaded_provider=downloaded_provider,
                                  score=subtitle.score,
                                  forced=subtitle.language.forced,
                                  subtitle_id=subtitle.id,
                                  reversed_subtitles_path=reversed_subtitles_path,
                                  hearing_impaired=subtitle.language.hi,
                                  matched=list(subtitle.matches or []),
                                  not_matched=_get_not_matched(subtitle, media_type)),


def _queue_missing_chinese_translation(video_path, source_path=None, source_language=None, forced=False,
                                       media_type='series', metadata=None):
    """Queue a low-priority translation, preferring an embedded English stream."""
    if not settings.translator.auto_translate_missing_chinese or forced:
        return False
    try:
        from app.database import get_subtitles
        if metadata is None:
            if media_type == 'series':
                metadata = database.execute(
                    select(TableEpisodes.sonarrSeriesId, TableEpisodes.sonarrEpisodeId,
                           TableEpisodes.season, TableEpisodes.episode, TableEpisodes.tvdbId,
                           TableShows.imdbId, TableShows.originalLanguage)
                    .select_from(TableEpisodes).join(TableShows)
                    .where(TableEpisodes.path == path_mappings.path_replace_reverse(video_path))).first()
            else:
                metadata = database.execute(
                    select(TableMovies.radarrId, TableMovies.imdbId, TableMovies.tmdbId,
                           TableMovies.originalLanguage)
                    .where(TableMovies.path == path_mappings.path_replace_reverse_movie(video_path))).first()
            if metadata is None:
                return False
        if media_type == 'series':
            item_id = metadata.sonarrEpisodeId
            existing = get_subtitles(sonarr_episode_id=item_id)
        else:
            item_id = metadata.radarrId
            existing = get_subtitles(radarr_id=item_id)
        authoritative_chinese = any(
            item['code2'] in ('zh', 'zt') and
            (item.get('embedded_track_id') is not None or
             (item.get('path') and os.path.isfile(item['path']) and not is_llm_subtitle(item['path'])))
            for item in existing)
        if authoritative_chinese:
            logging.debug('BAZARR automatic translation skipped because authoritative Chinese subtitles exist')
            return False

        from subzero.language import Language
        from subliminal_patch.core import get_subtitle_path
        from utilities.helper import get_target_folder
        destination = mark_as_llm_subtitle(
            get_subtitle_path(video_path, Language('zho'), extension='.srt'), video_path)
        target_folder = get_target_folder(video_path)
        if target_folder:
            destination = os.path.join(target_folder, os.path.basename(destination))
        if os.path.isfile(destination) or any(item.get('path') and is_llm_subtitle(item['path']) and
                                              os.path.isfile(item['path']) for item in existing):
            logging.debug('BAZARR automatic translation skipped because destination already exists: %s', destination)
            return False

        original_name = getattr(metadata, 'originalLanguage', None)
        if original_name:
            from languages.get_languages import alpha2_from_language
            original_language = alpha2_from_language(original_name)
        else:
            original_language = None
        source_languages = [code for code in (original_language, 'en') if code and code not in ('zh', 'zt')]
        source_languages = list(dict.fromkeys(source_languages))
        supplied_path, supplied_language = source_path, source_language
        source_path = source_language = None
        bitmap_codecs = {'pgs', 'hdmv_pgs_subtitle', 'vobsub', 'dvd_subtitle', 'dvb_subtitle', 'dvbsub', 'xsub'}
        for language in source_languages:
            embedded = sorted(
                (item for item in existing if item['code2'] == language and
                 item.get('embedded_track_id') is not None and not item.get('forced') and
                 str(item.get('format') or item.get('codec') or '').strip().casefold() not in bitmap_codecs),
                key=lambda item: bool(item.get('hi')))
            if embedded:
                try:
                    from app.get_args import args
                    from utilities.binaries import get_binary
                    from subtitles.embedded_translation import extract_embedded_subtitle
                    source_path = extract_embedded_subtitle(
                        video_path, embedded[0]['embedded_track_id'],
                        os.path.join(args.config_dir, 'cache', 'embedded-translation'), get_binary,
                        language=language,
                        codec=embedded[0].get('format') or embedded[0].get('codec'))
                    source_language = language
                except Exception:
                    logging.exception('BAZARR unable to extract preferred embedded %s subtitles', language)
            if source_path and os.path.isfile(source_path):
                break
            if supplied_language == language and supplied_path and os.path.isfile(supplied_path):
                source_path, source_language = supplied_path, language
                break
            external = next(
                (item for item in existing if item['code2'] == language and item.get('path') and
                 os.path.isfile(item['path']) and not item.get('forced') and
                 not is_llm_subtitle(item['path'])), None)
            if external:
                source_path, source_language = external['path'], language
                break
        if not source_language or not source_path or not os.path.isfile(source_path):
            logging.debug('BAZARR automatic translation skipped because no original-language or English source exists')
            return False

        from subtitles.tools.translate.main import translate_subtitles_file
        translate_subtitles_file(
            video_path=video_path, source_srt_file=source_path, from_lang=source_language, to_lang='zh',
            forced=False, hi=False, media_type='episode' if media_type == 'series' else 'movie',
            sonarr_series_id=metadata.sonarrSeriesId if media_type == 'series' else None,
            sonarr_episode_id=item_id if media_type == 'series' else None,
            radarr_id=item_id if media_type != 'series' else None, metadata=metadata, low_priority=True)
        logging.info('BAZARR queued automatic %s-to-Chinese subtitle translation for %s',
                     source_language, video_path)
        return True
    except Exception:
        logging.exception('BAZARR unable to queue automatic subtitle translation for %s', video_path)
        return False


def _get_not_matched(subtitle, media_type):
    _, _, scores = _get_scores(media_type)

    if subtitle.matches and isinstance(subtitle.matches, set) and 'hash' not in subtitle.matches:
        return list(set(scores) - set(subtitle.matches))
    else:
        return []
