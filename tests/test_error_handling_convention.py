"""
Regression tests for quality scan item 9/12: applying one consistent
error-handling convention.

Two distinct problems were found and fixed together, both the same kind
of "convention isn't actually consistent" issue:

1. compile_to_python() (app/etl/controllers.py) returns a Success/Failure
   Result (app/core/result_monad.py). Every Failure it can produce wraps
   a typed Exception (LexerError, ParserError) *except* its catch-all
   branch, which used to be a bare `except:` returning
   Failure(traceback.format_exc()) - a plain string. That's the one
   Failure shape in the whole convention that wasn't an Exception
   instance, so a caller doing `str(failure.unwrap_error())` worked by
   accident but anything wanting .title/.message/.full_message like the
   other branches provide would not. Fixed by adding CompilationError
   (app/core/errors.py) and narrowing the bare `except:` to
   `except Exception:`.

2. Three other bare `except:` clauses existed outside the Result-monad
   convention (app/gui/results_frame/table_result_frame/
   map_visualization.py's temp-file cleanup, and two in
   ai_assistant/BandsPlaywright.py's scraping retry logic). All three
   are fixed the same way: narrowed to the specific exception actually
   expected (Exception for the cleanup; PlaywrightTimeout, already
   imported but never used, for the scrape probes) so a genuine bug
   can't be silently swallowed and mistaken for the expected "didn't
   find it in time" case - confirmed directly below that the old bare
   except actually did mask a real bug as fabricated-looking success
   data, not just a theoretical risk.
"""

import logging

import pytest


# ---------------------------------------------------------------------------
# 1. No bare `except:` anywhere in application code (repo-wide guard)
# ---------------------------------------------------------------------------

from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parent.parent
_BARE_EXCEPT_RE = re.compile(r"^\s*except\s*:")


def test_no_bare_except_clauses_in_app_or_ai_assistant():
    offenders = []
    for directory in ("app", "ai_assistant"):
        for path in (REPO_ROOT / directory).rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                if _BARE_EXCEPT_RE.match(line):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")

    assert offenders == [], (
        "Found bare 'except:' clause(s) - these also swallow SystemExit/"
        f"KeyboardInterrupt/GeneratorExit, not just Exception: {offenders}"
    )


# ---------------------------------------------------------------------------
# 2. CompilationError
# ---------------------------------------------------------------------------


def test_compilation_error_carries_title_message_and_traceback():
    from app.core.errors import CompilationError

    err = CompilationError("boom", "Traceback (most recent call last):\n...")
    assert err.title == "Compilation Error"
    assert err.message == "boom"
    assert err.traceback_text.startswith("Traceback")
    assert "boom" in err.full_message
    assert isinstance(err, Exception)


def test_compilation_error_full_message_without_traceback_text():
    from app.core.errors import CompilationError

    err = CompilationError("boom")
    assert err.full_message == "Compilation Error: boom"


# ---------------------------------------------------------------------------
# 3. compile_to_python()'s catch-all branch now wraps a typed exception
# ---------------------------------------------------------------------------


def test_compile_to_python_wraps_unexpected_errors_in_compilation_error(
    monkeypatch, caplog
):
    from app.core.errors import CompilationError
    from app.core.result_monad import Failure
    import app.etl.controllers as controllers

    def _boom(*_args, **_kwargs):
        raise ValueError("simulated bug inside the compiler itself")

    monkeypatch.setattr(controllers.parser, "parse", _boom)

    with caplog.at_level(logging.DEBUG, logger="app.etl.controllers"):
        result = controllers.compile_to_python("SELECT * FROM {csv:data.csv};")

    assert isinstance(result, Failure)
    error = result.unwrap_error()
    assert isinstance(error, CompilationError)
    assert "simulated bug inside the compiler itself" in error.message
    assert "ValueError" in error.traceback_text

    error_records = [
        r for r in caplog.records
        if r.name == "app.etl.controllers" and r.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert error_records[0].exc_info is not None


def test_compile_to_python_still_returns_the_typed_parser_error_for_real_syntax_errors():
    """The LexerError/ParserError branch (unaffected by this item) still
    takes priority over the new catch-all - this item only changed what
    happens when neither of those is what went wrong."""
    from app.core.errors import ParserError, LexerError
    from app.core.result_monad import Failure
    from app.etl.controllers import compile_to_python

    result = compile_to_python("SELECT * FROM WHERE age > 30")
    assert isinstance(result, Failure)
    assert isinstance(result.unwrap_error(), (ParserError, LexerError))


# ---------------------------------------------------------------------------
# 4. ai_assistant/BandsPlaywright.py's narrowed except
# ---------------------------------------------------------------------------


class _FakePage:
    """Drives scrape_band_info_robust()'s wait_for_selector() call to raise
    whatever exception the test wants, instead of a real Playwright
    timeout, to prove the narrowed `except PlaywrightTimeout:` only
    swallows an actual timeout."""

    def __init__(self, wait_for_selector_error, evaluate_result):
        self._wait_for_selector_error = wait_for_selector_error
        self._evaluate_result = evaluate_result
        self.evaluate_called = False

    def goto(self, *_args, **_kwargs):
        pass

    def wait_for_selector(self, *_args, **_kwargs):
        raise self._wait_for_selector_error

    def locator(self, *_args, **_kwargs):
        class _NoMatches:
            def count(self):
                return 0

        return _NoMatches()

    def evaluate(self, *_args, **_kwargs):
        self.evaluate_called = True
        return self._evaluate_result


class _FakeContext:
    def __init__(self, page):
        self._page = page

    def new_page(self):
        return self._page

    def close(self):
        pass


class _FakeBrowser:
    def __init__(self, page):
        self._context = _FakeContext(page)

    def new_context(self, *_args, **_kwargs):
        return self._context


class _FakeChromium:
    def __init__(self, page):
        self._browser = _FakeBrowser(page)

    def launch(self, *_args, **_kwargs):
        return self._browser


class _FakePlaywright:
    def __init__(self, page):
        self.chromium = _FakeChromium(page)


class _FakeSyncPlaywrightCtx:
    def __init__(self, page):
        self._page = page

    def __enter__(self):
        return _FakePlaywright(self._page)

    def __exit__(self, *_exc):
        return False


@pytest.fixture
def bands_playwright(monkeypatch):
    import ai_assistant.BandsPlaywright as bands_playwright_module

    monkeypatch.setattr(bands_playwright_module.time, "sleep", lambda *_: None)
    return bands_playwright_module


def test_a_genuine_timeout_is_still_treated_as_no_table_found(bands_playwright, monkeypatch):
    """Control case: narrowing the except must not break the legitimate
    "table isn't on this tab yet" retry behavior a real Playwright
    TimeoutError represents."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    page = _FakePage(
        wait_for_selector_error=PlaywrightTimeout("no element found in time"),
        evaluate_result=[{"name": "B1", "description": "Band 1", "unit": "N/A"}],
    )
    monkeypatch.setattr(
        bands_playwright, "sync_playwright", lambda: _FakeSyncPlaywrightCtx(page)
    )

    result = bands_playwright.scrape_band_info_robust("https://example.invalid/dataset")

    assert page.evaluate_called
    assert result == [{"name": "B1", "description": "Band 1", "unit": "N/A"}]


def test_a_non_timeout_bug_is_no_longer_silently_swallowed_as_no_table_found(
    bands_playwright, monkeypatch, caplog
):
    """This is the actual bug the old bare `except:` caused: any error
    during wait_for_selector() - not just a timeout - was caught and
    turned into has_table = False, letting execution fall through to
    evaluate() and return whatever it found, which could look like
    successful data despite a real bug having fired first. Confirmed by
    temporarily reverting this fix (git stash) and observing exactly
    this: evaluate() still ran and returned fabricated-looking data.

    With the narrowed `except PlaywrightTimeout:`, a different exception
    now propagates to the outer `except Exception:` instead, which logs
    it and retries - it must never reach evaluate() on that attempt."""
    page = _FakePage(
        wait_for_selector_error=TypeError("simulated real bug, not a timeout"),
        evaluate_result=[{"name": "SHOULD_NOT_BE_RETURNED"}],
    )
    monkeypatch.setattr(
        bands_playwright, "sync_playwright", lambda: _FakeSyncPlaywrightCtx(page)
    )

    with caplog.at_level(logging.DEBUG, logger="ai_assistant.BandsPlaywright"):
        result = bands_playwright.scrape_band_info_robust("https://example.invalid/dataset")

    assert not page.evaluate_called
    assert result == []
    assert any(
        r.name == "ai_assistant.BandsPlaywright" and r.levelno == logging.ERROR
        for r in caplog.records
    )
    assert "simulated real bug, not a timeout" in caplog.text
