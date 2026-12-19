"""TTS model, voices, audio formats and tone marks."""

import json
import logging

import httpx
import pytest

from khaya.exceptions import TTSGenerationError
from tests._support import TTS_URL, WAV_BYTES, make_client

MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb" * 8
OGG_BYTES = b"OggS" + b"\x00" * 20


def audio(content: bytes = WAV_BYTES, content_type: str = "audio/wav", **headers: str):
    return httpx.Response(200, content=content, headers={"content-type": content_type, **headers})


def sent(route: object) -> dict[str, object]:
    return json.loads(route.calls.last.request.content)  # type: ignore[attr-defined]


class TestOptionsOnTheWire:
    def test_nothing_new_is_sent_by_default(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=audio())
        make_client().synthesize("Maakye", "twi")
        assert sent(route) == {"text": "Maakye", "language": "twi"}

    def test_every_option_is_sent(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=audio(MP3_BYTES, "audio/mp3"))
        make_client().synthesize(
            "Pàpá nó rèkɔ́ { office } no",
            "twi",
            "female_high",
            model="volta-tts",
            audio_format="mp3",
            tone_marks=True,
        )
        assert sent(route) == {
            "text": "Pàpá nó rèkɔ́ { office } no",
            "language": "twi",
            "speaker_id": "female_high",
            "model": "volta-tts",
            "format": "mp3",
            "tone_marks": True,
        }

    def test_tone_marks_false_is_not_sent(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=audio())
        make_client().synthesize("Maakye", "twi", tone_marks=False)
        assert "tone_marks" not in sent(route)

    @pytest.mark.parametrize(
        ("options", "message"),
        [
            ({"model": ""}, "model must be"),
            ({"audio_format": 3}, "audio_format must be"),
            ({"tone_marks": "yes"}, "tone_marks must be"),
        ],
    )
    def test_malformed_options_are_rejected_before_sending(self, respx_mock, options, message):
        route = respx_mock.post(TTS_URL)
        with pytest.raises(TTSGenerationError, match=message):
            make_client().synthesize("Maakye", "twi", **options)
        assert not route.called

    async def test_async_sends_the_options(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=audio(OGG_BYTES, "audio/ogg"))
        result = await make_client().asynthesize(
            "Maakye", "twi", model="volta-tts", audio_format="ogg"
        )
        assert sent(route)["format"] == "ogg"
        assert result.audio_format == "ogg"


class TestAudioFormat:
    @pytest.mark.parametrize(
        ("content_type", "content", "expected"),
        [
            ("audio/wav", WAV_BYTES, "wav"),
            ("audio/x-wav", WAV_BYTES, "wav"),
            ("audio/mp3", MP3_BYTES, "mp3"),
            ("audio/mpeg", MP3_BYTES, "mp3"),
            ("audio/ogg; codecs=opus", OGG_BYTES, "ogg"),
            ("audio/flac", b"fLaC", "flac"),
            ("application/octet-stream", WAV_BYTES, "wav"),
        ],
    )
    def test_format_is_read_from_the_response(self, respx_mock, content_type, content, expected):
        respx_mock.post(TTS_URL).mock(return_value=audio(content, content_type))
        assert make_client().synthesize("Maakye", "twi").audio_format == expected

    def test_requested_format_that_was_ignored_is_logged(self, respx_mock, caplog):
        # An environment without format support returns WAV.
        respx_mock.post(TTS_URL).mock(return_value=audio())
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().synthesize("Maakye", "twi", audio_format="mp3")
        assert result.audio_format == "wav"
        assert "Requested mp3 audio but the API returned wav" in caplog.text

    def test_matching_format_logs_nothing(self, respx_mock, caplog):
        respx_mock.post(TTS_URL).mock(return_value=audio(MP3_BYTES, "audio/mp3"))
        with caplog.at_level(logging.WARNING, logger="khaya"):
            make_client().synthesize("Maakye", "twi", audio_format="mp3")
        assert caplog.records == []

    @pytest.mark.parametrize(
        ("content", "content_type", "magic"),
        [(MP3_BYTES, "audio/mp3", b"ID3"), (OGG_BYTES, "audio/ogg", b"OggS")],
    )
    def test_compressed_audio_saves_byte_for_byte(
        self, respx_mock, tmp_path, content, content_type, magic
    ):
        respx_mock.post(TTS_URL).mock(return_value=audio(content, content_type))
        out = tmp_path / "speech"
        make_client().synthesize("Maakye", "twi").save(str(out))
        assert out.read_bytes() == content
        assert out.read_bytes().startswith(magic)


class TestModel:
    def test_confirmed_model(self, respx_mock, caplog):
        respx_mock.post(TTS_URL).mock(return_value=audio(**{"X-Model": "volta-tts@1"}))
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().synthesize("Maakye", "twi", model="volta-tts")
        assert result.model == "volta-tts@1"
        assert caplog.records == []

    def test_dropped_model_is_logged_not_raised(self, respx_mock, caplog):
        # Production's old gateway drops model and answers with multi audio.
        respx_mock.post(TTS_URL).mock(return_value=audio())
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().synthesize("Maakye", "twi", model="volta-tts")
        assert result.model is None
        assert "Could not confirm model 'volta-tts'" in caplog.text
