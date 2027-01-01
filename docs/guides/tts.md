# Text-to-Speech (TTS)

Convert text to spoken audio using `synthesize()` or `asynthesize()`, or
receive it as it is generated with `synthesize_stream()`.

## Basic usage

```python
from khaya import KhayaClient

with KhayaClient(api_key) as khaya:
    result = khaya.synthesize("Maakye", "twi")
    result.save("output.wav")
```

`synthesize()` returns a `SynthesisResult` with:

| Attribute | Type | Description |
|-----------|------|-------------|
| `audio` | `bytes` | Raw audio bytes |
| `audio_format` | `str \| None` | `"wav"`, `"mp3"` or `"ogg"`, read from the response |
| `model` | `str \| None` | The model that answered, or `None` if the response does not say |
| `save(path)` | method | Write the audio to a file |

!!! note
    Most codes are shared with ASR, but not all: Konkomba (Likpakpaanl) is
    `"xon_likpakpaanl"` for ASR and `"xon"` for TTS.

## Supported languages

32 languages on the default model — see the
[language reference](../languages.md#tts-languages). `volta-tts` adds Buli,
Kinyarwanda and Lingala. Ask the API with `khaya.languages("tts", model=...)`.

## Choosing a model

`volta-tts` is the newer voice model: 24 kHz audio (the default `multi` is
16 kHz), a fourth Twi voice and tone marks. It also reads numbers and some
abbreviations aloud and restores missing Yoruba tone marks on its own.

```python
result = khaya.synthesize("Akwaaba. Wo ho te sɛn?", "twi", model="volta-tts")
print(result.model)  # "volta-tts@1"
```

!!! warning "Numbers on the default model"
    `multi` skips or garbles digits: "Wo credits yɛ 500." can lose the amount,
    with no error or warning. For amounts, dates and phone numbers, use
    `volta-tts` or spell the number out in words.

## Voices

Pass `speaker` to choose a voice. Voices depend on the model and the language:

| Model | Language | Voices |
|-------|----------|--------|
| `multi` | all | `male_low`, `male_high`, `female` |
| `volta-tts` | Twi | `female`, `female_high`, `male_low`, `male_high` |
| `volta-tts` | Meru | `female`, `male_low`, `male_high` |

```python
result = khaya.synthesize("Maakye", "twi", speaker="female_high", model="volta-tts")
```

List them for any language with `khaya.speakers("twi", model="volta-tts")`.
The SDK does not check the voice; the API rejects an unknown one with
`INVALID_SPEAKER` and names the valid ones:

```python
from khaya import BadRequestError

try:
    khaya.synthesize("Maakye", "twi", speaker="robot")
except BadRequestError as e:
    print(e.detail_codes)  # ['INVALID_SPEAKER']
    print(e)               # ... speaker_id: ... valid voices ...
```

## Tone marks

With `tone_marks=True`, `volta-tts` reads typed tone marks (á high, à low) in
Twi, Ewe, Ga and Yoruba, and reads words inside `{ }` as English. Use it to fix
a mispronounced name or word, for language teaching, or for scripts that mix in
English words.

```python
result = khaya.synthesize(
    "Pàpá nó rèkɔ́ { office } no", "twi", model="volta-tts", tone_marks=True
)
```

Other models reject it with `TONE_MARKS_UNSUPPORTED`. Off by default.

## Audio formats

Pass `audio_format="mp3"` or `"ogg"` for smaller files on mobile and the web.
The default is WAV.

```python
result = khaya.synthesize("Maakye", "twi", audio_format="mp3")
result.save("maakye.mp3")
```

| Format | What you get |
|--------|--------------|
| WAV | **32-bit float.** Python's built-in `wave` module cannot read it; use `soundfile` |
| MP3 | Sent as `audio/mp3`; `result.audio_format` is `"mp3"` |
| OGG | Sent as `audio/ogg` |

If the API returns a different format from the one you asked for (an
environment without format support returns WAV), `result.audio_format` says so
and the SDK logs a warning.

## Streaming

`synthesize_stream()` takes the same arguments and gives you the audio while it
is generated, so playback can start sooner: in one test the first audio arrived
after 0.5 s instead of 1.5 s. It also accepts longer text (on `volta-tts`, up to
50,000 characters as WAV or MP3, against 3,000 otherwise). Use it for voice
assistants and long narration.

```python
with khaya.synthesize_stream(text, "twi", model="volta-tts", audio_format="mp3") as stream:
    print(stream.model, stream.audio_format)  # known before the first chunk
    for chunk in stream:
        player.feed(chunk)
```

Or write it to a file:

```python
with khaya.synthesize_stream(text, "twi", model="volta-tts") as stream:
    stream.save("narration.wav")
```

How it behaves:

- The request is sent when the `with` block opens (or at the first iteration),
  so API errors such as `TEXT_TOO_LONG` are raised there, before any audio.
- Failures before the audio starts are retried like any request. **Nothing is
  retried once audio arrives**: a dropped connection mid-stream raises
  `APIConnectionError` (or `APITimeoutError`) saying how many bytes arrived.
- `timeout` bounds the wait for the first chunk and between chunks, not the
  whole stream, so long text is not cut off.
- Leaving the `with` block, breaking out of the loop inside it, or cancelling
  an async task closes the connection.
- A stream can be read once.

Use WAV or MP3 for streaming. OGG is accepted but arrives in one piece.

!!! warning "Do not feed WAV chunks straight to a PCM player"
    The first chunk carries the WAV header, and a chunk can end halfway through
    a 16-bit sample, which turns the rest into noise. Stream MP3 to a decoder,
    as above, or remove the header and hold back an odd final byte until the
    next chunk.

!!! note "Streamed WAV headers"
    Streamed WAV is 16-bit PCM, and its header is sent before the length is
    known, so both size fields hold the placeholder `0xFFFFFFFF`. `save()`
    writes the real sizes once the audio is in, so the file plays everywhere.
    If you collect the chunks yourself, some players will reject the file
    until the sizes are fixed; prefer `save()`.

The async version is the same with `async with` and `async for`:

```python
async with khaya.asynthesize_stream(text, "twi", audio_format="mp3") as stream:
    async for chunk in stream:
        player.feed(chunk)
```

## Playing audio directly

Use any audio library to play back without saving to disk:

```python
# with sounddevice + soundfile
import io
import soundfile as sf
import sounddevice as sd

with KhayaClient(api_key) as khaya:
    result = khaya.synthesize("Maakye", "twi")
    data, samplerate = sf.read(io.BytesIO(result.audio))
    sd.play(data, samplerate)
    sd.wait()
```

## Synthesizing longer text

Without streaming, the API has a per-request character limit (3,000 on
`volta-tts`; over it, `TEXT_TOO_LONG`). Stream instead, or split into
sentences.

Each call returns a complete WAV file. Concatenating the bytes does **not**
work — the first header declares only the first chunk's length. Decode the
parts and write a single stream:

```python
import io
import re

import numpy as np
import soundfile as sf

def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]

with KhayaClient(api_key) as khaya:
    parts = [khaya.synthesize(chunk, "twi").audio for chunk in split_sentences(long_text)]

frames = []
samplerate = None
for part in parts:
    data, samplerate = sf.read(io.BytesIO(part))
    frames.append(data)

sf.write("output.wav", np.concatenate(frames), samplerate)
```

`soundfile` is not an SDK dependency: `pip install soundfile`.

## Error handling

```python
from khaya.exceptions import APIError, AuthenticationError, BadRequestError, TTSGenerationError

try:
    result = khaya.synthesize("Maakye", "twi", model="volta-tts", tone_marks=True)
except TTSGenerationError as e:
    # Empty text or language, an option of the wrong type, or a non-audio response
    print(f"TTS error: {e.message}")
except BadRequestError as e:
    print(e.detail_codes)  # e.g. ['TONE_MARKS_UNSUPPORTED']
except AuthenticationError:
    print("Check your API key.")
except APIError as e:
    print(f"API error {e.status_code}: {e.message}")
```

See [Error Handling](error-handling.md#validation-codes) for every code.
