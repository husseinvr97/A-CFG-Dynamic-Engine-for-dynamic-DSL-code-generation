"""
Regression tests for quality scan item 7/12: replacing print()-based
"logging" with the standard logging module app-wide.

Three layers of coverage, matched to what this sandbox can actually run:

1. ``app.core.logging_config`` itself (pure stdlib, always importable).
2. Live, end-to-end ``caplog`` tests against the handful of converted
   modules that import cleanly here: app/cv/detector.py (cv2 is
   installed), app/etl/controllers.py and
   app/etl/autoComplete/metadat_provider.py (pure pandas/stdlib), and
   ai_assistant/BandsPlaywright.py (playwright is installed, mocked so no
   real browser/network is needed).
3. A static source-text check for every other converted file. Several of
   them can't be imported in this sandbox at all - not because of
   anything this change did, but because of pre-existing missing
   dependencies - so a live execution test isn't possible for them
   without inventing/installing those dependencies:

   - app/gui/ui_compiler.py, app/gui/vertical_tab_view/content_frame.py,
     app/gui/results_frame/table_result_frame/table_frame.py and
     .../map_visualization.py all transitively import
     app/gui/results_frame/python_frame.py, which does ``import black``
     (not installed here) - confirmed by actually trying the import
     under tests/gui_stubs.py's fake customtkinter/tkinter and watching
     it fail at that line, the same category of gap
     tests/test_gui_constructors.py already documents for
     black/tksheet/mplcursors/folium.
   - ai_assistant/GEEQueryAssistant.py imports langchain_chroma,
     langchain_openai, langchain_ollama and
     langchain_nvidia_ai_endpoints (none installed here).
   - ai_assistant/ThreadScrapper.py and ai_assistant/main.py import tqdm
     (not installed here) and/or GEEQueryAssistant.

   For these, the static check (every print() call site gone, a
   `logging`/`logger` setup present) is paired with a full-repo scan
   (`test_no_stray_print_calls_outside_scoped_exceptions`) that fails the
   build the moment a new bare print() creeps into app/ or ai_assistant/
   outside the two call sites this item deliberately left alone.
"""

import logging
import os
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gui_stubs  # noqa: E402


# ---------------------------------------------------------------------------
# 1. app.core.logging_config
# ---------------------------------------------------------------------------


@pytest.fixture
def restore_root_logger():
    """Save/restore the root logger's level and handlers around a test that
    calls configure_logging(), so it can't leak configuration into other
    tests (including pytest's own caplog handler)."""
    root = logging.getLogger()
    original_level = root.level
    original_handlers = list(root.handlers)
    try:
        yield root
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)


def test_resolve_log_level_defaults_to_info(monkeypatch):
    from app.core.logging_config import resolve_log_level

    monkeypatch.delenv("QUERYFLOW_LOG_LEVEL", raising=False)
    assert resolve_log_level() == logging.INFO


def test_resolve_log_level_honors_env_var_override(monkeypatch):
    from app.core.logging_config import resolve_log_level

    monkeypatch.setenv("QUERYFLOW_LOG_LEVEL", "DEBUG")
    assert resolve_log_level() == "DEBUG"
    # ... and still wins over an explicit default passed by the caller.
    assert resolve_log_level(default=logging.ERROR) == "DEBUG"


def test_configure_logging_sets_requested_level_and_installs_a_handler(
    restore_root_logger,
):
    from app.core.logging_config import configure_logging

    restore_root_logger.handlers = []
    configure_logging(level=logging.DEBUG)

    assert restore_root_logger.level == logging.DEBUG
    assert len(restore_root_logger.handlers) >= 1


def test_configure_logging_is_a_no_op_once_handlers_exist(restore_root_logger):
    """logging.basicConfig() (which configure_logging() wraps) only installs
    handlers the first time - this is what makes it safe to call from both
    main.py and ui_compiler.py's own __main__ block without duplicating
    output lines."""
    from app.core.logging_config import configure_logging

    restore_root_logger.handlers = []
    configure_logging(level=logging.WARNING)
    handler_count_after_first_call = len(restore_root_logger.handlers)

    configure_logging(level=logging.DEBUG)
    assert len(restore_root_logger.handlers) == handler_count_after_first_call
    # The level from the first call wins; basicConfig truly no-ops.
    assert restore_root_logger.level == logging.WARNING


# ---------------------------------------------------------------------------
# 2. Live caplog tests against modules that import cleanly in this sandbox
# ---------------------------------------------------------------------------


def test_detector_logs_debug_message_instead_of_printing(caplog):
    import queue
    import threading
    from app.cv.detector import BirdDetector

    q = queue.Queue()
    sentinel = object()
    q.put(sentinel)

    # run() always releases this lock in its finally block (the real
    # caller, read_and_detect(), acquires it before starting the thread),
    # so the test has to acquire it up front too.
    lock = threading.Lock()
    lock.acquire()

    detector = BirdDetector(
        queue=q, sentinel=sentinel, lock=lock, res={}, birdsCascade=None,
    )

    with caplog.at_level(logging.DEBUG, logger="app.cv.detector"):
        detector.run()

    assert any(
        record.name == "app.cv.detector" and "Detecting" in record.message
        for record in caplog.records
    )


def test_execute_python_code_logs_exception_on_failure(caplog):
    from app.etl.controllers import execute_python_code

    with caplog.at_level(logging.DEBUG, logger="app.etl.controllers"):
        result = execute_python_code("transformed_data = 1 / 0")

    assert result.__class__.__name__ == "Failure"
    error_records = [
        r for r in caplog.records
        if r.name == "app.etl.controllers" and r.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert "Execution of generated Python code failed" in error_records[0].message
    # logger.exception() must carry the traceback, same information the old
    # print(ex); print(traceback.format_exc()) pair used to dump to stdout.
    assert error_records[0].exc_info is not None
    assert "ZeroDivisionError" in caplog.text


def test_metadata_provider_register_datasource_logs_at_debug(caplog):
    from app.etl.autoComplete.metadat_provider import MetadataProvider

    with caplog.at_level(
        logging.DEBUG, logger="app.etl.autoComplete.metadat_provider"
    ):
        provider = MetadataProvider()
        provider.register_datasource("csv:new_source.csv", ["a", "b"])

    assert any(
        r.name == "app.etl.autoComplete.metadat_provider"
        and r.levelno == logging.DEBUG
        and "Registered csv:new_source.csv with 2 columns" in r.message
        for r in caplog.records
    )


def test_metadata_provider_load_failure_logs_exception_at_error(caplog, tmp_path):
    from app.etl.autoComplete.metadat_provider import MetadataProvider

    missing_csv = tmp_path / "does_not_exist.csv"
    provider = MetadataProvider()

    with caplog.at_level(
        logging.DEBUG, logger="app.etl.autoComplete.metadat_provider"
    ):
        result = provider.load_datasource_from_file(f"csv:{missing_csv}")

    assert result is None
    error_records = [
        r for r in caplog.records
        if r.name == "app.etl.autoComplete.metadat_provider"
        and r.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert "failed" in error_records[0].message
    assert error_records[0].exc_info is not None


def test_bands_playwright_logs_error_after_exhausting_retries(caplog, monkeypatch):
    """Drives the except-block in scrape_band_info_robust() via a fake
    sync_playwright (no real browser/network involved), confirming the
    final-attempt failure is logged at ERROR with the traceback attached,
    matching the old print(f"... Failed to scrape {url}: {e}") behavior
    minus the need to parse stdout to find it."""
    import ai_assistant.BandsPlaywright as bands_playwright

    class _FailingPage:
        def goto(self, *a, **kw):
            raise RuntimeError("simulated navigation failure")

    class _FailingContext:
        def new_page(self):
            return _FailingPage()

        def close(self):
            pass

    class _FailingBrowser:
        def new_context(self, *a, **kw):
            return _FailingContext()

    class _FailingChromium:
        def launch(self, *a, **kw):
            return _FailingBrowser()

    class _FailingPlaywright:
        chromium = _FailingChromium()

    class _FakeSyncPlaywrightCtx:
        def __enter__(self):
            return _FailingPlaywright()

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        bands_playwright, "sync_playwright", lambda: _FakeSyncPlaywrightCtx()
    )
    monkeypatch.setattr(bands_playwright.time, "sleep", lambda *_: None)

    with caplog.at_level(logging.DEBUG, logger="ai_assistant.BandsPlaywright"):
        result = bands_playwright.scrape_band_info_robust("https://example.invalid/dataset")

    assert result == []
    error_records = [
        r for r in caplog.records
        if r.name == "ai_assistant.BandsPlaywright" and r.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert "Failed to scrape" in error_records[0].message
    assert error_records[0].exc_info is not None
    assert "simulated navigation failure" in caplog.text


# ---------------------------------------------------------------------------
# 3. Static checks for files this sandbox can't import end-to-end
# ---------------------------------------------------------------------------

# Files converted in this item whose own import chain is blocked here by a
# pre-existing missing dependency (see module docstring), so they're
# verified by source inspection rather than live execution.
STATICALLY_CHECKED_CONVERTED_FILES = [
    "app/gui/ui_compiler.py",
    "app/gui/results_frame/table_result_frame/map_visualization.py",
    "app/gui/results_frame/table_result_frame/table_frame.py",
    "app/gui/vertical_tab_view/content_frame.py",
    "ai_assistant/GEEQueryAssistant.py",
    "ai_assistant/ThreadScrapper.py",
    "ai_assistant/main.py",
]


@pytest.mark.parametrize("relative_path", STATICALLY_CHECKED_CONVERTED_FILES)
def test_converted_file_has_no_print_calls_left(relative_path):
    source = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    assert "print(" not in source, (
        f"{relative_path} still contains a bare print() call that should "
        "have become a logging call (quality scan item 7/12)"
    )


@pytest.mark.parametrize("relative_path", STATICALLY_CHECKED_CONVERTED_FILES)
def test_converted_file_sets_up_a_module_logger(relative_path):
    source = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    assert "import logging" in source
    assert "logger = logging.getLogger(__name__)" in source


# ---------------------------------------------------------------------------
# Repo-wide regression guard
# ---------------------------------------------------------------------------

#: Files this item deliberately left using print() - see HANDOVER-style
#: scoping note: the compiler's lex/yacc REPL (python -m app.compiler lex)
#: prints its results directly to the user running it interactively, which
#: is the tool's actual output, not diagnostic logging; test.py is an
#: unmaintained, standalone manual demo script outside the pytest suite,
#: equally not an application code path. Converting either to logging would
#: suppress output the person running them is meant to see by default.
PRINT_ALLOWLISTED_FILES = {
    REPO_ROOT / "app" / "compiler" / "__init__.py",
}

#: Directories this check scans. Anything under tests/ is allowed to print
#: (pytest output, debugging aids) and isn't "application" code.
SCANNED_DIRECTORIES = ["app", "ai_assistant"]

_PRINT_CALL_RE = re.compile(r"\bprint\s*\(")


def test_no_stray_print_calls_outside_scoped_exceptions():
    offenders = []
    for directory in SCANNED_DIRECTORIES:
        for path in (REPO_ROOT / directory).rglob("*.py"):
            if path in PRINT_ALLOWLISTED_FILES:
                continue
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if _PRINT_CALL_RE.search(line):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")

    assert offenders == [], (
        "Found print() call(s) outside the two files this item scoped out "
        f"(see PRINT_ALLOWLISTED_FILES): {offenders}"
    )
