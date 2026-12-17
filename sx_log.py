"""Local diagnostic log for errors that SceneryX deliberately survives.

Many places catch an error so that one bad package or one locked file does not stop the
whole app. Before, those errors vanished (``except Exception: pass``). Call
``sx_log.swallowed("where", err)`` instead: the app carries on exactly as before, but the
error is written to %APPDATA%\\SceneryX\\logs\\sceneryx.log (local file, 3 x 1 MB, never sent)
and to the bug reporter's in-memory log, so it shows up in a bug report the user chooses to send.

Each place is logged at most MAX_PER_CONTEXT times per session (a loop that fails on every
tick cannot fill the disk).
"""
import logging
import os
import threading
import traceback

MAX_PER_CONTEXT = 20
_lock = threading.Lock()
_counts = {}
_logger = None


def log_dir():
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "logs")


def get_logger():
    global _logger
    if _logger is not None:
        return _logger
    with _lock:
        if _logger is not None:
            return _logger
        logger = logging.getLogger("sceneryx")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            try:
                from logging.handlers import RotatingFileHandler

                os.makedirs(log_dir(), exist_ok=True)
                handler = RotatingFileHandler(
                    os.path.join(log_dir(), "sceneryx.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
                )
                handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
                logger.addHandler(handler)
            except Exception:
                logger.addHandler(logging.NullHandler())
        _logger = logger
        return logger


def swallowed(context, err=None, level="WARNING"):
    """Record an error the caller has decided to survive. Never raises."""
    try:
        with _lock:
            n = _counts.get(context, 0) + 1
            _counts[context] = n
        if n > MAX_PER_CONTEXT:
            return
        detail = f"{type(err).__name__}: {err}" if err is not None else "error"
        suffix = " (further errors here are not logged this session)" if n == MAX_PER_CONTEXT else ""
        tb = ""
        if isinstance(err, BaseException) and err.__traceback__ is not None:
            tb = "".join(traceback.format_exception(type(err), err, err.__traceback__, limit=4)).rstrip()
        get_logger().log(getattr(logging, level, logging.WARNING), "%s: %s%s%s", context, detail, suffix, ("\n" + tb) if tb else "")
        try:
            import flight_bug_reporter

            flight_bug_reporter.log_event(level, f"{context}: {detail}")
        except Exception:
            pass
    except Exception:
        pass


def counts():
    with _lock:
        return dict(_counts)
