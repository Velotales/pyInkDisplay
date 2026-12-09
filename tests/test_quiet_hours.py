"""
MIT License

Copyright (c) 2026 Velotales

Unit tests for quiet hours logic in pyInkPictureFrame.
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

from pyinkdisplay.pyInkPictureFrame import (
    continuousEpdUpdateLoop,
    isInQuietHours,
    pyInkPictureFrame,
    resolveNow,
    runBatteryMode,
    secondsUntilNextWake,
    secondsUntilQuietEnd,
)

# --- isInQuietHours ---


def test_isInQuietHours_before_midnight_is_inside_window():
    """22:30 is inside a 22:00-07:00 quiet window."""
    now = datetime(2026, 5, 1, 22, 30)
    assert isInQuietHours(now, {"start": "22:00", "end": "07:00"}) is True


def test_isInQuietHours_after_midnight_is_inside_window():
    """02:00 is inside a 22:00-07:00 quiet window."""
    now = datetime(2026, 5, 1, 2, 0)
    assert isInQuietHours(now, {"start": "22:00", "end": "07:00"}) is True


def test_isInQuietHours_midday_is_outside_window():
    """12:00 is outside a 22:00-07:00 quiet window."""
    now = datetime(2026, 5, 1, 12, 0)
    assert isInQuietHours(now, {"start": "22:00", "end": "07:00"}) is False


def test_isInQuietHours_exactly_at_start_is_inside():
    """22:00 exactly is inside the quiet window."""
    now = datetime(2026, 5, 1, 22, 0)
    assert isInQuietHours(now, {"start": "22:00", "end": "07:00"}) is True


def test_isInQuietHours_exactly_at_end_is_outside():
    """07:00 exactly is outside (end is exclusive)."""
    now = datetime(2026, 5, 1, 7, 0)
    assert isInQuietHours(now, {"start": "22:00", "end": "07:00"}) is False


def test_isInQuietHours_same_day_window():
    """03:00 is inside a same-day 02:00-06:00 quiet window."""
    now = datetime(2026, 5, 1, 3, 0)
    assert isInQuietHours(now, {"start": "02:00", "end": "06:00"}) is True


def test_isInQuietHours_outside_same_day_window():
    """08:00 is outside a same-day 02:00-06:00 quiet window."""
    now = datetime(2026, 5, 1, 8, 0)
    assert isInQuietHours(now, {"start": "02:00", "end": "06:00"}) is False


def test_isInQuietHours_no_config_returns_false():
    """None config always returns False."""
    now = datetime(2026, 5, 1, 22, 30)
    assert isInQuietHours(now, None) is False


# --- secondsUntilQuietEnd ---


def test_secondsUntilQuietEnd_after_midnight():
    """At 02:00, returns 5 hours (18000s) until 07:00."""
    now = datetime(2026, 5, 1, 2, 0, 0)
    result = secondsUntilQuietEnd(now, {"start": "22:00", "end": "07:00"})
    assert result == 5 * 3600


def test_secondsUntilQuietEnd_before_midnight():
    """At 22:30, returns 8.5 hours (30600s) until 07:00 next day."""
    now = datetime(2026, 5, 1, 22, 30, 0)
    result = secondsUntilQuietEnd(now, {"start": "22:00", "end": "07:00"})
    assert result == 8 * 3600 + 30 * 60


# --- integration: skip display during quiet hours ---


def test_continuousEpdUpdateLoop_skips_display_during_quiet_hours():
    """During quiet hours, the loop skips display without calling fetchImageFromUrl."""
    mock_alarm = MagicMock()
    mock_alarm.isSugarPowered.return_value = False
    mock_display = MagicMock()
    with (
        patch("pyinkdisplay.pyInkPictureFrame.isInQuietHours", return_value=True),
        patch("pyinkdisplay.pyInkPictureFrame.secondsUntilQuietEnd", return_value=60),
        patch("pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl") as mock_fetch,
        patch("pyinkdisplay.pyInkPictureFrame.time.sleep"),
    ):
        continuousEpdUpdateLoop(
            mock_display,
            mock_alarm,
            "http://example.com",
            alarmMinutes=0,
            quietConfig={"start": "22:00", "end": "07:00"},
        )
    mock_fetch.assert_not_called()
    mock_display.displayImage.assert_not_called()


def test_pyInkPictureFrame_quiet_hours_battery_falls_back_when_setAlarm_fails():
    """If setAlarm fails on the quiet-hours wake duration, fall back to
    alarmMinutes and still shut down.

    Without this, an alarm failure during quiet hours would propagate to the
    outer handler and exit without shutting down — battery drains to zero.
    """
    mock_alarm = MagicMock()
    mock_alarm.isSugarPowered.return_value = False  # battery

    # First call (quiet-hours wake) raises; fallback (alarmMinutes * 60) succeeds.
    mock_alarm.setAlarm.side_effect = [RuntimeError("pisugar not reachable"), None]

    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"quiet_hours": {"start": "22:00", "end": "07:00"}},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 30,
                "noShutdown": False,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm", return_value=mock_alarm),
        patch("pyinkdisplay.pyInkPictureFrame.isInQuietHours", return_value=True),
        patch(
            "pyinkdisplay.pyInkPictureFrame.secondsUntilQuietEnd", return_value=28800
        ),
        patch("pyinkdisplay.pyInkPictureFrame.getCurrentTag", return_value="v0.3.6"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter"),
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
    ):

        mock_args.return_value.config = "config.yaml"
        pyInkPictureFrame()

    # First setAlarm with quiet-end seconds, second with alarmMinutes fallback
    assert mock_alarm.setAlarm.call_count == 2
    first_call, second_call = mock_alarm.setAlarm.call_args_list
    assert first_call.kwargs == {"secondsInFuture": 28800}
    assert second_call.kwargs == {"secondsInFuture": 30 * 60}
    mock_run.assert_called_once_with(["sudo", "shutdown", "now"], check=True)


def test_pyInkPictureFrame_quiet_hours_battery_shuts_down():
    """On battery during quiet hours: set alarm and shut down immediately."""
    mock_alarm = MagicMock()
    mock_alarm.isSugarPowered.return_value = False  # battery

    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"quiet_hours": {"start": "22:00", "end": "07:00"}},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 120,
                "noShutdown": False,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm", return_value=mock_alarm),
        patch("pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl") as mock_fetch,
        patch("pyinkdisplay.pyInkPictureFrame.isInQuietHours", return_value=True),
        patch(
            "pyinkdisplay.pyInkPictureFrame.secondsUntilQuietEnd", return_value=28800
        ),
        patch("pyinkdisplay.pyInkPictureFrame.getCurrentTag", return_value="v0.3.6"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter"),
        patch("pyinkdisplay.pyInkPictureFrame.time.sleep") as mock_sleep,
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
    ):

        mock_args.return_value.config = "config.yaml"
        pyInkPictureFrame()

    mock_fetch.assert_not_called()
    mock_alarm.setAlarm.assert_called_once_with(secondsInFuture=28800)
    mock_run.assert_called_once_with(["sudo", "shutdown", "now"], check=True)
    mock_sleep.assert_not_called()


# --- resolveNow: quiet hours must not be decided from a stale boot clock ---


def test_resolveNow_uses_system_clock_once_synced():
    alarm = MagicMock()
    with patch("pyinkdisplay.pyInkPictureFrame.waitForClockSync", return_value=True):
        result = resolveNow(alarm)
    assert abs((datetime.now() - result).total_seconds()) < 5
    alarm.getRtcNow.assert_not_called()


def test_resolveNow_falls_back_to_rtc_when_clock_never_syncs():
    alarm = MagicMock()
    alarm.getRtcNow.return_value = datetime(2026, 12, 9, 7, 0, 5)
    with patch("pyinkdisplay.pyInkPictureFrame.waitForClockSync", return_value=False):
        assert resolveNow(alarm) == datetime(2026, 12, 9, 7, 0, 5)


def test_resolveNow_uses_system_clock_when_rtc_also_unavailable():
    alarm = MagicMock()
    alarm.getRtcNow.side_effect = RuntimeError("pisugar down")
    with patch("pyinkdisplay.pyInkPictureFrame.waitForClockSync", return_value=False):
        result = resolveNow(alarm)
    assert abs((datetime.now() - result).total_seconds()) < 5


def test_battery_quiet_check_uses_resolved_time_not_stale_clock():
    """A real 07:00 wake whose system clock still says 01:00 must not stay quiet."""
    realNow = datetime(2026, 12, 9, 7, 0, 30)
    seen = []

    def fakeIsInQuietHours(now, cfg):
        seen.append(now)
        return False

    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"quiet_hours": {"start": "22:00", "end": "07:00"}},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "e",
                "url": "http://x",
                "alarmMinutes": 120,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt"),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch("pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl"),
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch("pyinkdisplay.pyInkPictureFrame.resolveNow", return_value=realNow),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.isInQuietHours", fakeIsInQuietHours),
    ):
        mock_args.return_value.config = "x"
        alarm = MagicMock()
        alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = alarm
        pyInkPictureFrame()

    assert seen and all(t == realNow for t in seen)


# --- secondsUntilNextWake: skip pointless wakes inside the quiet window ---

QUIET = {"start": "22:00", "end": "07:00"}


def test_secondsUntilNextWake_normal_interval_when_next_wake_is_outside_quiet():
    assert secondsUntilNextWake(datetime(2026, 12, 9, 12, 0), 120, QUIET) == 7200


def test_secondsUntilNextWake_goes_straight_to_quiet_end_when_next_wake_is_quiet():
    # 23:37 + 120 min = 01:37, inside quiet hours: sleep until 07:00 instead.
    now = datetime(2026, 12, 8, 23, 37)
    assert secondsUntilNextWake(now, 120, QUIET) == 7 * 3600 + 23 * 60


def test_secondsUntilNextWake_before_window_start_targets_next_morning():
    # 21:55 + 120 min = 23:55, inside quiet hours: wake at 07:00 tomorrow.
    now = datetime(2026, 12, 8, 21, 55)
    assert secondsUntilNextWake(now, 120, QUIET) == 9 * 3600 + 5 * 60


def test_secondsUntilNextWake_without_quiet_config_uses_interval():
    assert secondsUntilNextWake(datetime(2026, 12, 8, 23, 37), 120, None) == 7200


def test_runBatteryMode_sets_alarm_to_quiet_end_when_next_wake_is_quiet():
    alarm = MagicMock()
    with (
        patch(
            "pyinkdisplay.pyInkPictureFrame.resolveNow",
            return_value=datetime(2026, 12, 8, 23, 37),
        ),
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run"),
        patch("pyinkdisplay.pyInkPictureFrame.publishBatteryLevel"),
    ):
        runBatteryMode(alarm, 120, None, False, quietConfig=QUIET)
    alarm.setAlarm.assert_called_once_with(secondsInFuture=7 * 3600 + 23 * 60)


def test_runBatteryMode_keeps_interval_when_next_wake_is_outside_quiet():
    alarm = MagicMock()
    with (
        patch(
            "pyinkdisplay.pyInkPictureFrame.resolveNow",
            return_value=datetime(2026, 12, 9, 12, 0),
        ),
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run"),
        patch("pyinkdisplay.pyInkPictureFrame.publishBatteryLevel"),
    ):
        runBatteryMode(alarm, 120, None, False, quietConfig=QUIET)
    alarm.setAlarm.assert_called_once_with(secondsInFuture=7200)
