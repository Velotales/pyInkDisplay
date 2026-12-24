"""

MIT License

Copyright (c) 2025 - 2026 Velotales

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

Unit tests for pyInkPictureFrame.py
"""

from unittest.mock import MagicMock, patch

import pytest

from pyinkdisplay.pyInkDisplay import EPDNotFoundError
from pyinkdisplay.pyInkPictureFrame import (
    _emergencyBatteryShutdown,
    continuousEpdUpdateLoop,
    loadConfig,
    mergeArgsAndConfig,
    parseArguments,
    pyInkPictureFrame,
    runBatteryMode,
)


def test_loadConfig_success():
    """Test loading config from YAML file."""
    with (
        patch("builtins.open"),
        patch("pyinkdisplay.pyInkPictureFrame.yaml.safe_load") as mock_yaml_load,
    ):
        mock_yaml_load.return_value = {"key": "value"}

        result = loadConfig("config.yaml")

        assert result == {"key": "value"}


def test_loadConfig_file_not_found():
    """Test loading config when file is not found."""
    with patch("builtins.open", side_effect=FileNotFoundError):
        result = loadConfig("missing.yaml")

        assert result == {}


def test_parseArguments():
    """Test parsing command line arguments."""
    with patch("pyinkdisplay.pyInkPictureFrame.argparse.ArgumentParser") as mock_parser:
        mock_args = MagicMock()
        mock_parser.return_value.parse_args.return_value = mock_args

        result = parseArguments()

        assert result == mock_args


def test_mergeArgsAndConfig():
    """Test merging arguments and config."""
    args = MagicMock()
    args.url = "http://example.com"
    args.alarmMinutes = 60  # Use correct argument name
    args.epd = None
    args.noShutdown = None

    config = {"url": "default.com", "alarmMinutes": 30}

    result = mergeArgsAndConfig(args, config)

    assert result["url"] == "http://example.com"  # Args take precedence
    assert result["alarmMinutes"] == 60  # Correct key


def test_mergeArgsAndConfig_noShutdown_true_in_config_only():
    """argparse `store_true` defaults to False (not None) — so a bare
    `noShutdown: true` in the YAML config must still merge to True.
    The previous `argVal if argVal is not None else bool(configVal)` guard
    swallowed the config value because False is not None.
    """
    args = MagicMock()
    args.url = "http://example.com"
    args.alarmMinutes = None
    args.epd = None
    args.noShutdown = False  # argparse store_true default

    config = {"noShutdown": True}

    result = mergeArgsAndConfig(args, config)

    assert result["noShutdown"] is True


def test_runBatteryMode_sets_alarm_and_shuts_down():
    """Battery mode sets alarm, publishes battery, and shuts down."""
    alarm = MagicMock()

    with (
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
        patch("pyinkdisplay.pyInkPictureFrame.publishBatteryLevel") as mock_pub,
    ):
        runBatteryMode(
            alarm, alarmMinutes=20, mqttConfig={"host": "localhost"}, noShutdown=False
        )

    alarm.setAlarm.assert_called_once_with(secondsInFuture=1200)
    mock_pub.assert_called_once_with(alarm, {"host": "localhost"})
    mock_run.assert_called_once_with(["sudo", "shutdown", "now"], check=True)


def test_runBatteryMode_no_shutdown_when_flag_set():
    """Battery mode skips shutdown when noShutdown=True."""
    alarm = MagicMock()

    with (
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
        patch("pyinkdisplay.pyInkPictureFrame.publishBatteryLevel"),
    ):
        runBatteryMode(alarm, alarmMinutes=20, mqttConfig=None, noShutdown=True)

    mock_run.assert_not_called()


def test_pyInkPictureFrame_calls_runBatteryMode_when_not_powered():
    """Main function calls runBatteryMode when PiSugar is not on mains power."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode") as mock_battery,
        patch("pyinkdisplay.pyInkPictureFrame.continuousEpdUpdateLoop") as mock_usb,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_battery.assert_called_once_with(mock_alarm, 20, None, True, quietConfig=None)
    mock_usb.assert_not_called()


def test_pyInkPictureFrame_calls_continuousLoop_when_powered():
    """Main function enters continuous loop when PiSugar is on mains power."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.checkAndApplyUpdate", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode") as mock_battery,
        patch("pyinkdisplay.pyInkPictureFrame.continuousEpdUpdateLoop") as mock_usb,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm_cls.return_value = mock_alarm
        mock_usb.return_value = False

        pyInkPictureFrame()

    mock_usb.assert_called_once()
    mock_battery.assert_not_called()


def test_pyInkPictureFrame_runs_battery_mode_when_loop_exits_on_power_loss():
    """When continuous loop returns True (power lost), runBatteryMode is called."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.checkAndApplyUpdate", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode") as mock_battery,
        patch("pyinkdisplay.pyInkPictureFrame.continuousEpdUpdateLoop") as mock_usb,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm_cls.return_value = mock_alarm
        mock_usb.return_value = True  # simulate power loss during loop

        pyInkPictureFrame()

    mock_usb.assert_called_once()
    mock_battery.assert_called_once()


def test_pyInkPictureFrame_checks_for_update_when_usb_powered():
    """When on USB power, check_and_apply_update is called before the continuous loop."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.publishBatteryLevel"),
        patch("pyinkdisplay.pyInkPictureFrame.checkAndApplyUpdate") as mock_update,
        patch("pyinkdisplay.pyInkPictureFrame.continuousEpdUpdateLoop") as mock_loop,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm_cls.return_value = mock_alarm
        mock_update.return_value = False  # no update, continue to loop
        mock_loop.return_value = False

        pyInkPictureFrame()

    mock_update.assert_called_once()


def test_pyInkPictureFrame_skips_update_when_disabled_in_config():
    """Skips update check when updater.enabled is false in config."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"updater": {"enabled": False}},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.publishBatteryLevel"),
        patch("pyinkdisplay.pyInkPictureFrame.checkAndApplyUpdate") as mock_update,
        patch("pyinkdisplay.pyInkPictureFrame.continuousEpdUpdateLoop") as mock_loop,
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm_cls.return_value = mock_alarm
        mock_loop.return_value = False

        pyInkPictureFrame()

    mock_update.assert_not_called()


def test_pyInkPictureFrame_uses_setup_logging_from_config():
    """pyInkPictureFrame passes the logging config section to setup_logging."""
    logging_cfg = {"backend": "syslog", "level": "DEBUG"}

    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"logging": logging_cfg},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging") as mock_setup_logging,
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_setup_logging.assert_called_once_with(logging_cfg)


def test_pyInkPictureFrame_reverts_when_force_revert_set():
    """When force_revert is true in config, calls apply_update with latest tag and returns."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"updater": {"enabled": True, "force_revert": True}},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch("pyinkdisplay.pyInkPictureFrame.getLatestTag", return_value="v2.0.0"),
        patch("pyinkdisplay.pyInkPictureFrame.applyUpdate") as mock_apply,
        patch("pyinkdisplay.pyInkPictureFrame.restartService") as mock_restart,
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_apply.assert_called_once_with("v2.0.0")
    mock_restart.assert_called_once()


def test_pyInkPictureFrame_notifies_on_image_fetch_failure():
    """Sends an Apprise notification when image fetch returns None, then uses fallback."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={
                "apprise": {"url": "http://apprise.local"},
                "fallback_file": None,
                "image_of_the_day": None,
            },
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch("pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=None),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchFallbackImage",
            return_value=MagicMock(),
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch("pyinkdisplay.pyInkPictureFrame.notifyIfConfigured") as mock_notify,
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()  # must NOT raise SystemExit

    mock_notify.assert_any_call(
        {"url": "http://apprise.local"},
        "pyInkDisplay: Image Fetch Failed",
        "Failed to fetch image from http://example.com",
    )


def test_pyInkPictureFrame_uses_fallback_when_main_fetch_fails():
    """When main fetch returns None, calls fetchFallbackImage with config values."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={
                "fallback_file": "/some/image.png",
                "image_of_the_day": {"provider": "inaturalist"},
            },
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch("pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=None),
        patch("pyinkdisplay.pyInkPictureFrame.fetchFallbackImage") as mock_fallback,
        patch("pyinkdisplay.pyInkPictureFrame.notifyIfConfigured"),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm
        mock_fallback.return_value = MagicMock()

        pyInkPictureFrame()

    mock_fallback.assert_called_once_with(
        fallback_file="/some/image.png",
        iotd_config={"provider": "inaturalist"},
    )


def test_pyInkPictureFrame_publishes_telemetry_after_display():
    """publishHaTelemetry is called with the correct fields after display."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={"mqtt": {"host": "localhost"}},
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaBatteryDiscovery"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaTelemetryDiscovery"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaTelemetry") as mock_telemetry,
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm.getBatteryLevel.return_value = 75
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_telemetry.assert_called_once()
    telemetry_arg = mock_telemetry.call_args[0][1]
    assert "battery_level" in telemetry_arg
    assert "last_update_time" in telemetry_arg
    assert "image_fetch_status" in telemetry_arg
    assert "power_mode" in telemetry_arg
    assert "software_version" in telemetry_arg


def test_pyInkPictureFrame_notifies_when_battery_below_threshold():
    """Sends Apprise notification when battery level is below configured threshold."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={
                "mqtt": {"host": "localhost"},
                "apprise": {
                    "url": "http://apprise.local",
                    "battery_alert_threshold": 20,
                },
            },
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaBatteryDiscovery"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaTelemetryDiscovery"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaTelemetry"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl",
            return_value=MagicMock(),
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch("pyinkdisplay.pyInkPictureFrame.notifyIfConfigured") as mock_notify,
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm.getBatteryLevel.return_value = 15  # below threshold of 20
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_notify.assert_any_call(
        {"url": "http://apprise.local", "battery_alert_threshold": 20},
        "pyInkDisplay: Low Battery",
        "Battery level is 15% (threshold: 20%)",
    )


def test_pyInkPictureFrame_notifies_when_update_applied():
    """Sends Apprise notification when check_and_apply_update returns True."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch(
            "pyinkdisplay.pyInkPictureFrame.loadConfig",
            return_value={
                "apprise": {"url": "http://apprise.local"},
                "updater": {"enabled": True},
            },
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaTelemetry"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaBatteryDiscovery"),
        patch("pyinkdisplay.pyInkPictureFrame.publishHaTelemetryDiscovery"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl",
            return_value=MagicMock(),
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch(
            "pyinkdisplay.pyInkPictureFrame.checkAndApplyUpdate",
            return_value=True,
        ),
        patch("pyinkdisplay.pyInkPictureFrame.notifyIfConfigured") as mock_notify,
    ):

        mock_args.return_value.config = "config.yaml"
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm.getBatteryLevel.return_value = 90
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_notify.assert_any_call(
        {"url": "http://apprise.local"},
        "pyInkDisplay: Update Applied",
        "Updated to latest release. Service is restarting.",
    )


def test_pyInkPictureFrame_shuts_down_during_quiet_hours_on_battery():
    """In battery mode, quiet hours must set alarm AND shut down (not just return)."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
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
        patch("pyinkdisplay.pyInkPictureFrame.getCurrentTag", return_value="v0.3.5"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter"),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.isInQuietHours", return_value=True),
        patch("pyinkdisplay.pyInkPictureFrame.secondsUntilQuietEnd", return_value=3600),
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_alarm.setAlarm.assert_called_once_with(secondsInFuture=3600)
    mock_run.assert_called_once_with(["sudo", "shutdown", "now"], check=True)


def test_pyInkPictureFrame_skips_shutdown_during_quiet_hours_when_noShutdown():
    """noShutdown flag suppresses the shutdown call even in battery + quiet hours."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 120,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.getCurrentTag", return_value="v0.3.5"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter"),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.isInQuietHours", return_value=True),
        patch("pyinkdisplay.pyInkPictureFrame.secondsUntilQuietEnd", return_value=3600),
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
        patch("pyinkdisplay.pyInkPictureFrame.time.sleep") as mock_sleep,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_alarm.setAlarm.assert_called_once_with(secondsInFuture=3600)
    mock_run.assert_not_called()
    mock_sleep.assert_not_called()


def test_pyInkPictureFrame_battery_epd_error_sets_alarm_and_shuts_down():
    """On battery, an EPDNotFoundError must still set the RTC alarm and shut down.

    Without this safety net the Pi would stay powered after an EPD error and
    drain the battery to zero.
    """
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": False,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.getCurrentTag", return_value="v0.3.6"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.PyInkDisplay",
            side_effect=EPDNotFoundError("missing driver"),
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.subprocess.run") as mock_run,
    ):

        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = False  # battery
        mock_alarm_cls.return_value = mock_alarm

        with pytest.raises(SystemExit):
            pyInkPictureFrame()

    mock_alarm.setAlarm.assert_called_once_with(secondsInFuture=20 * 60)
    mock_run.assert_called_once_with(["sudo", "shutdown", "now"], check=True)


def test_continuousEpdUpdateLoop_does_not_call_setAlarm():
    """USB loop must not set RTC alarm — alarm fires mid-sleep and causes Invalid request."""
    display = MagicMock()
    alarm = MagicMock()
    alarm.getBatteryLevel.return_value = 75.0
    # alarmMinutes=0 skips the sleep entirely; isSugarPowered False causes exit after one cycle.
    alarm.isSugarPowered.return_value = False

    with patch("pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl") as mock_fetch:
        mock_fetch.return_value = MagicMock()
        result = continuousEpdUpdateLoop(
            display, alarm, "http://example.com", alarmMinutes=0
        )

    alarm.setAlarm.assert_not_called()
    assert result is True


def test_pyInkPictureFrame_records_boot_attempt_on_startup():
    """recordBootAttempt must run early so the rollback watchdog can detect
    crash-loops on a broken release before we ever touch the display."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.checkAndApplyUpdate", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch(
            "pyinkdisplay.pyInkPictureFrame.continuousEpdUpdateLoop", return_value=False
        ),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt") as mock_record,
    ):
        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        mock_alarm.isSugarPowered.return_value = True
        mock_alarm_cls.return_value = mock_alarm

        pyInkPictureFrame()

    mock_record.assert_called_once()


def test_pyInkPictureFrame_resets_boot_counter_after_successful_battery_display():
    """resetBootCounter runs after a successful displayImage() so the
    current tag is recorded as the rollback target for future failures."""
    with (
        patch("pyinkdisplay.pyInkPictureFrame.parseArguments") as mock_args,
        patch("pyinkdisplay.pyInkPictureFrame.loadConfig", return_value={}),
        patch(
            "pyinkdisplay.pyInkPictureFrame.mergeArgsAndConfig",
            return_value={
                "epd": "waveshare_epd.epd7in3f",
                "url": "http://example.com",
                "alarmMinutes": 20,
                "noShutdown": True,
                "logging": None,
            },
        ),
        patch("pyinkdisplay.pyInkPictureFrame.setupLogging"),
        patch("pyinkdisplay.pyInkPictureFrame.PyInkDisplay") as mock_display_cls,
        patch(
            "pyinkdisplay.pyInkPictureFrame.fetchImageFromUrl", return_value=MagicMock()
        ),
        patch("pyinkdisplay.pyInkPictureFrame.PiSugarAlarm") as mock_alarm_cls,
        patch("pyinkdisplay.pyInkPictureFrame.runBatteryMode"),
        patch("pyinkdisplay.pyInkPictureFrame.recordBootAttempt", return_value=False),
        patch("pyinkdisplay.pyInkPictureFrame.resetBootCounter") as mock_reset,
    ):
        mock_args.return_value.config = None
        mock_alarm = MagicMock()
        # Battery mode triggers the single-shot display path.
        mock_alarm.isSugarPowered.return_value = False
        mock_alarm_cls.return_value = mock_alarm
        mock_display = MagicMock()
        mock_display_cls.return_value = mock_display

        pyInkPictureFrame()

    mock_display.displayImage.assert_called_once()
    mock_reset.assert_called_once()


@pytest.mark.parametrize(
    "shutDown",
    [
        lambda alarm: runBatteryMode(alarm, 20, None, False),
        lambda alarm: _emergencyBatteryShutdown(alarm, 20),
    ],
)
def test_logs_are_flushed_before_shutdown(shutDown):
    calls = []
    with (
        patch(
            "pyinkdisplay.pyInkPictureFrame.flushLogs",
            side_effect=lambda: calls.append("flush"),
        ),
        patch(
            "pyinkdisplay.pyInkPictureFrame.subprocess.run",
            side_effect=lambda *a, **k: calls.append("shutdown"),
        ),
    ):
        shutDown(MagicMock())

    assert calls == ["flush", "shutdown"]
