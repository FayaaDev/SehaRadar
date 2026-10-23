"""Identity-only JSONL transport. One producer process owns each configured file.

Stdlib-only: CD/native may install this file independently and call
configure_producer_logging(log). Unconfigured producers create no files.
Size rotation and budget pruning run on startup and writes.
Records have no age expiry; the 4 MiB per-producer budget may evict them.
"""

import json
import logging
import os
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

MAX_LINE = 16500  # monitor reads at most 17000 bytes including the newline
MAX_BYTES = 1024 * 1024
BUDGET = 4 * MAX_BYTES
SHARED_BUDGET = 64 * MAX_BYTES
# Backend, worker, renderer, native; spool allocation includes its rollback journal.
SPOOL_BUDGET = SHARED_BUDGET - 4 * BUDGET
BACKUPS = 30


def producer_log_files(path):
    """Existing segments, oldest first, for read-only collection/budget accounting."""
    path = os.fspath(path)
    return [name for name in [*(path + "." + str(i) for i in range(BACKUPS, 0, -1)), path]
            if os.path.isfile(name)]


class ProducerLogHandler(RotatingFileHandler):
    """Only monitoring envelopes, never arbitrary logger messages or exceptions."""

    def __init__(self, path, *, group=None):
        path = Path(path)
        self._group = group
        if not path.parent.exists():
            path.parent.mkdir(mode=0o750 if group is not None else 0o700, parents=True)
            if group is not None:
                os.chown(path.parent, -1, group)
        # An empty file lets the reader activate before the first fallback event.
        super().__init__(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
        self.name = "monitoring-producer-jsonl"
        try:
            self._maintain()
        except Exception:
            self.close()
            raise

    def _open(self):
        # No process-wide umask change; new files remain private after rollover too.
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            if self._group is not None:
                os.fchown(fd, -1, self._group)
            os.fchmod(fd, 0o640 if self._group is not None else 0o600)
            return os.fdopen(fd, "a", encoding="utf-8")
        except Exception:
            os.close(fd)
            raise

    def _maintain(self):
        active = Path(self.baseFilename)
        used = active.stat().st_size if active.exists() else 0
        for index in range(1, self.backupCount + 1):
            path = Path(self.baseFilename + "." + str(index))
            if not path.exists():
                continue
            stat = path.stat()
            if used + stat.st_size > BUDGET:
                path.unlink()
            else:
                used += stat.st_size

    def shouldRollover(self, record):
        # Stdlib counts characters; the disk budget and reader limit count bytes.
        if self.stream is None:
            self.stream = self._open()
        return os.fstat(self.stream.fileno()).st_size + len(self.format(record).encode("utf-8")) + 1 >= self.maxBytes

    def emit(self, record):
        try:
            raw = json.loads(record.getMessage())
            if (not isinstance(raw, dict) or set(raw) != {"monitoring_event"}
                    or not isinstance(raw["monitoring_event"], dict)
                    or raw["monitoring_event"].get("schema_version") != 1):
                return
            line = json.dumps(raw, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            if len(line.encode("utf-8")) + 1 > MAX_LINE:
                return
        except (ValueError, TypeError):
            return
        # Copy only the bounded transport message; omit inherited formatter,
        # exception text and stack_info. Validation belongs to the event writer.
        clean = logging.LogRecord(record.name, record.levelno, "", 0, line, (), None)
        self._maintain()
        super().emit(clean)
        self._maintain()

    def handleError(self, record):
        # record_event must return dropped rather than falsely claiming logged.
        raise OSError("Monitoring producer log write unavailable") from None


_configuration_lock = threading.Lock()


def configure_producer_logging(logger=None, *, path=None):
    """Attach once to the supplied producer logger; never install a root handler.

    External producers supply their own logger and MONITORING_LOG_PATH. Files
    must be single-writer, on a persistent directory mounted read-only by monitor.
    Setup failures emit one fixed stderr diagnostic and return None. Write errors
    still propagate to the caller's best-effort observation guard. External/root
    producers can set MONITORING_LOG_GROUP to monitor's shared read-only GID;
    they must belong to that group and pre-existing directories must be traversable.
    """
    path = path if path is not None else os.environ.get("MONITORING_LOG_PATH", "")
    if not path:
        return None
    logger = logger if logger is not None else logging.getLogger("newsletter.monitoring_events")
    with _configuration_lock:
        for handler in logger.handlers:
            # The CLI is loaded as __main__; lazy imports must find it too.
            if handler.name == "monitoring-producer-jsonl":
                return handler
        try:
            group = os.environ.get("MONITORING_LOG_GROUP", "")
            handler = ProducerLogHandler(path, group=int(group) if group else None)
        except Exception:
            # Independent of logging/DB, bounded, and contains no path/exception.
            try:
                os.write(2, b'{"monitoring_error":"producer_log_setup_unavailable"}\n')
            except OSError:
                pass
            return None
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        return handler


if __name__ == "__main__":
    import runpy
    import sys

    configure_producer_logging()
    module = sys.argv.pop(1)
    sys.argv[0] = module
    runpy.run_module(module, run_name="__main__", alter_sys=True)
