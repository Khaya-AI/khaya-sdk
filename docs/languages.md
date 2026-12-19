# Languages

Reference data for all three services, generated from the API's own catalogues
and pinned by a test so it cannot drift from `khaya.constants`.

These lists are **not** a whitelist. The SDK sends whatever code you pass and
lets the API decide — see [why](internals.md#service-layer). For the live list,
for any model, ask the API: `khaya.languages(service, model=...)`.

## Language codes: legacy and ISO 639-3

The API accepts two generations of code, and several spellings resolve to the
same language: `en-tw`, `en-twi` and `eng-twi` all translate to Twi.

The API warns about the older forms, and the SDK surfaces those warnings on
`TranscriptionResult.warnings` (and logs them at `WARNING`):

```json
{"text": "Me ho yɛ.",
 "warnings": ["Language code 'tw' is a legacy code. Please update to 'twi'
   (ISO 639-3) when possible to ensure compatibility in the event of a full
   migration."]}
```

Both forms work today. **Prefer the ISO 639-3 codes in the tables below** —
they are what the API reports and what a future migration will keep.

Note that ASR and TTS use different codes for some languages: Konkomba
(Likpakpaanl) is `xon_likpakpaanl` for ASR and `xon` for TTS.

## Translation pairs

The default translation models. Format: `"<source>-<target>"`. All pairs are
bidirectional with English as the pivot. The older two-letter forms (`en-tw`)
still work, but the API flags them as deprecated. The `pra-mt` model
([below](#pra-mt-languages)) pairs any two of its languages.

| Pair | Direction |
|------|-----------|
| `eng-dag` | English → Dagbani |
| `dag-eng` | Dagbani → English |
| `eng-ewe` | English → Ewe |
| `ewe-eng` | Ewe → English |
| `eng-fat` | English → Fante |
| `fat-eng` | Fante → English |
| `eng-gaa` | English → Ga |
| `gaa-eng` | Ga → English |
| `eng-gur` | English → Gurune |
| `gur-eng` | Gurune → English |
| `eng-kik` | English → Kikuyu |
| `kik-eng` | Kikuyu → English |
| `eng-mer` | English → Kimeru |
| `mer-eng` | Kimeru → English |
| `eng-kus` | English → Kusaal |
| `kus-eng` | Kusaal → English |
| `eng-luo` | English → Luo |
| `luo-eng` | Luo → English |
| `eng-twi` | English → Twi |
| `twi-eng` | Twi → English |
| `eng-yor` | English → Yoruba |
| `yor-eng` | Yoruba → English |

## pra-mt languages

`pra-mt` covers 42 languages and translates between any two of them, for
example `"hau-yor"`, with no English in between. Pass `model="pra-mt"` to use it.

The list below is a snapshot from December 2026. For the current one, ask the
API:

```python
[(language.code, language.name) for language in khaya.languages("translation", model="pra-mt")]
```

| Code | Language |
|------|----------|
| `atw` | Akuapem Twi |
| `arb` | Arabic |
| `bwu` | Buli |
| `cmn` | Chinese |
| `dga` | Dagaare |
| `dag` | Dagbani |
| `ada` | Dangme |
| `eng` | English |
| `ewe` | Ewe |
| `fat` | Fante |
| `fra` | French |
| `gaa` | Ga |
| `deu` | German |
| `gpe` | Ghanaian Pidgin |
| `gjn` | Gonja |
| `gur` | Gurune |
| `hau` | Hausa |
| `ibo` | Igbo |
| `xsm` | Kasem |
| `kik` | Kikuyu |
| `mer` | Kimeru |
| `kin` | Kinyarwanda |
| `lxn` | Konkomba (Likoonli) |
| `xon` | Konkomba (Likpakpaanl) |
| `kri` | Krio |
| `kus` | Kusaal |
| `lin` | Lingala |
| `luo` | Luo |
| `maw` | Mampruli |
| `men` | Mende |
| `pcm` | Nigerian Pidgin |
| `nzi` | Nzema |
| `por` | Portuguese |
| `rus` | Russian |
| `sna` | Shona |
| `spa` | Spanish |
| `swa` | Swahili |
| `tem` | Temne |
| `twi` | Twi |
| `wlx` | Wali |
| `wol` | Wolof |
| `yor` | Yoruba |

## ASR languages

| Code | Language |
|------|----------|
| `eng` | African English |
| `fra` | African French |
| `atw` | Akuapem Twi |
| `bwu` | Buli |
| `dga` | Dagaare |
| `dag` | Dagbani |
| `ada` | Dangme |
| `ewe` | Ewe |
| `fat` | Fante |
| `gaa` | Ga |
| `gjn` | Gonja |
| `gur` | Gurene |
| `hau` | Hausa |
| `ibo` | Igbo |
| `xsm` | Kasem |
| `kik` | Kikuyu |
| `kin` | Kinyarwanda |
| `xon_likoonli` | Konkomba-Likoonli |
| `xon_likpakpaanl` | Konkomba-Likpakpaanl |
| `kri` | Krio |
| `kus` | Kusaal |
| `luo` | Luo |
| `maw` | Mampruli |
| `men` | Mende |
| `mer` | Meru |
| `pcm` | Naija Pidgin |
| `nzi` | Nzema |
| `sna` | Shona |
| `swa` | Swahili |
| `tem` | Temne |
| `twi` | Twi |
| `wlx` | Wali |
| `wol` | Wolof |
| `yor` | Yoruba |
| `lin` | Lingala † |
| `lug` | Luganda † |
| `ful` | Fula † |
| `kpo` | Kposo † |

† Added by version 2 of `birim-asr`.

## TTS languages

| Code | Language |
|------|----------|
| `atw` | Akuapem Twi |
| `twi` | Asante Twi |
| `dga` | Dagaare |
| `dag` | Dagbani |
| `ada` | Dangme |
| `eng` | English |
| `ewe` | Ewe |
| `fat` | Fante |
| `fra` | French |
| `gaa` | Ga |
| `gjn` | Gonja |
| `gur` | Gurene |
| `hau` | Hausa |
| `ibo` | Igbo |
| `xsm` | Kasem |
| `kik` | Kikuyu |
| `lxn` | Konkomba (Likoonli) |
| `xon` | Konkomba (Likpakpaanl) |
| `kri` | Krio |
| `kus` | Kusaal |
| `luo` | Luo |
| `maw` | Mampruli |
| `men` | Mende |
| `mer` | Meru/Kimeru |
| `nzi` | Nzema |
| `pcm` | Pidgin |
| `sna` | Shona |
| `swa` | Swahili |
| `tem` | Temne |
| `wlx` | Wali |
| `wol` | Wolof |
| `yor` | Yoruba |

`volta-tts` adds Buli (`bwu`), Kinyarwanda (`kin`) and Lingala (`lin`). Pass
`model="volta-tts"` to use them.

## TTS speakers

The voices of the default model, `multi`, shared by every language. Like
language codes, voices are not checked by the SDK: the API rejects an unknown
one with `INVALID_SPEAKER`.

| Speaker | Description |
|---------|-------------|
| `male_low` | Male, lower pitch |
| `male_high` | Male, higher pitch |
| `female` | Female |

On `volta-tts`, voices depend on the language: Twi has `female`,
`female_high`, `male_low` and `male_high`; Meru has `female`, `male_low` and
`male_high`. List them with `khaya.speakers(language, model="volta-tts")`.
