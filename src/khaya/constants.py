TIMEOUT = 30
RETRY_ATTEMPTS = 3

# Reference data for documentation and pickers — not used to validate input.
# The API accepts several spellings per language (en-tw, en-twi, eng-twi all
# mean Twi), so a whitelist rejects valid calls.
#
# The SDK calls v1 of each service. These lists come from whichever version
# publishes a catalogue, then checked against v1.

# Translation pairs for the default (per-pair) models, source-target, in the
# ISO 639-3 codes that /translate/v1/languages reports. The API still accepts
# the older two-letter forms (en-tw) but warns that they are deprecated.
# pra-mt pairs any two of its languages; ask languages("translation", model=...).
SUPPORTED_LANGUAGE_PAIRS: frozenset[str] = frozenset(
    {
        "eng-twi",  # English → Twi
        "twi-eng",  # Twi → English
        "eng-ewe",  # English → Ewe
        "ewe-eng",  # Ewe → English
        "eng-gaa",  # English → Ga
        "gaa-eng",  # Ga → English
        "eng-fat",  # English → Fante
        "fat-eng",  # Fante → English
        "eng-yor",  # English → Yoruba
        "yor-eng",  # Yoruba → English
        "eng-dag",  # English → Dagbani
        "dag-eng",  # Dagbani → English
        "eng-kik",  # English → Kikuyu
        "kik-eng",  # Kikuyu → English
        "eng-gur",  # English → Gurune
        "gur-eng",  # Gurune → English
        "eng-luo",  # English → Luo
        "luo-eng",  # Luo → English
        "eng-mer",  # English → Kimeru
        "mer-eng",  # Kimeru → English
        "eng-kus",  # English → Kusaal
        "kus-eng",  # Kusaal → English
    }
)

# ASR languages, ISO 639-3, from /asr/v3/languages. The v1 endpoint the SDK
# calls accepts all of them. An earlier revision used legacy spellings, nine
# of which the API rejects; replacements are marked below.
SUPPORTED_ASR_LANGUAGES: frozenset[str] = frozenset(
    {
        "eng",  # African English (was en_gh)
        "fra",  # African French
        "atw",  # Akuapem Twi
        "bwu",  # Buli
        "dga",  # Dagaare
        "dag",  # Dagbani
        "ada",  # Dangme
        "ewe",  # Ewe
        "fat",  # Fante
        "gaa",  # Ga
        "gjn",  # Gonja (was gon)
        "gur",  # Gurene
        "hau",  # Hausa
        "ibo",  # Igbo
        "xsm",  # Kasem (was kas)
        "kik",  # Kikuyu
        "kin",  # Kinyarwanda
        "xon_likoonli",  # Konkomba-Likoonli (was kon_k)
        "xon_likpakpaanl",  # Konkomba-Likpakpaanl (was kon_l)
        "kri",  # Krio
        "kus",  # Kusaal
        "luo",  # Luo
        "maw",  # Mampruli (was mam)
        "men",  # Mende
        "mer",  # Meru
        "pcm",  # Naija Pidgin (was pid)
        "nzi",  # Nzema
        "sna",  # Shona
        "swa",  # Swahili
        "tem",  # Temne
        "twi",  # Twi
        "wlx",  # Wali (was wal)
        "wol",  # Wolof (was wo)
        "yor",  # Yoruba
        # Added by birim-asr version 2.
        "lin",  # Lingala
        "lug",  # Luganda
        "ful",  # Fula
        "kpo",  # Kposo
    }
)

# TTS languages, from /tts/v2/languages (/tts/v1/languages returns the same).
# Some codes differ from ASR: Konkomba is lxn/xon here, xon_* for ASR.
SUPPORTED_TTS_LANGUAGES: frozenset[str] = frozenset(
    {
        "atw",  # Akuapem Twi
        "twi",  # Asante Twi
        "dga",  # Dagaare
        "dag",  # Dagbani
        "ada",  # Dangme
        "eng",  # English
        "ewe",  # Ewe
        "fat",  # Fante
        "fra",  # French
        "gaa",  # Ga
        "gjn",  # Gonja
        "gur",  # Gurene
        "hau",  # Hausa
        "ibo",  # Igbo
        "xsm",  # Kasem
        "kik",  # Kikuyu
        "lxn",  # Konkomba (Likoonli)
        "xon",  # Konkomba (Likpakpaanl)
        "kri",  # Krio
        "kus",  # Kusaal
        "luo",  # Luo
        "maw",  # Mampruli
        "men",  # Mende
        "mer",  # Meru/Kimeru
        "nzi",  # Nzema
        "pcm",  # Pidgin
        "sna",  # Shona
        "swa",  # Swahili
        "tem",  # Temne
        "wlx",  # Wali
        "wol",  # Wolof
        "yor",  # Yoruba
    }
)

# Voices of the default TTS model, multi, from /tts/v1/speakers. Reference data
# only: voices depend on the model and language (volta-tts adds female_high for
# Twi), and the API rejects an unknown voice with INVALID_SPEAKER.
SUPPORTED_TTS_SPEAKERS: frozenset[str] = frozenset({"male_low", "male_high", "female"})
