import logging
import os
import subprocess
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from pyinkdisplay.pyLoggingConfig import flushLogs, setupLogging


def test_setup_logging_console_calls_basicConfig():
    """Console backend calls logging.basicConfig with INFO level."""
    with patch("pyinkdisplay.pyLoggingConfig.logging.basicConfig") as mock_config:
        setupLogging({"backend": "console", "level": "INFO"})
    mock_config.assert_called_once()
    call_kwargs = mock_config.call_args[1]
    assert call_kwargs["level"] == logging.INFO


def test_setup_logging_defaults_to_console():
    """Empty config dict uses console backend at INFO level."""
    with patch("pyinkdisplay.pyLoggingConfig.logging.basicConfig") as mock_config:
        setupLogging({})
    mock_config.assert_called_once()


def test_setup_logging_syslog_adds_handler():
    """Syslog backend adds a SysLogHandler to the root logger."""
    with (
        patch(
            "pyinkdisplay.pyLoggingConfig.logging.handlers.SysLogHandler"
        ) as mock_handler_cls,
        patch("pyinkdisplay.pyLoggingConfig.logging.getLogger") as mock_get_logger,
    ):
        mock_root = MagicMock()
        mock_get_logger.return_value = mock_root
        mock_handler_cls.return_value = MagicMock()

        setupLogging(
            {
                "backend": "syslog",
                "level": "WARNING",
                "syslog": {"host": "logserver.local", "port": "514"},
            }
        )

    mock_handler_cls.assert_called_once_with(address=("logserver.local", 514))
    mock_root.addHandler.assert_called_once()
    mock_root.setLevel.assert_called_once_with(logging.WARNING)


def test_setup_logging_loki_falls_back_to_console():
    """Loki backend logs a warning and falls back to console."""
    with (
        patch("pyinkdisplay.pyLoggingConfig.logging.basicConfig") as mock_config,
        patch("pyinkdisplay.pyLoggingConfig.logging.warning") as mock_warning,
    ):
        setupLogging({"backend": "loki"})
    mock_config.assert_called_once()
    mock_warning.assert_called_once()


def test_setup_logging_seq_calls_seqlog(monkeypatch):
    """Seq backend calls seqlog.log_to_seq with the configured URL."""
    mock_seqlog = MagicMock()
    monkeypatch.setitem(__import__("sys").modules, "seqlog", mock_seqlog)

    setupLogging(
        {
            "backend": "seq",
            "level": "DEBUG",
            "seq": {"url": "http://seq.local:5341"},
        }
    )

    mock_seqlog.log_to_seq.assert_called_once_with(
        server_url="http://seq.local:5341",
        level=logging.DEBUG,
        override_root_logger=False,
        force=True,
    )


def test_setup_logging_seq_falls_back_when_seqlog_missing():
    """Falls back to console logging when seqlog is not installed."""
    with (
        patch("pyinkdisplay.pyLoggingConfig.logging.basicConfig") as mock_config,
        patch(
            "builtins.__import__",
            side_effect=lambda name, *a, **kw: (
                (_ for _ in ()).throw(ImportError())
                if name == "seqlog"
                else __import__(name, *a, **kw)
            ),
        ),
    ):
        setupLogging({"backend": "seq", "seq": {"url": "http://seq.local:5341"}})
    mock_config.assert_called_once()


def test_flush_logs_drains_queue_before_flushing():
    """Records still queued must reach the batch before it is flushed."""
    calls = []
    handler = MagicMock()
    handler.log_queue.join.side_effect = lambda: calls.append("join")
    handler.flush.side_effect = lambda: calls.append("flush")

    with patch("pyinkdisplay.pyLoggingConfig.logging.getLogger") as mockGetLogger:
        mockGetLogger.return_value.handlers = [handler]
        flushLogs()

    assert calls == ["join", "flush"]


def test_flush_logs_gives_up_when_the_log_server_hangs():
    """An unreachable log server must not keep a battery device awake."""
    release = threading.Event()
    handler = MagicMock()
    handler.flush.side_effect = lambda: release.wait(5)

    with patch("pyinkdisplay.pyLoggingConfig.logging.getLogger") as mockGetLogger:
        mockGetLogger.return_value.handlers = [handler]
        started = time.monotonic()
        flushLogs(timeoutSeconds=0.1)
        elapsed = time.monotonic() - started
    release.set()

    assert elapsed < 2


_SEQ_DELIVERY_SCRIPT = """
import logging
import seqlog.structured_logging as sl

sent = []
sl.SeqLogHandler.publish_log_batch = lambda self, batch: sent.extend(
    r.getMessage() for r in batch
)

# Like the real modules, get a logger at import time, before logging is set up.
moduleLogger = logging.getLogger("pyinkdisplay.pyInkDisplay")
# A stray early message must not stop Seq being attached.
logging.warning("before setup")

from pyinkdisplay.pyLoggingConfig import flushLogs, setupLogging

setupLogging({"backend": "seq", "seq": {"url": "http://seq.invalid"}})
moduleLogger.info("from a module logger %d", 1)
logging.info("from the root logger %d", 2)
flushLogs()
print("|".join(sent))
"""


def test_seq_receives_messages_from_module_loggers():
    """Run in a subprocess because seqlog rewires logging globally."""
    pytest.importorskip("seqlog")

    result = subprocess.run(
        [sys.executable, "-c", _SEQ_DELIVERY_SCRIPT],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
        # pytest's import paths, which include the omni_epd stub CI relies on
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )

    assert "from a module logger 1" in result.stdout
    assert "from the root logger 2" in result.stdout
