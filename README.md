<p align="center">
  <img src="frontend/public/images/logo128.png" alt="Bazarr logo" width="96">
</p>

<h1 align="center">Bazarr (Enhanced Fork)</h1>

<p align="center">
  An enhanced fork of <a href="https://github.com/morpheus65535/bazarr">Bazarr</a> built for mixed-language TV, movie, and anime libraries — featuring offline speech/PGS timing validation, context-aware LLM translation with fansub-style top cultural notes, anime ASS cleanup, Chinese provider discovery, batch season uploads, and Jellyfin refresh.
</p>

<p align="center">
  <a href="https://github.com/finalpi/bazarr/actions/workflows/docker-publish.yml">
    <img src="https://github.com/finalpi/bazarr/actions/workflows/docker-publish.yml/badge.svg?branch=master" alt="Enhanced Docker image build"></a>
  <a href="https://github.com/finalpi/bazarr/pkgs/container/bazarr">
    <img src="https://img.shields.io/badge/ghcr.io-finalpi%2Fbazarr-blue?style=flat-square&logo=docker" alt="GHCR image"></a>
  <a href="https://github.com/morpheus65535/bazarr">
    <img src="https://img.shields.io/badge/upstream-morpheus65535%2Fbazarr-lightgrey?style=flat-square" alt="Upstream Bazarr"></a>
  <a href="https://www.gnu.org/licenses/gpl-3.0">
    <img src="https://img.shields.io/badge/license-GPLv3-green?style=flat-square" alt="License GPLv3"></a>
</p>

---

## What's Different from Upstream Bazarr

This fork retains full upstream Sonarr/Radarr integration, language profiles, provider management, and UI, while extending the subtitle pipeline with end-to-end automation for real-world Chinese, English, and Japanese media libraries:

| Capability | Upstream Bazarr | This Fork (`finalpi/bazarr`) |
| --- | --- | --- |
| **Subtitle Timing Validation** | Saves downloaded subtitles directly; optional sync without speech verification | Offline pre-save & post-alignment validation against embedded text tracks, **5.1 center-channel (`FC`) speech VAD**, and **embedded PGS bitmap timing**; rejects unconfirmed mismatches |
| **LLM Subtitle Translation** | Basic third-party translators | Context-aware **OpenAI-compatible / Ollama** translator with 3 switchable API profiles, bilingual styled ASS, `.llm.<lang>` low-priority fallback, and local **OpenCC** Simplified → Traditional conversion |
| **Top-of-Screen Cultural Notes** | Not supported | Optional post-translation fansub note pass (`Style: Note`, top-center ASS) for puns, slang, double entendres & cultural references, with release-year grounding and cross-episode deduplication |
| **Embedded Anime ASS Cleanup** | Raw `ffmpeg` extraction | Detects embedded `ASS/SSA` streams and strips karaoke syllables, vector drawings (`\p1+`), and frame-by-frame animated signs (`\pos`/`\move`) before LLM translation |
| **Offline Semantic Cue-Guard** | Not supported | Optional local ONNX sidecar (`bazarr-cue-guard`) detects shifted/displaced EN→ZH translations with zero extra LLM cost, plus isolated single-cue recovery |
| **Chinese Subtitle Discovery** | Assrt / Zimuku | Adds **SubHD** (with manual WeChat session reuse & optional `wechat2tg` helper), optional **R3Sub**, smart ZIP/RAR/7z season pack selection, local-sibling reuse, and validated two-stage movie fallback |
| **Manual Search & Season Upload** | Single-file upload; requires profile | Per-search provider & custom keyword selector; drag-and-drop **whole-season upload** without requiring a language profile (auto-detects SC/CHS/TC/CHT/JA/KO/EN & `[01]` episode numbers) |
| **Media Server Refresh** | Plex only / basic | Built-in **Jellyfin** refresh after download, upload, sync, deletion, and translation (with serialized refresh on batch uploads) |
| **Docker Image** | Upstream LinuxServer / Hotio | Automated multi-platform **`linux/amd64` + `linux/arm64`** GHCR images (`bazarr` + `bazarr-cue-guard`) gated on regression tests |

---

## Key New Features & Enhancements

### 1. Context-Aware LLM Translation & Fansub Cultural Notes

- **OpenAI-Compatible & Ollama Translator**: Context-aware batch translation with configurable neighboring context lines, bounded output tokens, and **3 extra switchable API profiles** (endpoint, API key, model) under **Settings > Subtitles > Translating**.
- **Top-of-Screen Cultural & Wordplay Notes (Chinese ASS)**:
  - Enabled via **Settings > Subtitles > LLM Subtitle Appearance > Add top-of-screen cultural and wordplay notes (Chinese ASS)** (`translator.openai_cultural_notes`, enabled by default when Styled ASS is on).
  - Runs as a dedicated, best-effort post-translation review pass (80-cue windows) so main dialogue translation and `cue-guard` alignment are never affected; failures degrade gracefully without aborting the subtitle job.
  - Passes Sonarr/Radarr media overview and release year to avoid anachronistic references, verifies quoted terms against the source cue, deduplicates recurring wordplay stems across the episode, and renders non-overlapping top-center `Style: Note` (`Alignment=8`, `Layer=5`, `〔注〕...`) cues with a `>= 3.5s` minimum display floor. Automatically skipped for SRT and non-Chinese targets.
- **Anime Embedded ASS Dialogue Cleaning**:
  - Automatic and manual translation can extract directly from embedded text tracks (preferring the work's `originalLanguage` from Sonarr/Radarr, then English; skipping bitmap tracks like PGS/VobSub).
  - For embedded `ASS/SSA` tracks, Bazarr extracts the native ASS stream and automatically filters out vector drawing paths (`\p1+`), screen-positioned animated signs (`\pos`/`\move`), karaoke/OP/ED/Signs styles, and consecutive frame-by-frame duplicates before sending clean dialogue cues to the LLM (reducing typical anime fansub tracks from thousands of typesetting events to ~350 clean dialogue lines).
- **Styled Bilingual ASS & Local OpenCC Traditional Conversion**:
  - Generates 1080p styled `.ass` subtitles with independently customizable `Target`, `Original`, and `Note` styles plus a live preview under **Settings > Subtitles > LLM Subtitle Appearance**.
  - Streaming-friendly Chinese typography: spaces replace commas/periods (preserving decimals and abbreviations), utterance-ending `?`/`!` are trimmed, lines wrap cleanly at 48 display columns, dual speakers stay on one line with ASCII `-` markers, and English personal names keep recognizable Latin spelling while occupations/roles are translated (e.g., `Blue-Haired Lawyer` → `蓝发律师`).
  - Translates Simplified Chinese once and produces Traditional Chinese (`.zh-TW`) locally via **OpenCC**, avoiding a second LLM pass.
- **Offline Cue-Guard & Fault-Tolerant Recovery**:
  - Optional local ONNX verifier (`ghcr.io/finalpi/bazarr-cue-guard:latest`) checks EN→ZH batches for semantically shifted cues without extra LLM calls.
  - Multi-stage recovery preserves valid cues, tolerates partial duplicate or bare-number responses, splits stubborn displacement groups down to isolated single cues on the final round, and accepts validated single-cue recoveries instead of aborting an entire episode on embedding false positives.
- **Source Priority, HI Filtering & Notifications**:
  - Generated subtitles use low-priority `.llm.<lang>` filenames (`LLM` badge in UI) so Bazarr still accepts authoritative external provider subtitles later. Embedded Chinese blocks unnecessary LLM fallback, while unmarked external files are labeled `Unknown` rather than misclassified.
  - Optional manual-translation HI cue removal strips sound/music labels while preserving sung lyrics.
  - Sends Apprise notifications (including Telegram) on LLM translation completion or failure with redacted error summaries.

### 2. Offline Speech, Embedded Reference & PGS Timing Validation

- **Verify Before Saving**: Every downloaded subtitle is validated against speech timing before being saved. Failed candidates are aligned and re-verified, and rejected if timing still cannot be confirmed.
- **Multi-Source Timing References**:
  - Prefers matching embedded text tracks verified across bounded cached 2-minute windows.
  - Extracts the **5.1 center dialogue channel (`FC`)** when available for cleaner speech VAD, with single interior silent-window tolerance when outer edges are confirmed.
  - Falls back to **embedded bitmap PGS subtitle timing activity** for pure Chinese/anime subtitles when audio VAD is inconclusive.
- **Segmented Alignment & Rejection Diagnostics**: Supports measured speed drift and piecewise offsets across edit gaps, leaves already-aligned files untouched, and persists rejected candidate diagnostics for inspection in the UI.
- Fully offline — makes **zero LLM calls**. See [audio timing filter](docs/audio-timing-filter.md) and [audio timing benchmark](docs/audio-timing-benchmark.md).

### 3. Chinese Subtitle Discovery, Movie Fallback & SubHD Workflow

- **Chinese Providers & Smart Archive Selection**:
  - Adds **SubHD** and optional **R3Sub** providers alongside upstream providers, using direct-first access with automatic proxy fallback (`SUBHD_PROXY_URL` / `R3SUB_PROXY_URL`) only after HTTP 403/429 or Cloudflare challenges.
  - Injects Sonarr/Radarr alternative titles, English folder titles, and absolute anime episode numbers into searches.
  - Shared ZIP/RAR/7z archive selector prioritizes episode match (including absolute numbering), language variant (`CHS`/`CHT`/bilingual), completeness, HI/forced flags, and ASS/SRT format.
  - Built-in local-sibling reuse checks same-duration local encodes before hitting external providers.
- **Two-Stage Validated Movie Fallback**:
  - First searches candidates above the configured score threshold. If a language is still missing and timing validation is enabled, a second pass tries candidates scoring `>= 50%` with an IMDb match or matching title + year across diverse providers (up to 6 trials), saving a low-scoring subtitle **only** after timing validation positively confirms it.
- **Manual Search Enhancements**: Pick specific providers and enter custom search titles/aliases per search (for SubHD, R3Sub, Assrt, Zimuku) directly in the Manual Search dialog.
- **SubHD Manual WeChat Verification & Session Reuse**:
  - Reuse a manually verified session across downloads and container restarts via `/usr/local/bin/subhd-session.py`:
    ```bash
    docker exec -u abc bazarr python3 /usr/local/bin/subhd-session.py code SUBTITLE_ID
    # Send the displayed 6-digit code to SubHD's official WeChat account, then verify:
    docker exec -u abc bazarr python3 /usr/local/bin/subhd-session.py status SUBTITLE_ID
    ```
    Cookies are stored privately under `SUBHD_COOKIE_DIR` (default `/config/subhd-session`) and used only on `subhd.me` (never sent to archive hosts).
  - Optional operator relay (`SUBHD_NOTICE_URL` + `SUBHD_NOTICE_KEY_FILE`) sends only the 6-digit verification code (rate-limited to once per 5 minutes).
  - Optional browser verification helper (`integrations/wechat2tg/subhd-verify.{html,js,css}` + `SUBHD_WECHAT2TG_VERIFY_URL`) adds a same-origin verification link in search results for logged-in `wechat2tg` WebUI users.

### 4. Whole-Season Uploads, Source Badges & Jellyfin Refresh

- **Smart Whole-Season Upload**: Drag and drop multiple ASS/SRT files anywhere on a series page (Firefox-compatible) even without assigning a language profile. Auto-detects `SC`/`CHS`/`TC`/`CHT` markers, UTF-8 language content (Simplified/Traditional Chinese, Japanese, Korean, English), and `[01]`-style episode numbers, with inline editing before upload.
- **Source Badges**: Clearly distinguishes `MISSING`, `LLM`, `EMBEDDED`, and `Unknown` subtitle states in the UI.
- **Jellyfin Integration**: Configure server URL, API key, libraries, and immediate/async refresh under **Settings > Jellyfin**. Triggers `Default` media probing after downloads, uploads, deletions, syncs, and translations, with serialized refreshes on batch season uploads.

---

## Quick Start (Multi-Platform Docker Images)

Every push to `master` runs the regression test suite and publishes multi-platform (`linux/amd64`, `linux/arm64`) images to GitHub Container Registry:

- Main image: `ghcr.io/finalpi/bazarr:latest` (tags: `latest`, `master`, `sha-<commit>`)
- Optional offline cue-guard sidecar: `ghcr.io/finalpi/bazarr-cue-guard:latest`

Drop-in replacement for an existing LinuxServer Bazarr Compose setup (keep your existing `/config`, `/tv`, and `/movies` volume mappings):

```yaml
services:
  bazarr:
    image: ghcr.io/finalpi/bazarr:latest
    container_name: bazarr
    environment:
      - PUID=1000
      - PGID=1000
      - TZ=Asia/Shanghai
      # Optional: enable offline semantic cue-guard sidecar
      - BAZARR_CUE_GUARD_URL=http://cue-guard:8088
    volumes:
      - ./config:/config
      - /path/to/tv:/tv
      - /path/to/movies:/movies
    ports:
      - "6767:6767"
    restart: unless-stopped

  # Optional: offline EN->ZH shifted-cue verifier (no LLM calls)
  cue-guard:
    image: ghcr.io/finalpi/bazarr-cue-guard:latest
    restart: unless-stopped
```

### Detailed Documentation

- [OpenAI-Compatible Translation & Cue-Guard Setup](docs/openai-compatible-translation.md)
- [Offline Audio Timing Filter](docs/audio-timing-filter.md)
- [Audio Timing Benchmark](docs/audio-timing-benchmark.md)

---

## About Upstream Bazarr

Bazarr is a companion application to Sonarr and Radarr that manages and downloads subtitles based on your requirements. It only manages series and movies indexed in Sonarr and Radarr.

| Upstream Resource | Link |
| --- | --- |
| Upstream Repo | [morpheus65535/bazarr](https://github.com/morpheus65535/bazarr) |
| Documentation | [Wiki](https://wiki.bazarr.media) |
| Community | [Discord](https://discord.gg/MH2e2eb) |
| Support Upstream | [![Donate](https://img.shields.io/badge/Donate-PayPal-green.svg)](https://www.paypal.com/cgi-bin/webscr?cmd=_s-xclick&hosted_button_id=XHHRWXT9YB7WE&source=url) |

<details>
<summary>Supported subtitle providers (click to expand)</summary>

- Addic7ed, AnimeKalesi, Animetosho, AnimeSub.info, Assrt, AvistaZ, BetaSeries, BSplayer, CinemaZ, Embedded Subtitles, Gestdown.info, GreekSubs, GreekSubtitles, HDBits.org, Hosszupuska, Karagarga.in, Ktuvit, LegendasDivx, Legendas.net, Napiprojekt, Napisy24, Nekur, OpenSubtitles.com, OpenSubtitles.org, Pipocas.tv, Prijevodi-Online, **R3Sub (fork)**, RegieLive, Sous-Titres.eu, SubDL, subf2m.co, **SubHD (fork)**, Subs.sab.bz, Subs4Free, Subs4Series, Subsarr, Subscene, Subscenter, SubsRo, Subsunacs.net, SubSynchro, Subtis, Subtitrari-noi.ro, subtitri.id.lv, Subtitulamos.tv, SubX, Supersubtitles, Titlovi, Titrari.ro, Titulky.com, Turkcealtyazi.org, TuSubtitulo, TVSubtitles, Whisper, Wizdom, XSubs, Yavka.net, YIFY Subtitles, Zimuku.

</details>

## Screenshot

![Bazarr](screenshot/bazarr-screenshot.png?raw=true "Bazarr")

## Acknowledgements

Thanks to the upstream [Bazarr](https://github.com/morpheus65535/bazarr) team and to the folks at OpenSubtitles for their logo, which inspired Bazarr's.

## License

- [GNU GPL v3](http://www.gnu.org/licenses/gpl.html)
- Copyright 2010-2026
