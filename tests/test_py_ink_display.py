"""

MIT License

Copyright (c) 2025 Velotales

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Unit tests for pyInkDisplay.py
"""

from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from pyinkdisplay.pyInkDisplay import EPDNotFoundError, PyInkDisplay


@patch("omni_epd.displayfactory.load_display_driver")
def test_load_display_driver_success(mock_load):
    """Test successful display driver loading."""
    mock_epd = MagicMock()
    mock_load.return_value = mock_epd

    display = PyInkDisplay()
    display.loadDisplayDriver("test_driver")

    mock_load.assert_called_once_with("test_driver")
    assert display.epd == mock_epd


@patch("omni_epd.displayfactory.load_display_driver")
def test_load_display_driver_not_found(mock_load):
    """Test handling of EPD not found."""
    mock_load.side_effect = EPDNotFoundError("Driver not found")

    display = PyInkDisplay()

    with pytest.raises(EPDNotFoundError):
        display.loadDisplayDriver("invalid_driver")


@patch("omni_epd.displayfactory.load_display_driver")
def test_load_display_driver_general_error(mock_load):
    """Test handling of general errors in display driver loading."""
    mock_load.side_effect = Exception("General error")

    display = PyInkDisplay()

    with pytest.raises(Exception, match="General error"):
        display.loadDisplayDriver("test_driver")


def test_display_image_success():
    """Test successful image display."""
    display = PyInkDisplay()
    display.epd = MagicMock()
    display.epd.width = 100
    display.epd.height = 100

    image = Image.new("RGB", (100, 100))

    display.displayImage(image)

    display.epd.prepare.assert_called_once()
    display.epd.clear.assert_called_once()
    display.epd.display.assert_called_once_with(image)


def test_display_image_no_epd():
    """Test display image without loaded EPD."""
    display = PyInkDisplay()

    image = Image.new("RGB", (100, 100))

    with pytest.raises(RuntimeError, match="EPD driver not loaded"):
        display.displayImage(image)


def test_display_image_resize_error_propagates():
    """A resize failure must propagate out of displayImage.

    Previously the exception was swallowed and the caller could not tell
    whether display succeeded — on battery this caused the device to set
    the alarm and shut down with an unchanged frame.
    """
    display = PyInkDisplay()
    display.epd = MagicMock()
    display.epd.width = 800
    display.epd.height = 480

    image = Image.new("RGB", (100, 100))
    image.resize = MagicMock(side_effect=Exception("Resize error"))

    with pytest.raises(Exception, match="Resize error"):
        display.displayImage(image)

    # The display should not have been written to
    display.epd.prepare.assert_not_called()
    display.epd.clear.assert_not_called()
    display.epd.display.assert_not_called()


def _panelWithPassTimes(seconds):
    """A 7in3f display whose clear/display passes take the given fake seconds."""
    clock = [0.0]
    durations = iter(seconds)

    def refreshPass(*args):
        clock[0] += next(durations)

    display = PyInkDisplay()
    display.epdType = "waveshare_epd.epd7in3f"
    display.epd = MagicMock(width=800, height=480)
    display.epd.clear.side_effect = refreshPass
    display.epd.display.side_effect = refreshPass
    return display, patch("time.monotonic", lambda: clock[0])


@pytest.mark.parametrize(
    "passes, attempts, succeeded",
    [
        ([31, 32], 1, True),
        # a no-op, then a good refresh
        ([4, 4, 31, 32], 2, True),
        # only one of the two passes ran
        ([31, 12, 31, 32], 2, True),
        ([4, 4, 4, 4, 4, 4], 3, False),
    ],
)
def test_display_image_retries_short_refresh(passes, attempts, succeeded):
    display, fakeClock = _panelWithPassTimes(passes)

    with fakeClock:
        result = display.displayImage(Image.new("RGB", (800, 480)))

    assert result is succeeded
    assert display.epd.prepare.call_count == attempts
    assert display.epd.sleep.call_count == attempts


def test_display_image_logs_each_refresh_duration(caplog):
    display, fakeClock = _panelWithPassTimes([31, 32])

    with fakeClock, caplog.at_level("INFO"):
        display.displayImage(Image.new("RGB", (800, 480)))

    assert "clear 31s, display 32s" in caplog.text


def test_display_image_does_not_judge_unknown_panels():
    display, fakeClock = _panelWithPassTimes([1, 1])
    display.epdType = "waveshare_epd.epd2in13_V2"

    with fakeClock:
        assert display.displayImage(Image.new("RGB", (800, 480))) is True

    assert display.epd.prepare.call_count == 1
