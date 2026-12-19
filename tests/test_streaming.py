"""Streamed synthesis: transport, cleanup and the streamed WAV header."""

import asyncio
import io
import json
import logging
import struct
import wave

import httpx
import pytest

from khaya import AsyncSynthesisStream, KhayaClient, SynthesisStream
from khaya.config import Settings
from khaya.exceptions import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    TTSGenerationError,
)
from khaya.streams import fix_wav_sizes
from tests._support import TTS_URL, make_client, validation_error

PCM = b"\x01\x00\x02\x00" * 600  # 1,200 16-bit mono frames


def wav_header(riff: int = 0xFFFFFFFF, data: int = 0xFFFFFFFF, rate: int = 24000) -> bytes:
    """A 16-bit mono PCM header, as the API streams it: sizes unknown."""
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    return (
        b"RIFF"
        + struct.pack("<I", riff)
        + b"WAVEfmt "
        + struct.pack("<I", 16)
        + fmt
        + b"data"
        + struct.pack("<I", data)
    )


class Chunks(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A response body delivered in pieces, optionally failing part way."""

    def __init__(self, chunks: list[bytes], error: Exception | None = None) -> None:
        self.chunks = chunks
        self.error = error
        self.closed = False

    def __iter__(self):
        yield from self.chunks
        if self.error:
            raise self.error

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        if self.error:
            raise self.error

    def close(self) -> None:
        self.closed = True

    async def aclose(self) -> None:
        self.closed = True


def streamed(body: Chunks, content_type: str = "audio/wav", **headers: str) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": content_type, **headers}, stream=body)


def wav_chunks() -> list[bytes]:
    return [wav_header(), PCM[:1000], PCM[1000:]]


class TestSyncStream:
    def test_chunks_arrive_in_order(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks(wav_chunks())))
        with make_client().synthesize_stream("Maakye", "twi") as stream:
            assert list(stream) == wav_chunks()

    def test_request_asks_for_a_stream(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        with make_client().synthesize_stream(
            "Maakye", "twi", "female", model="volta-tts", audio_format="wav"
        ) as stream:
            list(stream)
        assert json.loads(route.calls.last.request.content) == {
            "text": "Maakye",
            "language": "twi",
            "speaker_id": "female",
            "model": "volta-tts",
            "format": "wav",
            "stream": True,
        }

    def test_nothing_is_sent_until_the_stream_opens(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        stream = make_client().synthesize_stream("Maakye", "twi")
        assert not route.called
        assert stream.model is None
        with stream:
            assert route.called

    def test_headers_are_read_before_the_first_chunk(self, respx_mock):
        body = Chunks([b"ID3"])
        respx_mock.post(TTS_URL).mock(
            return_value=streamed(
                body, "audio/mp3", **{"X-Model": "volta-tts@1", "X-Estimated-Credit-Cost": "2"}
            )
        )
        with make_client().synthesize_stream("Maakye", "twi", model="volta-tts") as stream:
            assert stream.model == "volta-tts@1"
            assert stream.audio_format == "mp3"
            assert stream.usage is not None and stream.usage.estimated_credit_cost == 2
            assert stream.language == "twi"

    def test_iterating_without_with_opens_and_closes(self, respx_mock):
        body = Chunks([b"RIFF", b"rest"])
        respx_mock.post(TTS_URL).mock(return_value=streamed(body))
        assert b"".join(make_client().synthesize_stream("Maakye", "twi")) == b"RIFFrest"
        assert body.closed

    def test_breaking_out_early_closes_the_connection(self, respx_mock):
        body = Chunks(wav_chunks())
        respx_mock.post(TTS_URL).mock(return_value=streamed(body))
        with make_client().synthesize_stream("Maakye", "twi") as stream:
            for _ in stream:
                break
        assert body.closed

    def test_a_stream_can_be_read_once(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        with make_client().synthesize_stream("Maakye", "twi") as stream:
            list(stream)
            with pytest.raises(TTSGenerationError, match="already been read"):
                list(stream)

    def test_open_is_idempotent(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        stream = make_client().synthesize_stream("Maakye", "twi")
        assert stream.open() is stream.open()
        stream.close()
        stream.close()
        assert route.call_count == 1


class TestRetryAndErrors:
    def test_retried_before_the_headers(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        route = respx_mock.post(TTS_URL).mock(
            side_effect=[
                httpx.Response(503, json={"detail": {"error": "SERVICE_UNAVAILABLE"}}),
                streamed(Chunks([b"RIFF"])),
            ]
        )
        with make_client(retry_attempts=2).synthesize_stream("Maakye", "twi") as stream:
            assert list(stream) == [b"RIFF"]
        assert route.call_count == 2

    @pytest.mark.parametrize(
        ("error", "raised"),
        [
            (httpx.ReadError("reset"), APIConnectionError),
            (httpx.RemoteProtocolError("peer closed"), APIConnectionError),
            (httpx.ReadTimeout("slow"), APITimeoutError),
        ],
    )
    def test_never_retried_after_audio_arrives(self, respx_mock, error, raised):
        route = respx_mock.post(TTS_URL).mock(
            return_value=streamed(Chunks([b"RIFF", b"1234"], error))
        )
        received = []
        with make_client(retry_attempts=3).synthesize_stream("Maakye", "twi") as stream:
            with pytest.raises(raised, match="after 8 bytes") as exc:
                for chunk in stream:
                    received.append(chunk)
        assert received == [b"RIFF", b"1234"]
        assert route.call_count == 1
        assert exc.value.__cause__ is error

    def test_api_error_is_raised_when_the_stream_opens(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(400, json=validation_error("TEXT_TOO_LONG", "text"))
        )
        stream = make_client().synthesize_stream("Maakye", "twi")
        with pytest.raises(BadRequestError) as exc:
            stream.open()
        assert exc.value.detail_codes == ["TEXT_TOO_LONG"]

    def test_non_audio_response_is_rejected_and_closed(self, respx_mock):
        body = Chunks([b"<html><title>Gateway</title></html>"])
        respx_mock.post(TTS_URL).mock(return_value=streamed(body, "text/html"))
        with pytest.raises(TTSGenerationError, match="Expected audio but received 'text/html'"):
            make_client().synthesize_stream("Maakye", "twi").open()
        assert body.closed

    def test_failed_read_of_a_non_audio_body_still_closes(self, respx_mock):
        body = Chunks([b"<html>"], httpx.ReadError("reset"))
        respx_mock.post(TTS_URL).mock(return_value=streamed(body, "text/html"))
        with pytest.raises(APIConnectionError):
            make_client().synthesize_stream("Maakye", "twi").open()
        assert body.closed

    def test_bad_input_is_rejected_at_the_call(self, respx_mock):
        route = respx_mock.post(TTS_URL)
        with pytest.raises(TTSGenerationError, match="Text and language"):
            make_client().synthesize_stream("  ", "twi")
        assert not route.called

    def test_missing_key_is_rejected_at_the_call(self):
        client = KhayaClient(config=Settings(api_key=None))
        with pytest.raises(AuthenticationError):
            client.synthesize_stream("Maakye", "twi")
        with pytest.raises(AuthenticationError):
            client.asynthesize_stream("Maakye", "twi")

    def test_dropped_model_and_format_are_logged(self, respx_mock, caplog):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        with caplog.at_level(logging.WARNING, logger="khaya"):
            with make_client().synthesize_stream(
                "Maakye", "twi", model="volta-tts", audio_format="mp3"
            ):
                pass
        assert "Could not confirm model 'volta-tts'" in caplog.text
        assert "Requested mp3 audio but the API returned wav" in caplog.text


class TestSave:
    def test_streamed_wav_is_playable_once_saved(self, respx_mock, tmp_path):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks(wav_chunks())))
        out = tmp_path / "reply.wav"
        make_client().synthesize_stream("Maakye", "twi").save(str(out))
        data = out.read_bytes()
        assert struct.unpack("<I", data[4:8])[0] == len(data) - 8
        assert struct.unpack("<I", data[40:44])[0] == len(PCM)
        with wave.open(str(out)) as audio:
            assert audio.getnframes() == len(PCM) // 2
            assert audio.getframerate() == 24000
            assert audio.readframes(audio.getnframes()) == PCM

    def test_mp3_is_saved_byte_for_byte(self, respx_mock, tmp_path):
        chunks = [b"ID3\x04" + b"\x00" * 6, b"\xff\xfb" * 50]
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks(chunks), "audio/mp3"))
        out = tmp_path / "reply.mp3"
        make_client().synthesize_stream("Maakye", "twi", audio_format="mp3").save(str(out))
        assert out.read_bytes() == b"".join(chunks)

    def test_unwritable_destination(self, respx_mock, tmp_path):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        with pytest.raises(TTSGenerationError, match="no such directory"):
            make_client().synthesize_stream("Maakye", "twi").save(str(tmp_path / "no" / "x.wav"))


class TestSaveKeepsTheOldFileOnFailure:
    """save() must not destroy an existing file when the stream fails."""

    def test_api_error_leaves_the_old_file(self, respx_mock, tmp_path):
        out = tmp_path / "narration.wav"
        out.write_bytes(b"yesterday's audio")
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(400, json=validation_error("TEXT_TOO_LONG", "text"))
        )
        with pytest.raises(BadRequestError):
            make_client().synthesize_stream("Maakye", "twi").save(str(out))
        assert out.read_bytes() == b"yesterday's audio"
        assert sorted(p.name for p in tmp_path.iterdir()) == ["narration.wav"]

    def test_broken_stream_leaves_the_old_file(self, respx_mock, tmp_path):
        out = tmp_path / "narration.wav"
        out.write_bytes(b"yesterday's audio")
        respx_mock.post(TTS_URL).mock(
            return_value=streamed(Chunks([wav_header(), PCM[:100]], httpx.ReadError("reset")))
        )
        with pytest.raises(APIConnectionError):
            make_client().synthesize_stream("Maakye", "twi").save(str(out))
        assert out.read_bytes() == b"yesterday's audio"
        assert sorted(p.name for p in tmp_path.iterdir()) == ["narration.wav"]

    def test_success_replaces_the_old_file(self, respx_mock, tmp_path):
        out = tmp_path / "narration.wav"
        out.write_bytes(b"yesterday's audio")
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks(wav_chunks())))
        make_client().synthesize_stream("Maakye", "twi").save(str(out))
        with wave.open(str(out)) as audio:
            assert audio.readframes(audio.getnframes()) == PCM
        assert sorted(p.name for p in tmp_path.iterdir()) == ["narration.wav"]

    async def test_async_broken_stream_leaves_the_old_file(self, respx_mock, tmp_path):
        out = tmp_path / "narration.mp3"
        out.write_bytes(b"yesterday's audio")
        respx_mock.post(TTS_URL).mock(
            return_value=streamed(Chunks([b"ID3"], httpx.ReadError("reset")), "audio/mp3")
        )
        with pytest.raises(APIConnectionError):
            await make_client().asynthesize_stream("Maakye", "twi").save(str(out))
        assert out.read_bytes() == b"yesterday's audio"
        assert sorted(p.name for p in tmp_path.iterdir()) == ["narration.mp3"]


class TestFixWavSizes:
    def test_complete_wav_is_left_alone(self):
        original = wav_header(riff=36 + len(PCM), data=len(PCM)) + PCM
        file = io.BytesIO(original)
        fix_wav_sizes(file)
        assert file.getvalue() == original

    def test_non_wav_is_left_alone(self):
        file = io.BytesIO(b"ID3" + b"\x00" * 40)
        fix_wav_sizes(file)
        assert file.getvalue() == b"ID3" + b"\x00" * 40

    def test_zero_sizes_are_also_placeholders(self):
        file = io.BytesIO(wav_header(riff=0, data=0) + PCM)
        fix_wav_sizes(file)
        assert struct.unpack("<I", file.getvalue()[40:44])[0] == len(PCM)

    def test_data_after_another_chunk_is_found(self):
        header = wav_header()
        extra = b"LIST" + struct.pack("<I", 3) + b"abc\x00"  # odd size is padded
        body = header[:36] + extra + header[36:] + PCM
        file = io.BytesIO(body)
        fix_wav_sizes(file)
        offset = 36 + len(extra)
        assert struct.unpack("<I", file.getvalue()[offset + 4 : offset + 8])[0] == len(PCM)


class TestAsyncStream:
    async def test_chunks_arrive_in_order(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks(wav_chunks())))
        stream = make_client().asynthesize_stream("Maakye", "twi")
        assert isinstance(stream, AsyncSynthesisStream)
        async with stream:
            assert [chunk async for chunk in stream] == wav_chunks()

    async def test_metadata_after_opening(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=streamed(Chunks([b"ID3"]), "audio/mp3", **{"X-Model": "volta-tts@1"})
        )
        async with make_client().asynthesize_stream("Maakye", "twi", model="volta-tts") as s:
            assert (s.model, s.audio_format) == ("volta-tts@1", "mp3")

    async def test_breaking_out_early_closes_the_connection(self, respx_mock):
        body = Chunks(wav_chunks())
        respx_mock.post(TTS_URL).mock(return_value=streamed(body))
        async with make_client().asynthesize_stream("Maakye", "twi") as stream:
            async for _ in stream:
                break
        assert body.closed

    async def test_cancellation_closes_the_connection(self, respx_mock):
        started = asyncio.Event()

        class Slow(Chunks):
            async def __aiter__(self):
                yield b"RIFF"
                started.set()
                await asyncio.sleep(10)
                yield b"never"

        body = Slow([])
        respx_mock.post(TTS_URL).mock(return_value=streamed(body))

        async def consume() -> None:
            async with make_client().asynthesize_stream("Maakye", "twi") as stream:
                async for _ in stream:
                    pass

        task = asyncio.create_task(consume())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert body.closed

    async def test_mid_stream_error_is_not_retried(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(
            return_value=streamed(Chunks([b"RIFF"], httpx.ReadError("reset")))
        )
        async with make_client(retry_attempts=3).asynthesize_stream("Maakye", "twi") as stream:
            with pytest.raises(APIConnectionError, match="after 4 bytes"):
                async for _ in stream:
                    pass
        assert route.call_count == 1

    async def test_retried_before_the_headers(self, respx_mock, monkeypatch):
        async def no_sleep(_: float) -> None:
            pass

        monkeypatch.setattr(asyncio, "sleep", no_sleep)
        route = respx_mock.post(TTS_URL).mock(
            side_effect=[httpx.Response(502), streamed(Chunks([b"RIFF"]))]
        )
        async with make_client(retry_attempts=2).asynthesize_stream("Maakye", "twi") as stream:
            assert [chunk async for chunk in stream] == [b"RIFF"]
        assert route.call_count == 2

    async def test_api_error_is_raised_on_entry(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(400, json=validation_error("INVALID_SPEAKER", "speaker_id"))
        )
        with pytest.raises(BadRequestError):
            async with make_client().asynthesize_stream("Maakye", "twi", "robot"):
                pass

    async def test_non_audio_response_is_rejected(self, respx_mock):
        body = Chunks([b"oops"])
        respx_mock.post(TTS_URL).mock(return_value=streamed(body, "text/plain"))
        with pytest.raises(TTSGenerationError, match="Expected audio"):
            await make_client().asynthesize_stream("Maakye", "twi").open()
        assert body.closed

    async def test_failed_read_of_a_non_audio_body_still_closes(self, respx_mock):
        body = Chunks([b"<html>"], httpx.ReadError("reset"))
        respx_mock.post(TTS_URL).mock(return_value=streamed(body, "text/html"))
        with pytest.raises(APIConnectionError):
            await make_client().asynthesize_stream("Maakye", "twi").open()
        assert body.closed

    async def test_cancelled_while_opening_still_closes(self, respx_mock):
        reading = asyncio.Event()

        class Stalled(Chunks):
            async def __aiter__(self):
                reading.set()
                await asyncio.sleep(10)
                yield b"never"

        body = Stalled([])
        respx_mock.post(TTS_URL).mock(return_value=streamed(body, "text/html"))
        task = asyncio.create_task(make_client().asynthesize_stream("Maakye", "twi").open())
        await reading.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert body.closed

    async def test_save_fixes_the_wav_header(self, respx_mock, tmp_path):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks(wav_chunks())))
        out = tmp_path / "reply.wav"
        await make_client().asynthesize_stream("Maakye", "twi").save(str(out))
        with wave.open(str(out)) as audio:
            assert audio.readframes(audio.getnframes()) == PCM

    async def test_save_to_unwritable_destination(self, respx_mock, tmp_path):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        stream = make_client().asynthesize_stream("Maakye", "twi")
        with pytest.raises(TTSGenerationError, match="Could not write"):
            await stream.save(str(tmp_path / "no" / "x.wav"))

    async def test_read_once(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=streamed(Chunks([b"RIFF"])))
        async with make_client().asynthesize_stream("Maakye", "twi") as stream:
            [chunk async for chunk in stream]
            with pytest.raises(TTSGenerationError, match="already been read"):
                [chunk async for chunk in stream]


def test_sync_stream_type():
    assert isinstance(make_client().synthesize_stream("Maakye", "twi"), SynthesisStream)
