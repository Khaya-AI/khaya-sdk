# Translation

Translate text between African languages and English using `translate()` or `atranslate()`.

## Basic usage

```python
from khaya import KhayaClient

with KhayaClient(api_key) as khaya:
    result = khaya.translate("Hello, how are you?", "eng-twi")
    print(result.text)  # the Twi translation
```

The second argument is the **language pair**: `"<source>-<target>"`. Use ISO
639-3 codes (`eng`, `twi`). The older two-letter codes (`en-tw`, the default)
still work, but the API adds a deprecation notice to `result.warnings` for each.

## Supported language pairs

The default models cover 22 pairs across 12 languages, each paired with
English — see the [language reference](../languages.md#translation-pairs).
The `pra-mt` model covers more languages and pairs any two of them
([below](#direct-pairs-with-pra-mt)).

!!! note
    That table is reference data, not a whitelist. The SDK does not validate
    language codes and will send whatever you pass, so you can use any pair the
    API supports without waiting for an SDK release.

    An unsupported pair is rejected by the API with a `BadRequestError`
    carrying `code="VALIDATION_FAILED"` and `UNSUPPORTED_LANGUAGE_PAIR` in
    `detail_codes`. A pair without a `-` is rejected before any request, with
    `TranslationError`.

## Choosing a model

```python
result = khaya.translate("The nurse gave him medicine.", "eng-twi", model="pra-mt")
print(result.model)  # "pra-mt@1"
```

!!! warning "Needs the new Khaya services"
    `pra-mt`, direct pairs and custom terms are not on production yet. Until
    they are, the API may ignore these options without an error. See
    [Choosing a Model](models.md#checking-an-environment).

Without `model` the API uses the older per-pair models. See
[Choosing a Model](models.md) for listing models and checking which one
answered.

## Direct pairs with pra-mt

`pra-mt` translates between two non-English languages in one call: chat or
content between Hausa and Yoruba speakers, without going through English
yourself.

```python
result = khaya.translate("Ina kwana?", "hau-yor", model="pra-mt")
```

Without `model`, that pair fails with `UNSUPPORTED_LANGUAGE_PAIR`. List the
languages `pra-mt` accepts with `khaya.languages("translation", model="pra-mt")`.

## Custom terms

`CustomTerms` controls wording for one request. Nothing is stored.

| List | What it does | Use it for |
|------|--------------|------------|
| `phrases` | When the whole text matches, returns your translation | Greetings, button labels, approved legal or medical wording |
| `glossary` | Translates a term a fixed way inside a sentence | Product vocabulary, domain terms such as crops or bank terms |
| `keep` | Leaves a term untranslated | Names of people, brands and products |

```python
from khaya import CustomTerms

terms = CustomTerms(
    phrases={"Good morning.": "Maakye."},
    glossary={"pineapple": "aborɔbɛ"},
    keep=["Kofi Annan"],
)
result = khaya.translate(
    "The farmer sells pineapple at the market.",
    "eng-twi",
    model="pra-mt",
    custom_terms=terms,
)
```

!!! warning "Custom terms are best effort"
    `phrases` are applied reliably. `glossary` and `keep` entries are often
    ignored, and when that happens the API returns a normal translation with
    **no warning**. If a term must appear, check for it:

    ```python
    if "aborɔbɛ" not in result.text:
        ...  # fall back, or flag for review
    ```

A matched phrase keeps the final punctuation of your input: with
`{"Good morning.": "Maakye!"}`, translating `"Good morning."` returns
`"Maakye."`. End each phrase's translation the way its source ends.

Rules the API enforces:

- Custom terms need a model that supports them, such as `pra-mt`. Without one
  the API rejects the request with `UNSUPPORTED_OPTION`.
- At most 500 entries per list and 300 characters per entry, else
  `CUSTOM_TERMS_TOO_LARGE`.
- Entries the API cannot read come back in `result.warnings`.

The SDK checks only the shape: `keep` must be a list of strings (a bare string
is rejected, rather than sent letter by letter), and `phrases` and `glossary`
must map strings to strings.

## Translating multiple strings

```python
texts = ["Good morning", "How are you?", "Thank you"]

with KhayaClient(api_key) as khaya:
    results = [khaya.translate(t, "eng-twi").text for t in texts]
```

## Checking the response

`translate()` returns a `TranslationResult`:

| Attribute | Type | Description |
|-----------|------|-------------|
| `text` | `str` | The translated string |
| `source_language` | `str` | Source code as you passed it (e.g. `"eng"`) |
| `target_language` | `str` | Target code as you passed it (e.g. `"twi"`) |
| `warnings` | `list[str]` | Advisories from the API, e.g. a legacy code or an unreadable custom term |
| `model` | `str \| None` | The model that answered, or `None` if the response does not say |
| `usage` | `Usage \| None` | Credit cost and rate limit headers |

The SDK logs the number of warnings at `WARNING`, not their text, because a
warning can quote one of your custom terms.

## Error handling

```python
from khaya.exceptions import APIError, AuthenticationError, BadRequestError, TranslationError

try:
    result = khaya.translate("Hello", "eng-twi", model="pra-mt", custom_terms=terms)
except TranslationError as e:
    print(f"Bad input: {e.message}")  # caught before sending
except BadRequestError as e:
    if "UNSUPPORTED_OPTION" in e.detail_codes:
        print("This model does not take custom terms.")
    else:
        print(e)
except AuthenticationError:
    print("Check your API key.")
except APIError as e:
    print(f"API error {e.status_code}: {e.message}")
```

See [Error Handling](error-handling.md#validation-codes) for every code.
