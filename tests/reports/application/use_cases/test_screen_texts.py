import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.common.contracts.text_screening import ScreenedText, ScreeningVerdict
from app.modules.reports.application.use_cases.reload_stop_words import ReloadStopWordsUseCase
from app.modules.reports.application.use_cases.screen_texts import ScreenTextsUseCase
from app.modules.reports.domain.entities import StopWordFingerprint, StopWordTerm
from app.modules.reports.infrastructure.integrations.memory_stop_word_cache import (
    MemoryStopWordCache,
)

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeWords:
    def __init__(self, *terms: str) -> None:
        self.terms = list(terms)
        self.version = 1
        self.lists = 0
        self.fingerprints = 0
        self.broken = False

    async def list_active(self):  # type: ignore[no-untyped-def]
        self.lists += 1
        if self.broken:
            raise RuntimeError("db down")
        return [StopWordTerm(uuid4(), t, t.lower(), "ru", "clear") for t in self.terms]

    async def fingerprint(self) -> StopWordFingerprint:
        self.fingerprints += 1
        if self.broken:
            raise RuntimeError("db down")
        return StopWordFingerprint(self.version, len(self.terms), T0)


def _screen(words: FakeWords, cache: MemoryStopWordCache, now: datetime, text: str = "bad word"):
    return asyncio.run(
        ScreenTextsUseCase(words, cache, clock=lambda: now).execute(  # type: ignore[arg-type]
            [ScreenedText("title", text)]
        )
    )


def test_the_list_is_loaded_once_and_reused_inside_the_recheck_interval() -> None:
    words, cache = FakeWords("bad"), MemoryStopWordCache()

    first = _screen(words, cache, T0)
    second = _screen(words, cache, T0 + timedelta(seconds=29))

    assert first.verdict is second.verdict is ScreeningVerdict.CLEAR
    assert (words.lists, words.fingerprints) == (1, 1)


def test_a_changed_table_is_noticed_after_the_interval_and_an_unchanged_one_is_not_reloaded() -> (
    None
):
    words, cache = FakeWords("bad"), MemoryStopWordCache()
    _screen(words, cache, T0)

    unchanged = _screen(words, cache, T0 + timedelta(seconds=31))
    words.terms.append("worse")
    words.version = 2
    still_cached = _screen(words, cache, T0 + timedelta(seconds=40), "worse")
    reloaded = _screen(words, cache, T0 + timedelta(seconds=62), "worse")

    assert unchanged.verdict is ScreeningVerdict.CLEAR and words.lists == 2
    assert still_cached.verdict is ScreeningVerdict.PASS
    assert reloaded.verdict is ScreeningVerdict.CLEAR


def test_a_failed_recheck_keeps_the_old_list() -> None:
    words, cache = FakeWords("bad"), MemoryStopWordCache()
    _screen(words, cache, T0)
    words.broken = True

    result = _screen(words, cache, T0 + timedelta(minutes=5))

    assert result.verdict is ScreeningVerdict.CLEAR


def test_the_reload_replaces_the_list_and_a_failed_reload_keeps_it() -> None:
    words, cache = FakeWords("bad"), MemoryStopWordCache()
    _screen(words, cache, T0)
    words.terms = ["new"]
    words.version = 2

    assert asyncio.run(ReloadStopWordsUseCase(words, cache, clock=lambda: T0).execute()) is True  # type: ignore[arg-type]
    assert _screen(words, cache, T0, "new").verdict is ScreeningVerdict.CLEAR
    assert _screen(words, cache, T0, "bad").verdict is ScreeningVerdict.PASS

    words.broken = True
    assert asyncio.run(ReloadStopWordsUseCase(words, cache, clock=lambda: T0).execute()) is False  # type: ignore[arg-type]
    assert _screen(words, cache, T0, "new").verdict is ScreeningVerdict.CLEAR


def test_invalidate_forces_a_reload() -> None:
    words, cache = FakeWords("bad"), MemoryStopWordCache()
    _screen(words, cache, T0)
    cache.invalidate()
    _screen(words, cache, T0)
    assert words.lists == 2
