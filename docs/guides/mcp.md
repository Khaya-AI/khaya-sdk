# MCP Server

Khaya ships an [MCP](https://modelcontextprotocol.io) server, which puts
translation, speech recognition and text-to-speech inside AI clients such as
Claude Desktop, Claude Code and Cursor as callable tools.

You ask the assistant to translate something into Twi; it calls the Khaya API.
No code required.

## Install

```bash
pip install khaya[mcp]
```

The extra is separate because `mcp` pulls in a web stack the SDK itself does
not need. A plain `pip install khaya` stays lean.

## Configure your client

```json
{
  "mcpServers": {
    "khaya": {
      "command": "khaya-mcp",
      "env": { "KHAYA_API_KEY": "your_api_key_here" }
    }
  }
}
```

Same shape for Claude Desktop, Claude Code and Cursor — only the location of
the config file differs. Restart the client afterwards.

If `KHAYA_API_KEY` is missing the server exits immediately with a message,
rather than failing on the first tool call.

## Verifying it works

**Restart your client after adding the server.** Configuration is read at
startup, so a running session will not pick it up — this is the most common
reason a freshly added server does not appear.

Three checks, cheapest first.

**1. Does it start?**

```bash
claude mcp list
# khaya: khaya-mcp  - ✔ Connected
```

**2. Does it speak the protocol?** No client library needed — pipe JSON-RPC
straight in:

```bash
{ printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"0"}}}'
  printf '%s\n' '{"jsonrpc":"2.0","method":"notifications/initialized"}'
  printf '%s\n' '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'
  sleep 3
} | khaya-mcp
```

You should see the six tool definitions in the response to id 2.

**3. Interactively.** The official inspector gives a browser UI for calling
tools by hand:

```bash
npx @modelcontextprotocol/inspector khaya-mcp
```

Set `KHAYA_API_KEY` in your environment first.

**In the client**, ask for something only the server can do — "which languages
can Khaya transcribe?" — and confirm you see a tool call rather than a guess.

## Tools

| Tool | Purpose |
|------|---------|
| `translate` | Translate text; optionally choose a model and pass custom terms |
| `transcribe` | Transcribe an audio file, optionally with word or segment timings and key terms |
| `synthesize` | Generate speech and write it to a WAV, MP3 or OGG file |
| `list_languages` | Look up the codes a service, or one of its models, accepts |
| `list_models` | List a service's models and its default |
| `list_speakers` | List the voices for a language and model |

`list_languages` exists so the assistant looks a code up instead of guessing
between `tw`, `twi` and `eng-twi`. It answers from the codes bundled with the
release; pass `refresh` to query the API's live catalogue, or `model` to list a
model's languages (always live).

`translate` returns the text, any API warnings and the model that answered.
`transcribe` adds the model to its transcript, warnings and timings.
`synthesize` takes an output path and returns it with the audio format and
model — audio is written to disk rather than returned inline.

### Newer models

The tools take a `model`, and the options that need one: `phrases`,
`glossary` and `keep` on `translate` (with `pra-mt`), `key_terms` on
`transcribe`, and `tone_marks` and `audio_format` on `synthesize` (with
`volta-tts`). The tool descriptions tell the assistant that custom terms and
key terms are best effort.

!!! warning "Needs the new Khaya services"
    The newer models are not on production yet. Until they are, the API may
    ignore `model` and its options; the tool result then shows `"model": null`.

## Example prompts

> Translate "Good morning, how are you?" into Twi.

> Translate "Ina kwana?" from Hausa to Yoruba with pra-mt.

> Translate our welcome text into Twi, keeping "Khaya" and "MoMo" untranslated.

> Transcribe `recording.wav` — it's in Ewe — and give me word-level timings.

> Transcribe `call.wav` in Twi; the caller mentions Kasapreko and Melcom.

> Say "Akwaaba" in Twi with the female_high voice on volta-tts and save it to `welcome.mp3`.

> Which languages can Khaya transcribe?

## Errors

Tool failures come back as errors carrying the SDK's message, so the assistant
can correct itself and retry:

```
Error executing tool synthesize: The request payload contains invalid parameters.
| code=VALIDATION_FAILED | speaker_id: ... (INVALID_SPEAKER)
```

## Running it directly

The server speaks stdio, so it is not useful to run by hand — it waits for a
client on stdin. To check it starts:

```bash
KHAYA_API_KEY=... khaya-mcp
```

Silence means it is running and waiting. `Ctrl-C` to stop.
