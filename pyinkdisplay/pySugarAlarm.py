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

"""

import logging
import select
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import pytz  # type: ignore[import-untyped]
import requests  # type: ignore[import-untyped]

logger = logging.getLogger(__name__)

# systemd-timesyncd touches this once it has stepped the clock from a real
# time source. Present means synced; absent means we have to ask timedatectl.
_TIMESYNC_MARKER = Path("/run/systemd/timesync/synchronized")


def _isSystemClockSynced() -> bool:
    """Return True only when the OS reports the system clock as NTP-synchronised.

    At boot the clock holds whatever fake-hwclock restored, which can be days
    stale while still looking like a plausible date. "Unknown" is treated as
    "not synced" on purpose: skipping a sync only leaves the RTC on its own
    time, while writing a stale one corrupts the wake alarm.
    """
    if _TIMESYNC_MARKER.exists():
        return True
    try:
        result = subprocess.run(
            ["timedatectl", "show", "--property=NTPSynchronized", "--value"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except Exception as e:
        logger.warning("Could not determine system clock sync state: %s", e)
        return False
    return result.stdout.strip() == "yes"


def waitForClockSync(timeout: float = 60.0, poll: float = 2.0) -> bool:
    """Block until the system clock is NTP-synchronised, or until timeout.

    A freshly booted Pi has no battery-backed clock of its own: fake-hwclock
    restores the time of the previous shutdown, so the clock reads a few seconds
    after it last ran and only steps to the real time once NTP answers. Any
    decision made from datetime.now() before then (quiet hours, the wake alarm)
    is made from the wrong time.

    Returns True if the clock is synchronised, False if the timeout expired.
    """
    deadline = time.monotonic() + timeout
    while True:
        if _isSystemClockSynced():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll)


# Import the PiSugar module
try:
    from pisugar import PiSugarServer, connect_tcp
except ImportError:
    logger.error("PiSugar module not found. Please ensure 'pisugar' is installed.")

    # Define dummy classes if PiSugar is not available, to allow the code structure to be seen
    # In a real scenario, you'd want to handle this more robustly, perhaps by exiting.
    class PiSugarServer:  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            logger.warning("Dummy PiSugarServer initialized. PiSugar module not found.")

        def getRtcTime(self):
            raise PiSugarConnectionError("PiSugar module not available.")

        def getBatteryPowerPlugged(self):
            raise PiSugarConnectionError("PiSugar module not available.")

        def rtc_pi2rtc(self):
            raise PiSugarConnectionError("PiSugar module not available.")

        def rtcAlarmSet(self, *args, **kwargs):
            raise PiSugarConnectionError("PiSugar module not available.")

    def connect_tcp(*args, **kwargs):  # type: ignore[no-redef]
        logger.warning("Dummy connect_tcp initialized. PiSugar module not found.")
        return None, None


# Custom exceptions for PiSugar operations
class PiSugarConnectionError(Exception):
    """Raised when there's a problem connecting to or communicating with PiSugar."""

    pass


class PiSugarError(Exception):
    """Raised for general errors from the PiSugar module."""

    pass


class PiSugarAlarm:
    """
    A class to manage PiSugar3 alarm programming, including network connectivity
    checks, RTC synchronization, and alarm setting.
    """

    def getBatteryLevel(self, retries=3, delay=2) -> int:
        """
        Gets the current battery level (percentage) from the PiSugar board.
        Returns:
            int: Battery level percentage (0-100)
        Raises:
            PiSugarConnectionError: If connection to PiSugar cannot be established.
            PiSugarError: If there's an error retrieving battery level from PiSugar.
        """
        lastException: Optional[Exception] = None
        for attempt in range(1, retries + 1):
            try:
                self._ensurePiSugarConnection()
                assert self.pisugar is not None
                level = self.pisugar.get_battery_level()
                logger.info("PiSugar battery level: %s%%", level)
                return level
            except PiSugarConnectionError:
                logger.error(
                    (
                        "Cannot check battery level: Not connected to PiSugar. "
                        "Please ensure pisugar-server is running."
                    )
                )
                lastException = PiSugarConnectionError("Not connected to PiSugar.")
            except Exception as e:
                logger.warning(
                    "Attempt %s failed to get battery level from PiSugar: %s",
                    attempt,
                    e,
                )
                lastException = PiSugarError(
                    f"Error getting battery level from PiSugar: {e}"
                )
            if attempt < retries:
                logger.info(
                    "Retrying getBatteryLevel in %s seconds (attempt %s/%s)...",
                    delay,
                    attempt + 1,
                    retries,
                )
                time.sleep(delay)
        logger.error("getBatteryLevel failed after %s attempts.", retries)
        assert lastException is not None
        raise lastException

    # Class-level constants for network check
    _defaultPingUrl = "http://clients3.google.com/generate_204"

    def __init__(self, pingUrl: Optional[str] = None):
        """
        Initializes the PiSugarAlarm instance.

        Args:
            pingUrl (str, optional): URL to ping for network connectivity.
                                     Defaults to _defaultPingUrl if None.
        """
        self.pingUrl: str = pingUrl if pingUrl else self._defaultPingUrl
        self.pisugar: Optional[Any] = None
        self.connection: Optional[Any] = None
        self.eventConnection: Optional[Any] = None

        logger.info("Initializing PiSugarAlarm.")

    @staticmethod
    def _isOnline(url: str) -> bool:
        """
        Internal static method to test network connectivity.
        Args:
            url (str): The URL to ping.
        Returns:
            bool: True if online, False otherwise.
        """
        try:
            response = requests.get(url, timeout=5)
            return response.status_code == 204
        except requests.exceptions.RequestException as e:
            logger.error("Network check failed for %s: %s", url, e)
            return False

    @staticmethod
    def _calculateFutureAlarmDatetime(
        baseDatetime: datetime, secondsInFuture: int
    ) -> datetime:
        """
        Internal static method to calculate a future datetime by adding a specified
        number of seconds to a given base datetime.

        Args:
            baseDatetime (datetime): The starting datetime (e.g., current RTC time),
                                     preferably timezone-aware.
        Returns:
            datetime: The calculated future datetime object, retaining timezone information.
        Raises:
            ValueError: If secondsInFuture is not a non-negative integer.
        """
        if not isinstance(secondsInFuture, int) or secondsInFuture < 0:
            raise ValueError("secondsInFuture must be a non-negative integer.")
        return baseDatetime + timedelta(seconds=secondsInFuture)

    def _connectToPiSugar(self):
        """
        Establishes connection to the PiSugar server.
        Raises:
            PiSugarConnectionError: If connection fails.
        """
        logger.debug("Attempting to connect to PiSugar server...")
        try:
            self.connection, event_sock = connect_tcp()
            # Close the event socket immediately — we never register tap handlers,
            # so the PiSugarServer event thread is unnecessary. Passing None skips
            # thread creation, preventing a thread leak on repeated reconnects
            # (Pi Zero hits the thread limit after ~100 calls and raises
            # "can't start new thread").
            event_sock.close()
            self.eventConnection = None
            # pisugar-server sends b'long\n' to every new connection as a
            # greeting. The library strips 'long' but leaves b'\n', which is
            # truthy and so isn't retried — it causes 'Expected rtc_time but
            # got \n'. Drain the command socket before PiSugarServer uses it.
            # connect_tcp() returns raw socket.socket objects so select is safe.
            time.sleep(0.1)
            try:
                while select.select([self.connection], [], [], 0.0)[0]:
                    data = self.connection.recv(4096)
                    if not data:
                        break
                    logger.debug("Drained PiSugar command socket greeting: %r", data)
            except Exception:
                pass
            self.pisugar = PiSugarServer(self.connection, None)
            logger.debug("Successfully connected to PiSugar server.")
        except Exception as e:
            raise PiSugarConnectionError(
                (
                    f"Failed to connect to PiSugar: {e}. "
                    "Please ensure pisugar-server is running and you have "
                    "permissions (try with 'sudo')."
                )
            )

    def _syncRtc(self, initialRtcTime: datetime):
        """
        Synchronizes the RTC clock to the Raspberry Pi's system time.
        Args:
            initialRtcTime (datetime): The RTC time before synchronization.
        """
        logger.info("Syncing RTC clock to Pi...")
        if datetime.now().year < 2024:
            logger.warning(
                "System clock looks wrong (year < 2024). "
                "Skipping RTC sync — using existing RTC time."
            )
            return initialRtcTime
        if not _isSystemClockSynced():
            logger.warning(
                "System clock is not NTP-synchronised yet (currently %s). "
                "Skipping RTC sync, using existing RTC time so the wake alarm "
                "is not computed from a stale clock.",
                datetime.now().isoformat(),
            )
            return initialRtcTime
        try:
            assert self.pisugar is not None
            self.pisugar.rtc_pi2rtc()
            logger.info("RTC clock sync initiated.")
        except Exception as e:
            logger.warning(
                (
                    "Warning: RTC clock sync might have failed: %s. "
                    "Please ensure pisugar-server is running and you have "
                    "permissions (try with 'sudo')."
                ),
                e,
            )
        # Do not exit here, attempt to proceed with potentially unsynced RTC time

        try:
            assert self.pisugar is not None
            rtcDatetimeAfterSync = self.pisugar.get_rtc_time()
            logger.info(
                "%s - RTC clock synced to Pi, previous time was %s",
                rtcDatetimeAfterSync,
                initialRtcTime,
            )
        except Exception as e:
            raise PiSugarError(
                (
                    f"Error getting RTC time after sync from PiSugar: {e}. "
                    "Please ensure pisugar-server is running and you have permissions "
                    "(try with 'sudo')."
                )
            )
        return rtcDatetimeAfterSync

    def close(self):
        """Close PiSugar TCP connections, stopping the library's event thread."""
        self._resetConnection()

    def _resetConnection(self):
        """
        Closes and discards the current PiSugar TCP connection.
        Needed before RTC operations to discard any async event notifications
        (e.g. battery_power_plugged) that the server queued since the last call.
        """
        for attr in ("connection", "eventConnection"):
            sock = getattr(self, attr, None)
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass
        self.connection = None
        self.eventConnection = None
        self.pisugar = None

    def _ensurePiSugarConnection(self):
        """
        Ensures that a connection to the PiSugar server is established.
        If already connected (self.pisugar is not None), does nothing.
        If not, it attempts to establish the connection.
        Raises PiSugarConnectionError if connection fails.
        """
        if self.pisugar is None:
            logger.debug(
                "PiSugar connection not established. Attempting to connect now."
            )
            try:
                self._connectToPiSugar()
            except PiSugarConnectionError as e:
                logger.error("Failed to establish PiSugar connection: %s", e)
                raise

    def isSugarPowered(self, retries=3, delay=2) -> bool:
        """
        Checks if the PiSugar is currently plugged into power, with retry logic.
        This method ensures connection to PiSugar before attempting to get status.
        Args:
            retries (int): Number of times to retry on failure.
            delay (int or float): Delay in seconds between retries.
        Returns:
            bool: True if powered (plugged in), False otherwise.
        Raises:
            PiSugarConnectionError: If connection to PiSugar cannot be established.
            PiSugarError: If there's an error retrieving power status from PiSugar.
        """
        # Discard any async event notifications (e.g. battery_power_plugged status
        # pushes) that pisugar-server buffered since the last call. Without this reset
        # the first read returns stale data, attempt 1 always fails, and the retry
        # warning fires on every cycle — the same pattern as setAlarm().
        self._resetConnection()
        lastException: Optional[Exception] = None
        for attempt in range(1, retries + 1):
            try:
                self._ensurePiSugarConnection()
                assert self.pisugar is not None
                isPlugged = self.pisugar.get_battery_power_plugged()
                logger.debug("PiSugar power plugged status: %s", isPlugged)
                return isPlugged
            except PiSugarConnectionError:
                logger.error(
                    "Cannot check power status: Not connected to PiSugar. "
                    "Please ensure pisugar-server is running."
                )
                lastException = PiSugarConnectionError("Not connected to PiSugar.")
            except Exception as e:
                logger.warning(
                    "Attempt %s failed to get power status from PiSugar: %s",
                    attempt,
                    e,
                )
                lastException = PiSugarError(
                    f"Error getting battery power plugged status from PiSugar: {e}"
                )
            if attempt < retries:
                logger.info(
                    "Retrying isSugarPowered in %s seconds (attempt %s/%s)...",
                    delay,
                    attempt + 1,
                    retries,
                )
                time.sleep(delay)
        # If we reach here, all attempts failed
        logger.error("isSugarPowered failed after %s attempts.", retries)
        assert lastException is not None
        raise lastException

    def getRtcNow(self) -> datetime:
        """Return the PiSugar RTC time as a naive local datetime.

        The RTC keeps real time while the Pi is off, so it is the trustworthy
        clock at boot before NTP has stepped the system clock.
        """
        self._resetConnection()
        self._ensurePiSugarConnection()
        assert self.pisugar is not None
        rtcTime = self.pisugar.get_rtc_time()
        if rtcTime.tzinfo is not None:
            rtcTime = rtcTime.astimezone().replace(tzinfo=None)
        return rtcTime

    def setAlarm(self, secondsInFuture: int):
        """
        Main method to set the PiSugar alarm.

        Args:
            secondsInFuture (int): The number of seconds from the current RTC time
                                   to set the alarm.
        """
        logger.info("Starting alarm setup.")

        # Reset connection to discard any async event notifications buffered since the
        # last pisugar call (e.g. battery_power_plugged events that would desync RTC reads).
        self._resetConnection()

        # NOTE: rtc_alarm_set is a local socket call to pisugar-server — no
        # network is required. A previous version waited for internet here,
        # which could trap the device awake on battery if Wi-Fi was down.

        # Connect and read initial RTC time, retrying if the connection handshake
        # produces noise (pisugar-server emits initial status lines on connect that
        # can land in the command socket buffer ahead of the real response).
        _MAX_RTC_ATTEMPTS = 3
        initialRtcTime = None
        for attempt in range(1, _MAX_RTC_ATTEMPTS + 1):
            try:
                self._ensurePiSugarConnection()
                assert self.pisugar is not None
                initialRtcTime = self.pisugar.get_rtc_time()
                logger.info("Initial RTC time from PiSugar: %s", initialRtcTime)
                break
            except PiSugarConnectionError as e:
                logger.error("Connection error during alarm setup: %s", e)
                raise PiSugarError(f"Failed to connect to PiSugar: {e}")
            except Exception as e:
                logger.warning(
                    "Attempt %d/%d: failed to get RTC time: %s",
                    attempt,
                    _MAX_RTC_ATTEMPTS,
                    e,
                )
                if attempt < _MAX_RTC_ATTEMPTS:
                    time.sleep(0.5)
                    self._resetConnection()
                else:
                    raise PiSugarError(f"Failed to set RTC time: {e}")

        # Sync RTC and get updated time
        assert initialRtcTime is not None
        try:
            rtcDatetime = self._syncRtc(initialRtcTime)
        except PiSugarError as e:
            logger.error("RTC sync error: %s", e)
            raise PiSugarError(f"Failed to sync RTC time: {e}")

        # Determine timezone offset for logging
        try:
            localTz = datetime.now(pytz.utc).astimezone().tzinfo
            assert localTz is not None
            offset = localTz.utcoffset(datetime.now())
            if offset is None:
                offset = timedelta(0)
            timezoneOffsetSeconds = offset.total_seconds()
            hours = int(timezoneOffsetSeconds // 3600)
            minutes = int((timezoneOffsetSeconds % 3600) // 60)
            timezoneOffset = (
                f"{'+' if hours >= 0 else '-'}{abs(hours):02d}:{abs(minutes):02d}"
            )
        except Exception as e:
            logger.error(
                "Could not determine timezone offset: %s. Defaulting to +00:00.",
                e,
            )
            timezoneOffset = "+00:00"

        # Calculate future alarm datetime
        nextAlarmDatetime = None
        try:
            nextAlarmDatetime = self._calculateFutureAlarmDatetime(
                rtcDatetime, secondsInFuture
            )
            logger.info(
                "Calculated next alarm (in %s seconds): %s",
                secondsInFuture,
                nextAlarmDatetime.isoformat(),
            )
        except ValueError as e:
            logger.error(f"Error calculating future alarm time: {e}. Exiting.")
            raise PiSugarError(f"Failed to set future calculate alarm time: {e}")

        # Set the alarm using PiSugar
        if nextAlarmDatetime:
            nextAlarmFormatted = (
                nextAlarmDatetime.strftime("%Y-%m-%dT%H:%M:%S") + timezoneOffset
            )

            try:
                # 127 means repeat every day
                assert self.pisugar is not None
                self.pisugar.rtc_alarm_set(nextAlarmDatetime, 127)
                nowStr = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                logger.info("%s - Alarm set for [%s]", nowStr, nextAlarmFormatted)
            except Exception as e:  # Catching a general exception for alarm setting
                nowStr = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                logger.error(
                    "%s - Error while setting alarm using PiSugar module: %s",
                    nowStr,
                    e,
                )
                logger.error(
                    "Please ensure pisugar-server is running and you have permissions."
                )
                logger.error("Try running with 'sudo'.")
                raise PiSugarError(f"Failed to set next alarm: {e}")
        else:
            logger.error("Error: Could not determine next alarm time. Exiting.")
            raise PiSugarError(
                "Failed to set next alarm time: Could not determine next alarm datetime."
            )
