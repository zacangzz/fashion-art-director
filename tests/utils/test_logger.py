"""Logger formatting, request ID context injection, and handler hygiene tests.

Reading order:
1. Standard Cloud Logging formatter test (`test_logger_stdout_output`).
2. Request ID contextvar injection test (`test_logger_request_id_injection`).
3. FileHandler absence check (`test_no_log_files_created`).
"""

import logging

from app.utils.logger import get_logger, set_request_context


def test_logger_stdout_output() -> None:
    """Verify log record formatting includes module name and default request tag."""
    root_logger = get_logger("test_module")
    root_handler = root_logger.handlers[0] if root_logger.handlers else root_logger.parent.handlers[0]

    record = root_logger.makeRecord(
        name="studio.test_module",
        level=logging.INFO,
        fn="test_logger.py",
        lno=15,
        msg="Hello Cloud Logging",
        args=(),
        exc_info=None,
    )
    for f in root_handler.filters:
        f.filter(record)
    formatted = root_handler.format(record)
    assert "Hello Cloud Logging" in formatted
    assert "[studio.test_module]" in formatted
    assert "[req:none]" in formatted


def test_logger_request_id_injection() -> None:
    """Verify request ID context is injected into formatted records and cleaned up."""
    root_logger = get_logger("test_req_module")
    root_handler = root_logger.handlers[0] if root_logger.handlers else root_logger.parent.handlers[0]

    set_request_context(request_id="req_abc123_xyz")
    try:
        record = root_logger.makeRecord(
            name="studio.test_req_module",
            level=logging.INFO,
            fn="test_logger.py",
            lno=30,
            msg="Processing request",
            args=(),
            exc_info=None,
        )
        for f in root_handler.filters:
            f.filter(record)
        formatted = root_handler.format(record)
        assert "[req:req_abc123_xyz]" in formatted
        assert "Processing request" in formatted
    finally:
        set_request_context(request_id=None)


def test_no_log_files_created() -> None:
    """Verify studio root logger writes to stdout/memory rather than local log files."""
    root_logger = logging.getLogger("studio")
    for handler in root_logger.handlers:
        assert not isinstance(handler, logging.FileHandler)
