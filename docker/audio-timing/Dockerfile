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
COPY bazarr/app/config.py bazarr/app/database.py bazarr/app/get_providers.py /app/bazarr/bin/bazarr/app/
COPY bazarr/app/jobs_queue.py /app/bazarr/bin/bazarr/app/jobs_queue.py
COPY bazarr/api/__init__.py /app/bazarr/bin/bazarr/api/__init__.py
COPY bazarr/api/swaggerui.py bazarr/api/utils.py /app/bazarr/bin/bazarr/api/
COPY bazarr/api/movies/movies.py /app/bazarr/bin/bazarr/api/movies/movies.py
COPY bazarr/api/episodes/episodes.py /app/bazarr/bin/bazarr/api/episodes/episodes.py
COPY bazarr/api/subtitles/subtitles.py /app/bazarr/bin/bazarr/api/subtitles/subtitles.py
COPY bazarr/api/subtitles/subtitles_info.py /app/bazarr/bin/bazarr/api/subtitles/subtitles_info.py
COPY bazarr/api/providers/providers_episodes.py bazarr/api/providers/providers_movies.py /app/bazarr/bin/bazarr/api/providers/
COPY bazarr/api/jellyfin/ /app/bazarr/bin/bazarr/api/jellyfin/
COPY bazarr/jellyfin/ /app/bazarr/bin/bazarr/jellyfin/
COPY bazarr/subtitles/audio_validation.py bazarr/subtitles/download.py bazarr/subtitles/manual.py bazarr/subtitles/pool.py bazarr/subtitles/processing.py bazarr/subtitles/embedded_translation.py bazarr/subtitles/translation_priority.py bazarr/subtitles/upload.py /app/bazarr/bin/bazarr/subtitles/
COPY bazarr/subtitles/audio_reference.py /app/bazarr/bin/bazarr/subtitles/audio_reference.py
COPY bazarr/subtitles/reference_alignment.py bazarr/subtitles/reference_sampling.py bazarr/subtitles/segmented_alignment.py /app/bazarr/bin/bazarr/subtitles/
COPY bazarr/subtitles/provenance.py /app/bazarr/bin/bazarr/subtitles/provenance.py
COPY bazarr/subtitles/rejections.py /app/bazarr/bin/bazarr/subtitles/rejections.py
COPY bazarr/subtitles/season.py /app/bazarr/bin/bazarr/subtitles/season.py
COPY bazarr/subtitles/refiners/database.py /app/bazarr/bin/bazarr/subtitles/refiners/database.py
COPY bazarr/subtitles/refiners/ffprobe.py /app/bazarr/bin/bazarr/subtitles/refiners/ffprobe.py
COPY bazarr/subtitles/indexer/series.py bazarr/subtitles/indexer/movies.py bazarr/subtitles/indexer/utils.py /app/bazarr/bin/bazarr/subtitles/indexer/
COPY bazarr/subtitles/tools/delete.py /app/bazarr/bin/bazarr/subtitles/tools/delete.py
COPY bazarr/subtitles/tools/translate/main.py bazarr/subtitles/tools/translate/traditional.py bazarr/subtitles/tools/translate/openai_profiles.py bazarr/subtitles/tools/translate/hi_filter.py bazarr/subtitles/tools/translate/cue_guard.py /app/bazarr/bin/bazarr/subtitles/tools/translate/
COPY bazarr/subtitles/tools/translate/services/translator_factory.py bazarr/subtitles/tools/translate/services/openai_translator.py /app/bazarr/bin/bazarr/subtitles/tools/translate/services/
COPY custom_libs/subliminal_patch/core.py custom_libs/subliminal_patch/core_persistent.py /app/bazarr/bin/custom_libs/subliminal_patch/
COPY custom_libs/subliminal_patch/movie_fallback.py /app/bazarr/bin/custom_libs/subliminal_patch/movie_fallback.py
COPY custom_libs/subliminal_patch/chinese.py /app/bazarr/bin/custom_libs/subliminal_patch/chinese.py
COPY custom_libs/subliminal_patch/subtitle_coverage.py /app/bazarr/bin/custom_libs/subliminal_patch/subtitle_coverage.py
COPY custom_libs/subliminal_patch/providers/subhd.py custom_libs/subliminal_patch/providers/r3sub.py custom_libs/subliminal_patch/providers/localsibling.py custom_libs/subliminal_patch/providers/subdl.py custom_libs/subliminal_patch/providers/utils.py custom_libs/subliminal_patch/providers/zimuku.py custom_libs/subliminal_patch/providers/assrt.py /app/bazarr/bin/custom_libs/subliminal_patch/providers/
COPY frontend/build/ /app/bazarr/bin/frontend/build/
RUN pip install --no-cache-dir opencc-python-reimplemented==0.1.7 && \
    python3 -m compileall -q /app/bazarr/bin/bazarr/api /app/bazarr/bin/bazarr/jellyfin /app/bazarr/bin/bazarr/subtitles /app/bazarr/bin/custom_libs/subliminal_patch /app/bazarr/bin/bazarr/app/config.py /app/bazarr/bin/bazarr/app/jobs_queue.py
