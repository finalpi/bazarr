# OpenAI-Compatible Subtitle Translation

Bazarr can translate subtitles through an OpenAI-compatible chat-completions API.
This supports a local Ollama server and OpenAI's GPT API with the same translator.

## Configuration

Select **OpenAI Compatible (Ollama / GPT)** under Settings > Subtitles >
Translating. For Ollama running on the Docker host, use:

```text
Base URL: http://host.docker.internal:11434/v1
Model: translategemma:12b
API key: (empty)
```

For OpenAI, use `https://api.openai.com/v1`, an API model name, and an OpenAI
API key. A ChatGPT subscription does not itself provide API access.

Each request translates a target batch and includes configurable neighboring
cues as read-only context. The response must contain every requested numeric cue
index exactly once. Missing, extra, duplicate or empty translations cause a retry;
after three failures no partial output is installed. Output is written to a
temporary file and atomically moved into place only after the whole subtitle is
translated.

The request also applies a batch-sized output-token limit so verbose local models
cannot generate indefinitely and block all later translation batches.

## Detecting shifted translations offline

Some models return every cue ID but put the meaning of one cue under the next ID.
Enable the optional local cue guard for English to Simplified or Traditional Chinese.
It compares each translation with its own source and nearby source cues, then returns
only IDs with strong evidence of displacement. Bazarr retries those IDs in batches of
at most eight with at most four nearby cues on either side. Valid translations are kept.
An ordinary successful batch still uses one translation API request. Existing subtitle
files are unaffected until a new translation is requested.

Add the guard to the same Docker Compose project as Bazarr. No host port is needed.

```yaml
services:
  bazarr:
    environment:
      BAZARR_CUE_GUARD_URL: http://cue-guard:8088
  cue-guard:
    image: ghcr.io/finalpi/bazarr-cue-guard:latest
    restart: unless-stopped
```

For a local build, use `docker build -t ghcr.io/finalpi/bazarr-cue-guard:latest docker/cue-guard`.
The multilingual encoder is built into the image from pinned, checksum-verified assets.
Inference runs on the local CPU and does not use a chat API. Scores are only used to
detect likely neighboring cue shifts. They cannot verify every idiom or translation
choice. When the guard is unavailable, Bazarr logs this and uses its usual structural
checks. Other language pairs and subtitle translators are unaffected.

## Output

The translator preserves cue timestamps and uses the same display-width line
wrapping for every target language. Simplified and Traditional Chinese replace
commas and periods with spaces and omit utterance-ending question marks and
exclamation marks; other target languages retain their punctuation.
Styled bilingual ASS output creates separate `Target` and `Original` styles and
two same-time events for each cue. The default presentation uses larger bold
pale-yellow translated text above smaller regular white original text,
with black outlines and no shadow. Both styles can be adjusted independently under
**Settings > Subtitles > LLM Subtitle Appearance**. Plain SRT bilingual output
continues to write the original text followed by the translation in each cue. The model is
never asked to invent or redistribute timestamps.

## Automatic Mode

Enable **Automatically translate English when Chinese subtitles are missing**.
After an English subtitle has been downloaded and processed, Bazarr queues a
translation only if all of these conditions hold:

- the source subtitle is English and is not forced;
- neither simplified nor traditional Chinese is indexed as an external or
  embedded subtitle;
- the expected Chinese output file does not already exist.

Automatic mode uses the currently selected translator. With the OpenAI-compatible
translator it produces the same context-aware, optionally bilingual output as a
manual translation. Existing libraries are not swept when the switch is enabled;
the trigger applies when a new English download completes.
