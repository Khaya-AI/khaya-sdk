# Speech Recognition (ASR)

Transcribe spoken audio to text using `transcribe()` or `atranscribe()`.

## Basic usage

```python
from khaya import KhayaClient

with KhayaClient(api_key) as khaya:
    result = khaya.transcribe("recording.wav", "twi")
    print(result.text)  # "me ho yɛ"
```

The second argument is the **language code** of the spoken language in the audio.

`transcribe()` returns a `TranscriptionResult` with:

| Attribute | Type | Description |
|-----------|------|-------------|
| `text` | `str` | The transcribed string |
| `language` | `str` | Language code of the audio (e.g. `"twi"`) |
| `warnings` | `list[str]` | Advisories from the API, e.g. a legacy language code (see below) |
| `timings` | `Timings \| None` | Word or segment offsets when `timestamps` is set, else `None` |
| `model` | `str \| None` | The model that answered, e.g. `"birim-asr@2"`, or `None` if the response does not say |

## Audio from memory

`transcribe()` also takes the audio itself, so an upload held in memory needs
no temporary file. Pass `bytes` or a file object opened in binary mode:

```python
# bytes, e.g. from a web upload
result = khaya.transcribe(uploaded.read(), "twi")

# an open file or io.BytesIO
with open("recording.wav", "rb") as f:
    result = khaya.transcribe(f, "twi")
```

A `pathlib.Path` works too. Empty audio raises `ASRTranscriptionError` before
any request is sent.

## Warnings from the API

The API flags deprecated language codes. Those advisories arrive on
`result.warnings` and are also logged at `WARNING`:

```python
result = khaya.transcribe("recording.wav", "tw")
print(result.warnings)
# ["Language code 'tw' is a legacy code. Please update to 'twi' (ISO 639-3)..."]
```

An empty list means the API had nothing to say. Prefer the ISO 639-3 codes and
you will not see these.

## Word and segment timings

Pass `timestamps` to get alignment data — useful for subtitles, or for lining
a transcript up against the audio:

```python
result = khaya.transcribe("recording.wav", "twi", timestamps="word")

for word in result.timings.words:
    print(f"{word.start:.2f}-{word.end:.2f}  {word.word}")
#  0.00-0.12  Me
#  0.12-0.26  ho
#  0.26-0.52  yɛ.
```

`timestamps="segment"` populates `result.timings.segments` instead, each with
`text`, `start` and `end`. Offsets are in seconds. Without `timestamps`,
`result.timings` is `None`.

Uses: subtitles, search inside recordings, highlighting words during playback.

Asking for word timestamps can change the transcript slightly (for example a
few extra words at the end), so do not assume the text matches a plain request.

## Key terms

`key_terms` lists words likely to be spoken, so the model spells them
correctly: brand, product, place and customer names in call-centre recordings,
voice notes and forms.

```python
result = khaya.transcribe(
    "call.wav",
    "twi",
    model="birim-asr",
    key_terms=["Kasapreko", "Fan Milk", "Melcom"],
)
# without key terms: "kasapireko ne fine milk"
# with them:         "Kasapreko ne Fine Milk wɔ Melcom"
```

!!! warning "Needs the new Khaya services"
    Key terms and the new ASR languages are not on production yet. Until they
    are, the API may ignore them without an error.

- **Best effort.** Terms are hints, not guarantees, and nothing tells you when
  one was not used.
- **Order matters.** Only about 25 terms fit the model's prompt, so put the
  most important first.
- **Limits.** At most 100 terms of 64 characters each. The SDK checks this
  before uploading: over the limit, the gateway drops the connection mid-upload
  instead of answering, which would surface as an unhelpful connection error.
- Pass a list. A bare string is rejected rather than sent letter by letter.

## Choosing a model

ASR has one model today, `birim-asr`, so `model` is optional; read
`result.model` to see which version answered (e.g. `"birim-asr@2"`). The version after `@` changes with each release, so treat it as a
label. See [Choosing a Model](models.md).

## Supported languages

38 languages — see the [language reference](../languages.md#asr-languages).
Lingala (`lin`), Luganda (`lug`), Fula (`ful`) and Kposo (`kpo`) need the new
ASR service. ASR and TTS use different codes for some languages, so check the
right table, or ask the API with `khaya.languages("asr")`.

## Audio requirements

- **Format:** WAV (`.wav`)
- **Encoding:** PCM (uncompressed)
- **Sample rate:** 16 kHz recommended
- **Channels:** Mono

Convert to the correct format with ffmpeg if needed:

```bash
ffmpeg -i input.mp3 -ar 16000 -ac 1 output.wav
```

## Saving the transcript

```python
with KhayaClient(api_key) as khaya:
    result = khaya.transcribe("speech.wav", "twi")
    with open("transcript.txt", "w") as f:
        f.write(result.text)
```

## Error handling

```python
from khaya.exceptions import ASRTranscriptionError, AuthenticationError, APIError

try:
    result = khaya.transcribe("speech.wav", "twi")
except ASRTranscriptionError as e:
    # The file is not found, the audio is empty, or an option is malformed
    print(f"Transcription error: {e.message}")
except AuthenticationError:
    print("Check your API key.")
except APIError as e:
    print(f"API error {e.status_code}: {e.message}")
```

See [Error Handling](error-handling.md) for the full exception reference.
