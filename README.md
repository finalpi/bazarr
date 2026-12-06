<p align="center">
  <img src="frontend/public/images/logo128.png" alt="Bazarr logo" width="96">
</p>

<h1 align="center">Bazarr</h1>

<p align="center">
  A companion application to Sonarr and Radarr that manages and downloads subtitles based on your requirements.
</p>

<p align="center">
  <a href="https://github.com/morpheus65535/bazarr/issues">
    <img src="https://img.shields.io/github/issues/morpheus65535/bazarr.svg?style=flat-square" alt="GitHub issues"></a>
  <a href="https://github.com/morpheus65535/bazarr/stargazers">
    <img src="https://img.shields.io/github/stars/morpheus65535/bazarr.svg?style=flat-square" alt="GitHub stars"></a>
  <a href="https://hub.docker.com/r/linuxserver/bazarr/">
    <img src="https://img.shields.io/docker/pulls/linuxserver/bazarr.svg?style=flat-square" alt="Docker pulls - linuxserver"></a>
  <a href="https://hub.docker.com/r/hotio/bazarr/">
    <img src="https://img.shields.io/docker/pulls/hotio/bazarr.svg?style=flat-square" alt="Docker pulls - hotio"></a>
  <a href="https://github.com/finalpi/bazarr/actions/workflows/docker-publish.yml">
    <img src="https://github.com/finalpi/bazarr/actions/workflows/docker-publish.yml/badge.svg?branch=master" alt="Enhanced Docker image build"></a>
  <a href="https://discord.gg/MH2e2eb">
    <img src="https://img.shields.io/badge/discord-chat-MH2e2eb.svg?style=flat-square" alt="Discord"></a>
</p>

## About

Bazarr is a companion application to Sonarr and Radarr. It manages and downloads subtitles based on your requirements. You define your preferences by TV show or movie, and Bazarr takes care of everything for you.

Bazarr does not scan your disk to detect series and movies. It only manages the series and movies that are indexed in Sonarr and Radarr.

## Enhanced subtitle workflow in this fork

This is a fork of [upstream Bazarr](https://github.com/morpheus65535/bazarr).
It retains upstream Sonarr/Radarr integration, language profiles, subtitle management,
and the standard provider and translation interfaces. The changes in this fork are
focused on speech-timing validation, embedded-track and manual translation,
Chinese subtitle discovery, season uploads, Jellyfin refresh, and a published
multi-platform Docker image. The list below describes the added or modified behavior;
it is not a list of upstream Bazarr features.

The `master` branch and its Docker image extend Bazarr with a subtitle workflow designed for mixed-language TV and anime libraries:

- Validate downloaded subtitles against speech timing before saving them. A failed subtitle is aligned first and then validated again; it is rejected when the aligned result still does not match.
- Prefer a matching embedded subtitle track as the synchronization reference, with audio timing available as the fallback.
- Timing verification now checks the complete eligible embedded English SRT track in bounded cached windows, even when the waveform score passes. Every dialogue-bearing two-minute region must have matching content; mismatched or incomplete reference evidence cannot be overridden by a good global audio score. Waveform-only validation requires support from every informative sample.
- Full-dialogue alignment supports measured speed changes and piecewise offsets across identifiable subtitle-free edit gaps. Alternating matched cues are withheld from fitting and checked locally, then the serialized result is checked again. Already aligned subtitles remain unchanged. Uncertain cuts, insufficient regional coverage and verification timeouts are reported as unconfirmed and leave existing subtitles intact.
- This automatic path is offline and makes no LLM calls. Cross-language semantic matching, PGS OCR and arbitrary external reference selection are not automatically enabled; those cases may still require manual review. The previous one-off season-repair scripts are not used as an automatic acceptance rule.
- Extract embedded text subtitle tracks for translation. The work's original-language track is preferred, followed by English.
- Download the original-language subtitle when no usable embedded or external source exists. Sonarr/Radarr `originalLanguage` metadata is used, so Japanese works request and retain `ja` subtitles.
- Translate with Ollama or any OpenAI-compatible API using neighboring cues for context, bilingual output, and low-priority `.llm.<language>` filenames. Manual translation offers the languages enabled in Bazarr's language settings. All targets use the same display-width line wrapping and ASS layout; Chinese targets retain the punctuation cleanup described below.
- Save three additional OpenAI-compatible API profiles and switch the active endpoint, API key, and model together from **Settings > Subtitles > Translating**. The original fields remain available as the Default profile.
- Label external subtitles without a language suffix as Unknown instead of guessing from mixed-language content. Automatic LLM translation ignores Unknown files and prefers an embedded original-language or English subtitle track. Legacy subtitle encodings such as GB18030 are detected when a marked source is translated manually.
- Allow manual translation directly from a displayed embedded text subtitle track. Bazarr extracts the selected stream to its cache before translation; other external-subtitle tools remain disabled for embedded tracks.
- Manual translation can optionally omit hearing-impaired cues. The option is off by default: obvious sound and music-playing descriptions are removed from a disposable source copy, while sung lyrics are kept for translation. The OpenAI-compatible model is instructed to omit only cues without speech or lyrics. The original source and automatic translation remain unchanged; the translated subtitle is saved without an HI tag.
- Label subtitle badges by source where needed: `MISSING` for unmet language requirements, `LLM` for generated fallback subtitles, and `EMBEDDED` for video subtitle tracks.
- For Simplified and Traditional Chinese, replace commas and periods with spaces (preserving decimals and abbreviations) and omit utterance-ending question marks and exclamation marks; keep internal punctuation, quotes, and ellipses. Other target languages keep their own punctuation. All targets wrap at natural boundaries using the same 48-column display width (wide characters count as two). Two speakers in one cue keep separate ASCII `-` markers on the same line. The default 1080p bilingual style retains a larger translated line above the smaller original line.
- Prompt the model to retain recognizable Latin spelling for actual personal names in English source subtitles, while translating descriptive role labels and occupations (for example, `Blue-Haired Lawyer` becomes `蓝发律师`). Other sources use consistent established target-language names. This is a translation preference rather than a rejecting name validator.
- Series subtitle upload works without assigning a language profile first. Multiple files can be dropped anywhere on the series page using a browser-independent document drop handler, including Firefox on Windows. The form detects common filename markers such as `SC`/`CHS`, `TC`/`CHT`, and inspects UTF-8 subtitle text for simplified Chinese, traditional Chinese, Japanese, Korean, or English. It also maps unambiguous `[01]`-style episode numbers and lets every detected language or episode be corrected before upload. Without a profile, manually uploaded ASS/SRT files keep their original format while being renamed to Bazarr's standard media-language filename.
- Chinese subtitle discovery adds SubHD and optional R3Sub providers. SubHD uses the current temporary-cookie download flow with trusted-host validation, mirror search, jittered rate limiting, bounded retries, and a direct-first `SUBHD_PROXY_URL` fallback retained only after HTTP 403/429 throttling. R3Sub uses an authenticated account for Taiwan official subtitle releases; when `R3SUB_PROXY_URL` is set, it still tries direct access first and only keeps the dedicated proxy after a Cloudflare HTTP 403 challenge.
- Sonarr/Radarr alternative titles and absolute episode numbers are injected into provider searches without extra LLM calls. ZIP/RAR/7z packs use a shared selector that first matches season/episode (including absolute anime numbering), then language, completeness, HI/forced flags, and ASS/SRT format. A built-in local-sibling provider can reuse subtitles from another same-duration encode before making network requests; downloaded candidates still pass the existing audio validation.
- Translation recovery retains valid absolute-indexed cues and retries only missing or invalid cues in progressively smaller batches, preserving scene context. Incomplete relative numbering and duplicate IDs are rejected to prevent misassigned translations. Failures report missing IDs and the model's finish reason without logging dialogue or API credentials.
- An optional local cue guard checks English-to-Chinese translations for meaning shifted to adjacent cues even when every ID is present. It makes no LLM calls and retries only flagged cues, with short nearby context. See [cue-guard setup](docs/openai-compatible-translation.md#detecting-shifted-translations-offline).
- Target-language and personal-name preferences are prompt-only: English output is not rejected by a language heuristic or sent through an extra LLM review. Structural checks still recover missing cue indices without retranslating valid cues.
- Scene context has no output indices. If a model still returns known context indices alongside requested absolute indices, only the requested cues are retained. Unknown or duplicate indices are rejected; context output is never used to infer shifted numbering.
- Translate Simplified Chinese once and create Traditional Chinese locally with OpenCC, avoiding a second LLM request.
- Save LLM subtitles as styled ASS files with separate `Target` and `Original` styles for every language. The defaults put larger bold yellow translated text above smaller white original text; both styles and the bottom margin can be adjusted independently with a live preview under **Settings > Subtitles > LLM Subtitle Appearance**. Existing appearance settings are reused for the translated style.
- Send configured Apprise notifications, including Telegram, when an LLM translation completes or fails. Success messages include the target language, model, and output filename; failure messages include a short redacted reason.
- Notify Jellyfin after subtitle downloads, uploads, deletions, synchronization, and translations. Configure the Jellyfin server, API key, libraries, and immediate or asynchronous refresh under **Settings > Jellyfin**. Immediate refresh uses `Default` media probing so newly created external subtitles are enumerated; manual season uploads serialize episode refreshes with a short interval because Jellyfin may acknowledge concurrent requests while skipping some subtitle scans.

Provider subtitles remain authoritative. LLM subtitles are retained as a fallback and do not stop Bazarr from searching for a matching provider subtitle. Embedded Chinese prevents an unnecessary LLM translation, but it does not count as an external downloaded Chinese subtitle.

Detailed behavior and benchmark notes are available in [audio timing filter](docs/audio-timing-filter.md), [audio timing benchmark](docs/audio-timing-benchmark.md), and [OpenAI-compatible translation](docs/openai-compatible-translation.md).

## Enhanced Docker image

Movie auto-search tries candidates above the configured metadata score first. For a missing
language with timing validation enabled, a second pass can try candidates scoring at least
50% with an IMDb match or a matching title and year. It tries the best eligible result from
each provider before returning to the next result from the same source, with at most six
downloads per missing language. A low-scoring candidate is saved only after the timing
validator positively confirms it. Upgrades and explicit minimum scores retain their threshold.
For SubHD movies, absent edition or streaming-service information earns no points. Movie
identity uses parsed release titles, known film aliases and release years.

SubHD can reuse a manually verified session across downloads and container restarts.
On the enhanced image, request a code with
`docker exec -u abc bazarr python3 /usr/local/bin/subhd-session.py code SUBTITLE_ID`.
Send the displayed digits to the official account named on the download page, then run
`docker exec -u abc bazarr python3 /usr/local/bin/subhd-session.py status SUBTITLE_ID`.
After it prints `Verified`, retry the download. The private Netscape cookie jar is stored under
`SUBHD_COOKIE_DIR` (default `/config/subhd-session`). Each download uses a temporary copy on
`subhd.me`, including when search found the ID on a mirror. Archive hosts receive no session cookie.

For a private notification relay, optionally set `SUBHD_NOTICE_URL` to the relay's
`/api/open/official/send` endpoint and `SUBHD_NOTICE_KEY_FILE` to a private file
containing its API key. Use this only with a relay where `name` is a notification
title and delivery is to the operator. When SubHD requires verification, the
notification body contains only the six-digit code. Send it to the official
account yourself. Bazarr limits the relay to one attempt per five minutes for
the shared session.

SubHD may ask the viewer to send a number to its WeChat official account. An optional
manual verification link in movie and episode search results opens a same-origin
helper on wechat2tg. Serve the three `integrations/wechat2tg/subhd-verify.{html,js,css}`
assets in the wechat2tg WebUI static directory and set `SUBHD_WECHAT2TG_VERIFY_URL`
on Bazarr to the full URL of that HTML page. The helper requires the logged-in
wechat2tg WebUI and its `/api/open/official` routes. Enter the number from the
official SubHD download page and click Send. The helper looks up the exact followed
account and sends only the typed digits. Return to the same SubHD browser tab to
download, then use Bazarr Upload. Browser verification does not authorize a
separate Bazarr background download session.

Every push to `master` publishes a multi-platform image for `linux/amd64` and `linux/arm64` to GitHub Container Registry:

```bash
docker pull ghcr.io/finalpi/bazarr:latest
```

Use it in an existing LinuxServer Bazarr Compose file by changing only the image:

```yaml
services:
  bazarr:
    image: ghcr.io/finalpi/bazarr:latest
    container_name: bazarr
    volumes:
      - ./config:/config
      - /path/to/tv:/tv
      - /path/to/movies:/movies
    ports:
      - "6767:6767"
    restart: unless-stopped
```

Available tags are `latest`, `master`, and `sha-<commit>`. Keep the existing `/config`, `/tv`, and `/movies` mappings when replacing another LinuxServer Bazarr image. The first workflow run creates the GHCR package; its visibility must be public for anonymous pulls.

## Links

| Resource         | Link                                                            |
| ---------------- | --------------------------------------------------------------- |
| Documentation    | [Wiki](https://wiki.bazarr.media)                               |
| Support          | [Discord](https://discord.gg/MH2e2eb)                           |
| Bug reports      | [GitHub Issues](https://github.com/morpheus65535/bazarr/issues) |
| Feature requests | [Feature Upvote](http://features.bazarr.media)                  |

## Support the project

At the request of some users, here is a way to show appreciation for the efforts made in the development of Bazarr:

[![Donate](https://img.shields.io/badge/Donate-PayPal-green.svg)](https://www.paypal.com/cgi-bin/webscr?cmd=_s-xclick&hosted_button_id=XHHRWXT9YB7WE&source=url)

## Major features

- Support for major platforms: Windows, Linux, macOS, Raspberry Pi, etc.
- Automatically add new series and episodes from Sonarr.
- Automatically add new movies from Radarr.
- Series- and movie-based subtitle language configuration.
- Scan your existing library for internal and external subtitles and download any missing ones.
- Keep a history of what was downloaded, from where, and when.
- Manual search to download subtitles on demand. The episode **Manual Search** and movie **Manual** dialogs let you choose providers for one search and enter a custom title or alias for SubHD, R3Sub, Assrt, and Zimuku. Keep **All enabled providers** checked and the keyword blank to use automatic matching, then choose a returned candidate to download. Downloads still pass subtitle parsing and audio timing validation.
- Upgrade previously downloaded subtitles when a better one is found.
- Delete external subtitles from disk.
- Support for 184 subtitle languages, including forced/foreign subtitles depending on providers.
- A beautiful UI based on Sonarr.

## Supported subtitle providers

- Addic7ed
- AnimeKalesi
- Animetosho (requires AniDb HTTP API client described [here](https://wiki.anidb.net/HTTP_API_Definition))
- AnimeSub.info
- Assrt
- AvistaZ, CinemaZ (Get session cookies using method described [here](https://github.com/morpheus65535/bazarr/pull/2375#issuecomment-2057010996))
- BetaSeries
- BSplayer
- Embedded Subtitles
- Gestdown.info
- GreekSubs
- GreekSubtitles
- HDBits.org
- Hosszupuska
- Karagarga.in
- Ktuvit (Get `hashed_password` using method described [here](https://github.com/XBMCil/service.subtitles.ktuvit))
- LegendasDivx
- Legendas.net
- Napiprojekt
- Napisy24
- Nekur
- OpenSubtitles.com
- OpenSubtitles.org (VIP users only)
- Pipocas.tv
- Prijevodi-Online
- RegieLive
- Sous-Titres.eu
- SubDL
- subf2m.co
- Subs.sab.bz
- Subs4Free
- Subs4Series
- Subsarr (self-hosted, requires [slimcdk/subsarr](https://github.com/slimcdk/subsarr))
- Subscene
- Subscenter
- SubsRo
- Subsunacs.net
- SubSynchro
- Subtis
- Subtitrari-noi.ro
- subtitri.id.lv
- Subtitulamos.tv
- SubX
- Supersubtitles
- Titlovi
- Titrari.ro
- Titulky.com
- Turkcealtyazi.org
- TuSubtitulo
- TVSubtitles
- Whisper (requires [ahmetoner/whisper-asr-webservice](https://github.com/ahmetoner/whisper-asr-webservice))
- Wizdom
- XSubs
- Yavka.net
- YIFY Subtitles
- Zimuku

## Screenshot

![Bazarr](screenshot/bazarr-screenshot.png?raw=true "Bazarr")

## Acknowledgements

Thanks to the folks at OpenSubtitles for their logo, which inspired ours.

## License

- [GNU GPL v3](http://www.gnu.org/licenses/gpl.html)
- Copyright 2010-2026
