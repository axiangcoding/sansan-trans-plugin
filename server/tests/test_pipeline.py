"""Streaming session: segmentation, sentence-level finals, splitting, filtering."""

from __future__ import annotations

import asyncio

import pytest
from conftest import FakeASR, FakeMT, words_from

from sansan_core.asr.base import Transcript, Word
from sansan_core.audio import SAMPLE_RATE, float32_to_pcm16
from sansan_core.config import StreamConfig
from sansan_core.pipeline import (
    StreamingSession,
    choose_cut,
    is_hallucination,
    join_translations,
    split_sentences,
)


async def run(session: StreamingSession, pcm: bytes, chunk: int = 1600) -> None:
    session.start()
    for offset in range(0, len(pcm), chunk):
        session.feed(pcm[offset : offset + chunk])
        await asyncio.sleep(0)
    session.flush()
    await session.wait_idle(timeout=10)
    await session.stop()


def make_session(asr: FakeASR, mt: FakeMT, events: list[dict], **stream) -> StreamingSession:
    config = StreamConfig(partial_interval=0.0, partial_translate_interval=0.0, **stream)
    return StreamingSession(asr, mt, config, source_lang="en", emit=events.append)


def transcript(text: str, duration: float) -> Transcript:
    return Transcript(
        text=text,
        words=words_from(text, duration),
        language="en",
        language_probs={"en": 1.0},
        duration=duration,
    )


def finals(events: list[dict]) -> list[dict]:
    return [event for event in events if event["type"] == "subtitle" and event["status"] == "final"]


@pytest.mark.asyncio
async def test_each_sentence_becomes_a_final(speech_pcm: bytes) -> None:
    text = "Good evening and welcome to the show. Tonight we are talking."
    asr = FakeASR([lambda duration: transcript(text, duration)])
    mt = FakeMT()
    events: list[dict] = []

    await run(make_session(asr, mt, events), speech_pcm)

    result = finals(events)
    assert [event["text"] for event in result] == [
        "Good evening and welcome to the show.",
        "Tonight we are talking.",
    ]
    assert [event["translation"] for event in result] == [f"译:{event['text']}" for event in result]
    assert [event["id"] for event in result] == [result[0]["id"], result[0]["id"] + 1]
    assert all(event["source_lang"] == "en" for event in result)
    assert any(event["type"] == "subtitle" and event["status"] == "partial" for event in events)


@pytest.mark.asyncio
async def test_partials_precede_the_final(speech_pcm: bytes) -> None:
    asr = FakeASR([lambda duration: transcript("Hello there.", duration)])
    events: list[dict] = []

    await run(make_session(asr, FakeMT(), events), speech_pcm)

    subtitles = [event for event in events if event["type"] == "subtitle"]
    assert subtitles[-1]["status"] == "final"
    assert subtitles[0]["status"] == "partial"
    assert {event["id"] for event in subtitles} == {subtitles[-1]["id"]}


@pytest.mark.asyncio
async def test_hallucinations_are_dropped(speech_pcm: bytes) -> None:
    asr = FakeASR([Transcript(text="Thank you.", words=[], language="en")])
    events: list[dict] = []

    await run(make_session(asr, FakeMT(), events), speech_pcm)

    assert not [event for event in events if event["type"] == "subtitle"]


@pytest.mark.asyncio
async def test_empty_transcripts_are_dropped(speech_pcm: bytes) -> None:
    asr = FakeASR([Transcript(text="", words=[], language="en")])
    events: list[dict] = []

    await run(make_session(asr, FakeMT(), events), speech_pcm)

    assert not [event for event in events if event["type"] == "subtitle"]


@pytest.mark.asyncio
async def test_flush_finalizes_an_open_turn(continuous_speech) -> None:
    asr = FakeASR([lambda duration: transcript("Hello there.", duration)])
    events: list[dict] = []
    session = make_session(asr, FakeMT(), events, min_silence=5.0)
    pcm = float32_to_pcm16(continuous_speech[: int(3 * SAMPLE_RATE)])

    session.start()
    for offset in range(0, len(pcm), 1600):
        session.feed(pcm[offset : offset + 1600])
        await asyncio.sleep(0)
    assert not finals(events)

    session.flush()
    await session.wait_idle(timeout=5)
    await session.stop()

    assert [event["text"] for event in finals(events)] == ["Hello there."]


@pytest.mark.asyncio
async def test_long_turn_is_split_at_boundaries(continuous_speech) -> None:
    def long_transcript(duration: float) -> Transcript:
        count = max(2, int(duration / 0.4))
        text = " ".join(f"w{index}{'.' if index % 6 == 5 else ''}" for index in range(count))
        return transcript(text, duration)

    events: list[dict] = []
    pcm = float32_to_pcm16(continuous_speech[: int(20 * SAMPLE_RATE)])
    await run(make_session(FakeASR([long_transcript]), FakeMT(), events, max_segment=4.0, min_silence=5.0), pcm)

    result = finals(events)
    assert len(result) >= 3
    ids = [event["id"] for event in result]
    assert ids == list(range(ids[0], ids[0] + len(ids)))
    assert all(event["end"] - event["start"] <= 4.5 for event in result)
    # The pieces follow each other and cover the speech. Timestamps are rounded
    # to milliseconds and neighbouring words can be a hair apart, so a piece may
    # start up to 1 ms before the previous one ends.
    for previous, current in zip(result, result[1:]):
        assert current["start"] >= previous["end"] - 1e-3
    assert result[0]["start"] < 1.0
    assert result[-1]["end"] > 15.0


@pytest.mark.asyncio
async def test_state_events_follow_speech(continuous_speech) -> None:
    events: list[dict] = []
    asr = FakeASR([lambda duration: transcript("Hello there.", duration)])
    await run(make_session(asr, FakeMT(), events), float32_to_pcm16(continuous_speech[: int(8 * SAMPLE_RATE)]))

    states = [event["speech"] for event in events if event["type"] == "state"]
    assert states[0] is True
    assert states[-1] is False


def test_split_sentences_groups_words() -> None:
    sentences = split_sentences(words_from("Hello there. How are you? Fine", 5.0))
    assert [sentence.text for sentence in sentences] == ["Hello there.", "How are you?", "Fine"]
    assert sentences[0].start == 0.0
    assert sentences[0].end <= sentences[1].start


def test_split_sentences_keeps_abbreviations() -> None:
    words = [Word(" Mr.", 0.0, 0.2), Word(" Smith", 0.2, 0.5), Word(" is", 0.5, 0.7), Word(" here.", 0.7, 1.0)]
    assert [sentence.text for sentence in split_sentences(words)] == ["Mr. Smith is here."]


def test_choose_cut_prefers_a_sentence_end() -> None:
    words = words_from("one two three. four five six seven eight", 4.0)
    assert choose_cut(words, 4.0) == pytest.approx(1.5)


def test_choose_cut_falls_back_to_a_word_start() -> None:
    words = words_from("one two three four five six seven eight", 4.0)
    # The latest word that still leaves a 1.5 s tail starts at 2.5 s.
    assert choose_cut(words, 4.0) == pytest.approx(2.5)


def test_choose_cut_returns_none_when_unsplittable() -> None:
    assert choose_cut(words_from("one two three", 2.0), 2.0) is None
    assert choose_cut(words_from("one", 4.0), 4.0) is None
    assert choose_cut([], 4.0) is None


def test_is_hallucination() -> None:
    assert is_hallucination("Thank you.")
    assert is_hallucination("Спасибо за просмотр!")
    assert not is_hallucination("Thank you for coming.")
    assert not is_hallucination("")


def test_join_translations() -> None:
    assert join_translations(["你好。", "世界"]) == "你好。世界"
    assert join_translations(["Hello.", "World"]) == "Hello. World"
    assert join_translations(["", "  "]) == ""
