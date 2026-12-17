# Build the frontend first: cd frontend && npm ci --ignore-scripts && npm run build
# Then, from the repository root:
# docker build -f docker/audio-timing/Dockerfile -t ghcr.io/finalpi/bazarr:latest .
FROM lscr.io/linuxserver/bazarr@sha256:e464484e7e6cff8ee189036c9ba96977ab054104ea18067ecf6171d0f3f3f8f2
ARG REVISION=local
ENV SUBHD_COOKIE_DIR=/config/subhd-session
COPY docker/audio-timing/subhd-session.py /usr/local/bin/subhd-session.py
LABEL org.opencontainers.image.source="https://github.com/finalpi/bazarr" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.description="Bazarr with subtitle timing validation, contextual translation, and styled ASS output"
COPY bazarr/app/config.py bazarr/app/database.py bazarr/app/get_providers.py bazarr/app/ui.py /app/bazarr/bin/bazarr/app/
COPY bazarr/app/jobs_queue.py /app/bazarr/bin/bazarr/app/jobs_queue.py
COPY bazarr/api/__init__.py /app/bazarr/bin/bazarr/api/__init__.py
COPY bazarr/api/swaggerui.py bazarr/api/utils.py /app/bazarr/bin/bazarr/api/
COPY bazarr/api/movies/movies.py bazarr/api/movies/blacklist.py bazarr/api/movies/history.py bazarr/api/movies/movies_subtitles.py /app/bazarr/bin/bazarr/api/movies/
COPY bazarr/api/episodes/episodes.py bazarr/api/episodes/blacklist.py bazarr/api/episodes/history.py bazarr/api/episodes/episodes_subtitles.py /app/bazarr/bin/bazarr/api/episodes/
COPY bazarr/api/subtitles/subtitles.py /app/bazarr/bin/bazarr/api/subtitles/subtitles.py
COPY bazarr/api/subtitles/subtitles_info.py /app/bazarr/bin/bazarr/api/subtitles/subtitles_info.py
COPY bazarr/api/providers/providers_episodes.py bazarr/api/providers/providers_movies.py /app/bazarr/bin/bazarr/api/providers/
COPY bazarr/api/jellyfin/ /app/bazarr/bin/bazarr/api/jellyfin/
COPY bazarr/jellyfin/ /app/bazarr/bin/bazarr/jellyfin/
COPY bazarr/radarr/sync/movies.py bazarr/radarr/sync/parser.py /app/bazarr/bin/bazarr/radarr/sync/
COPY bazarr/sonarr/sync/episodes.py bazarr/sonarr/sync/parser.py /app/bazarr/bin/bazarr/sonarr/sync/
COPY bazarr/utilities/post_processing.py /app/bazarr/bin/bazarr/utilities/post_processing.py
COPY bazarr/subtitles/audio_validation.py bazarr/subtitles/download.py bazarr/subtitles/manual.py bazarr/subtitles/pool.py bazarr/subtitles/post_processing.py bazarr/subtitles/processing.py bazarr/subtitles/embedded_translation.py bazarr/subtitles/translation_priority.py bazarr/subtitles/upgrade.py bazarr/subtitles/upload.py /app/bazarr/bin/bazarr/subtitles/
COPY bazarr/subtitles/audio_reference.py /app/bazarr/bin/bazarr/subtitles/audio_reference.py
COPY bazarr/subtitles/reference_alignment.py bazarr/subtitles/reference_sampling.py bazarr/subtitles/segmented_alignment.py /app/bazarr/bin/bazarr/subtitles/
COPY bazarr/subtitles/provenance.py /app/bazarr/bin/bazarr/subtitles/provenance.py
COPY bazarr/subtitles/rejections.py /app/bazarr/bin/bazarr/subtitles/rejections.py
COPY bazarr/subtitles/season.py /app/bazarr/bin/bazarr/subtitles/season.py
COPY bazarr/subtitles/refiners/database.py bazarr/subtitles/refiners/ffprobe.py bazarr/subtitles/refiners/anidb.py bazarr/subtitles/refiners/anilist.py /app/bazarr/bin/bazarr/subtitles/refiners/
COPY bazarr/subtitles/indexer/series.py bazarr/subtitles/indexer/movies.py bazarr/subtitles/indexer/utils.py /app/bazarr/bin/bazarr/subtitles/indexer/
COPY bazarr/subtitles/tools/delete.py /app/bazarr/bin/bazarr/subtitles/tools/delete.py
COPY bazarr/subtitles/tools/translate/main.py bazarr/subtitles/tools/translate/traditional.py bazarr/subtitles/tools/translate/openai_profiles.py bazarr/subtitles/tools/translate/hi_filter.py bazarr/subtitles/tools/translate/cue_guard.py /app/bazarr/bin/bazarr/subtitles/tools/translate/
COPY bazarr/subtitles/tools/translate/services/translator_factory.py bazarr/subtitles/tools/translate/services/openai_translator.py /app/bazarr/bin/bazarr/subtitles/tools/translate/services/
COPY custom_libs/subliminal_patch/core.py custom_libs/subliminal_patch/core_persistent.py custom_libs/subliminal_patch/pitcher.py custom_libs/subliminal_patch/subtitle.py /app/bazarr/bin/custom_libs/subliminal_patch/
COPY custom_libs/subliminal_patch/movie_fallback.py /app/bazarr/bin/custom_libs/subliminal_patch/movie_fallback.py
COPY custom_libs/subliminal_patch/chinese.py /app/bazarr/bin/custom_libs/subliminal_patch/chinese.py
COPY custom_libs/subliminal_patch/subtitle_coverage.py /app/bazarr/bin/custom_libs/subliminal_patch/subtitle_coverage.py
COPY custom_libs/subliminal_patch/converters/subdl.py custom_libs/subliminal_patch/converters/subsource.py /app/bazarr/bin/custom_libs/subliminal_patch/converters/
COPY custom_libs/subliminal_patch/providers/mixins.py custom_libs/subliminal_patch/providers/subhd.py custom_libs/subliminal_patch/providers/r3sub.py custom_libs/subliminal_patch/providers/localsibling.py custom_libs/subliminal_patch/providers/subdl.py custom_libs/subliminal_patch/providers/subsource.py custom_libs/subliminal_patch/providers/subtitlecat.py custom_libs/subliminal_patch/providers/subsdump.py custom_libs/subliminal_patch/providers/tsukihime.py custom_libs/subliminal_patch/providers/utils.py custom_libs/subliminal_patch/providers/zimuku.py custom_libs/subliminal_patch/providers/assrt.py custom_libs/subliminal_patch/providers/animetosho.py custom_libs/subliminal_patch/providers/animetosho_net.py custom_libs/subliminal_patch/providers/embeddedsubtitles.py custom_libs/subliminal_patch/providers/jimaku.py /app/bazarr/bin/custom_libs/subliminal_patch/providers/
COPY custom_libs/subzero/modification/main.py /app/bazarr/bin/custom_libs/subzero/modification/main.py
COPY custom_libs/subzero/modification/mods/__init__.py custom_libs/subzero/modification/mods/common.py custom_libs/subzero/modification/mods/hearing_impaired.py /app/bazarr/bin/custom_libs/subzero/modification/mods/
COPY frontend/build/ /app/bazarr/bin/frontend/build/
RUN pip install --no-cache-dir opencc-python-reimplemented==0.1.7 && \
    python3 -m compileall -q /app/bazarr/bin/bazarr/api /app/bazarr/bin/bazarr/jellyfin /app/bazarr/bin/bazarr/radarr /app/bazarr/bin/bazarr/sonarr /app/bazarr/bin/bazarr/utilities /app/bazarr/bin/bazarr/subtitles /app/bazarr/bin/custom_libs/subliminal_patch /app/bazarr/bin/custom_libs/subzero /app/bazarr/bin/bazarr/app/config.py /app/bazarr/bin/bazarr/app/get_providers.py /app/bazarr/bin/bazarr/app/ui.py /app/bazarr/bin/bazarr/app/jobs_queue.py && \
    PYTHONPATH=/app/bazarr/bin/libs:/app/bazarr/bin/custom_libs python3 -c "import subliminal_patch, subliminal_patch.core, subzero.modification.main"
