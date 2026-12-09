"""Shared test fixtures."""

from datetime import datetime
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _no_real_clock_wait():
    """Stop pyInkPictureFrame tests polling timedatectl or sleeping for NTP.

    resolveNow has its own tests, which call the original function object.
    """
    with patch(
        "pyinkdisplay.pyInkPictureFrame.resolveNow",
        side_effect=lambda *a, **k: datetime.now(),
    ):
        yield
