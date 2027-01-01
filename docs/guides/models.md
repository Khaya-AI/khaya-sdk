# Choosing a Model

Translation and text-to-speech each have a newer model you can opt into:
`pra-mt` adds custom terms and direct pairs, and `volta-tts` adds a new voice
and tone marks. Speech recognition has one model, `birim-asr`, whose newer
version adds key terms and more languages without you choosing anything.

| Service | Default | Newer model | What it adds |
|---------|---------|-------------|--------------|
| Translation | per-pair models (12 languages, each paired with English) | `pra-mt` | 42 languages, any two paired directly, [custom terms](translation.md#custom-terms) |
| Speech recognition | `birim-asr` | none: its newer version is the default | [Key terms](asr.md#key-terms), Lingala, Luganda, Fula and Kposo |
| Text-to-speech | `multi` (16 kHz) | `volta-tts` (24 kHz) | A fourth Twi voice, [tone marks](tts.md#tone-marks), more languages, numbers read aloud |

The newer models are **opt-in**: you get one only by passing `model`. The SDK
has no default model of its own. Without `model` it sends none, and the API
picks its default.

```python
khaya.translate("Ina kwana?", "hau-yor", model="pra-mt")
khaya.transcribe("call.wav", "twi", model="birim-asr", key_terms=["Kasapreko"])
khaya.synthesize("Akwaaba", "twi", "female_high", model="volta-tts")
```

## When the defaults change

Khaya expects to make the newer models the API's defaults later, on an
announced timeline. Because the SDK sends no `model` unless you pass one, your
calls will then use the newer models with no SDK upgrade and no code change.

What can differ for calls without `model`:

- The audio: `volta-tts` returns 24 kHz audio rather than 16 kHz, and WAV from
  the API is 32-bit float either way.
- The voices: they depend on the model and language (see [Voices](tts.md#voices)).
- The wording of translations and transcripts.

To see which model answered, check `result.model`. Translation and TTS name
the model only when you passed one, so to keep a fixed model, or to confirm it,
pass `model` explicitly, for example `model="multi"` for today's voice model.
A model name does not fix the version: updates under the same name still reach
you.

Translation's per-pair models have names too, such as `en-tw` for `eng-twi`:

```python
result = khaya.translate("Good morning", "eng-twi", model="en-tw")
print(result.model)  # "en-tw@v0.51"
```

`khaya.models("translation")` does not list them, but an unknown name fails with
`UNSUPPORTED_MODEL` and a message that does. Names can change, so handle that
error if you pin one.

`khaya.models(service).default` tells you the current default. The SDK
changelog will note the switch when it is announced.

## Listing models, languages and voices

Ask the API rather than hard-coding names; they change between releases.

```python
khaya.models("tts")
# ModelCatalogue(models=['multi', 'volta-tts'], default='multi')

khaya.models("translation").default   # None: the model depends on the pair

[language.code for language in khaya.languages("translation", model="pra-mt")]
# ['eng', 'hau', 'ibo', 'twi', 'yor', ...]

khaya.speakers("twi", model="volta-tts")
# ['female', 'female_high', 'male_low', 'male_high']
```

`languages()` returns `Language` entries with `.code` and `.name` for every
service, although the three services report them in different shapes. Each
method has an async twin: `amodels()`, `alanguages()`, `aspeakers()`.

These calls do not check your API key. The API answers them for any key, so a
wrong one first fails on `translate()`, `transcribe()` or `synthesize()`.

## Which model answered

Every result has a `model`, such as `"pra-mt@1"` or `"birim-asr@1"`. Treat it
as a label: the version after `@` changes with each release.

```python
result = khaya.translate("Good morning", "eng-twi", model="pra-mt")
print(result.model)  # "pra-mt@1"
```

`model` is `None` when the response does not say. Translation and TTS name the
model only when you asked for one; ASR always names it.

## When a model is not confirmed

An API deployment that does not support choosing a model (an older one, or a
proxy in between that strips fields) drops `model` and answers with its
default, still with HTTP 200. The SDK notices: when you pass `model` and the
response does not confirm it, `result.model` is `None` and the `khaya` logger
warns:

```
WARNING khaya.services.metadata: Could not confirm model 'volta-tts': the response
names no model. This API environment may not support choosing a model, ...
```

The same applies to `audio_format`: if you asked for MP3 and got WAV,
`result.audio_format` says `"wav"` and a warning is logged. The SDK never raises
for these, so check them yourself where it matters:

```python
result = khaya.synthesize(text, "twi", model="volta-tts")
if result.model is None:
    ...  # the default voice model answered
```

Two things the SDK cannot detect: ASR key terms and translation custom terms
that the model chose not to apply. Both are best effort.
