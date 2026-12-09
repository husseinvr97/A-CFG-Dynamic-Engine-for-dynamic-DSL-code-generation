"""
Central logging configuration for the QueryFlow desktop application.

Quality scan item 7/12: the codebase used bare ``print`` calls all over
the GUI, ETL and AI-assistant layers for what was actually status/debug/
error reporting - no levels, no way to silence noisy debug traces in
production, no way to route output to a file, and no consistent way to
tell an informational message apart from a real error short of reading
the surrounding code.

This module is the one place that decides how that logging is *presented*
(format, destination, default verbosity). Every other module under
``app/`` and ``ai_assistant/`` only does::

    import logging
    logger = logging.getLogger(__name__)
    ...
    logger.debug(...) / logger.info(...) / logger.warning(...) / logger.exception(...)

and never calls :func:`logging.basicConfig` itself. That split matters:
if a library module configured logging as a side effect of being
imported, importing ``app`` from a test, a notebook, or another program
would silently install a global logging configuration nobody asked for.
Only real entry points (``main.py`` at the repo root and
``app/gui/ui_compiler.py``'s own ``if __name__ == "__main__":`` block)
call :func:`configure_logging`.
"""

from __future__ import annotations

import logging
import os

#: Default format: timestamp, level, logger name (which module logged it),
#: then the message - enough to tell *where* a line came from and *how
#: serious* it is without needing to grep the surrounding source.
DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
DEFAULT_DATEFMT = "%Y-%m-%d %H:%M:%S"

#: Environment variable that overrides the configured level without
#: touching code, e.g. ``QUERYFLOW_LOG_LEVEL=DEBUG python main.py`` to see
#: the verbose per-row/per-batch traces that are normally suppressed.
LOG_LEVEL_ENV_VAR = "QUERYFLOW_LOG_LEVEL"


def resolve_log_level(default: int | str = logging.INFO) -> int | str:
    """Return the effective log level: env var override, else ``default``."""
    return os.environ.get(LOG_LEVEL_ENV_VAR) or default


def configure_logging(level: int | str | None = None) -> None:
    """
    Configure the root logger for a QueryFlow entry point.

    Safe to call more than once in the same process: ``logging.basicConfig``
    is a no-op if the root logger already has handlers, so calling this from
    both ``main.py`` and a directly-run ``app/gui/ui_compiler.py`` never
    installs duplicate handlers.

    Args:
        level: Explicit level (name or numeric). If omitted, falls back to
            the ``QUERYFLOW_LOG_LEVEL`` environment variable, then to
            ``logging.INFO``.
    """
    logging.basicConfig(
        level=resolve_log_level(level if level is not None else logging.INFO),
        format=DEFAULT_FORMAT,
        datefmt=DEFAULT_DATEFMT,
    )
