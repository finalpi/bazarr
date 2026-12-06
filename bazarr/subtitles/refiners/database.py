# coding=utf-8
# fmt: off

import ast
import os
import re

from subliminal import Episode, Movie

from utilities.path_mappings import path_mappings
from app.database import TableShows, TableEpisodes, TableMovies, database, select

from .utils import convert_to_guessit


_TITLE_RE = re.compile(r'\s(\(\d{4}\))')
_FOLDER_YEAR_RE = re.compile(r'[\s._-]*[\(\[]?(?:19|20)\d{2}[\)\]]?.*$')
_GENERIC_FOLDERS = frozenset({
    'movies', 'movie', 'films', 'film', 'video', 'videos', 'media',
    'downloads', 'download', 'tv', 'shows', 'series', 'bangumi', 'anime',
})


def _extract_folder_title(path):
    if not path:
        return None
    parent = os.path.basename(os.path.dirname(str(path))).strip()
    if not parent or parent.casefold() in _GENERIC_FOLDERS:
        return None
    cleaned = _FOLDER_YEAR_RE.sub('', parent).replace('.', ' ').replace('_', ' ').strip(' -')
    if not cleaned or cleaned.casefold() in _GENERIC_FOLDERS:
        return None
    return cleaned


def _merge_alternative_titles(primary, existing_alternatives, extra_candidates):
    merged = list(existing_alternatives or [])
    seen = {str(primary or '').strip().casefold()}
    seen.update(str(item).strip().casefold() for item in merged if item)
    for candidate in extra_candidates:
        text = str(candidate or '').strip()
        key = text.casefold()
        if text and key not in seen:
            merged.append(text)
            seen.add(key)
    return merged


def refine_from_db(path, video):
    if isinstance(video, Episode):
        data = database.execute(
            select(TableShows.title.label('seriesTitle'),
                   TableEpisodes.season,
                   TableEpisodes.episode,
                   TableEpisodes.title.label('episodeTitle'),
                   TableShows.year,
                   TableShows.tvdbId,
                   TableShows.alternativeTitles,
                   TableEpisodes.format,
                   TableEpisodes.resolution,
                   TableEpisodes.video_codec,
                   TableEpisodes.audio_codec,
                   TableEpisodes.path,
                   TableShows.imdbId,
                   TableShows.originalLanguage,
                   TableEpisodes.sonarrSeriesId,
                   TableEpisodes.sonarrEpisodeId,
                   TableEpisodes.absoluteEpisode)
            .select_from(TableEpisodes)
            .join(TableShows)
            .where((TableEpisodes.path == path_mappings.path_replace_reverse(path)))) \
            .first()

        if data:
            prior_series = getattr(video, 'series', None)
            video.series = _TITLE_RE.sub('', data.seriesTitle)
            video.season = int(data.season)
            video.episode = int(data.episode)
            video.absolute_episode = int(data.absoluteEpisode) if data.absoluteEpisode else None
            video.title = data.episodeTitle
            video.original_language = data.originalLanguage

            # Only refine year as a fallback
            if not video.year and data.year:
                if int(data.year) > 0:
                    video.year = int(data.year)

            video.series_tvdb_id = int(data.tvdbId)
            video.alternative_series = _merge_alternative_titles(
                video.series, ast.literal_eval(data.alternativeTitles), [prior_series])
            if data.imdbId and not video.series_imdb_id:
                video.series_imdb_id = data.imdbId
            if not video.source:
                video.source = convert_to_guessit('source', str(data.format))
            if not video.resolution:
                video.resolution = str(data.resolution)
            if not video.video_codec:
                if data.video_codec:
                    video.video_codec = convert_to_guessit('video_codec', data.video_codec)
            if not video.audio_codec:
                if data.audio_codec:
                    video.audio_codec = convert_to_guessit('audio_codec', data.audio_codec)

            video.sonarrSeriesId = data.sonarrSeriesId
            video.sonarrEpisodeId = data.sonarrEpisodeId
    elif isinstance(video, Movie):
        data = database.execute(
            select(TableMovies.title,
                   TableMovies.year,
                   TableMovies.alternativeTitles,
                   TableMovies.format,
                   TableMovies.resolution,
                   TableMovies.video_codec,
                   TableMovies.audio_codec,
                   TableMovies.imdbId,
                   TableMovies.tmdbId,
                   TableMovies.originalLanguage,
                   TableMovies.radarrId)
            .where(TableMovies.path == path_mappings.path_replace_reverse_movie(path))) \
            .first()

        if data:
            prior_title = getattr(video, 'title', None)
            folder_title = _extract_folder_title(path)
            video.title = _TITLE_RE.sub('', data.title)
            video.original_language = data.originalLanguage

            # Only refine year as a fallback
            if not video.year and data.year:
                if int(data.year) > 0:
                    video.year = int(data.year)

            if data.imdbId and not video.imdb_id:
                video.imdb_id = data.imdbId
            if data.tmdbId and not video.tmdb_id:
                video.tmdb_id = data.tmdbId
 
            video.alternative_titles = _merge_alternative_titles(
                video.title, ast.literal_eval(data.alternativeTitles), [prior_title, folder_title])
            if not video.source:
                if data.format:
                    video.source = convert_to_guessit('source', data.format)
            if not video.resolution:
                if data.resolution:
                    video.resolution = data.resolution
            if not video.video_codec:
                if data.video_codec:
                    video.video_codec = convert_to_guessit('video_codec', data.video_codec)
            if not video.audio_codec:
                if data.audio_codec:
                    video.audio_codec = convert_to_guessit('audio_codec', data.audio_codec)

            video.radarrId = data.radarrId

    return video
