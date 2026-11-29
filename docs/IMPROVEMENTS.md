# pyInkDisplay — Improvement Plan

Derived from adversarial code review (May 2026). Issues are grouped by phase. Phase 1 addresses
device-bricking risks; later phases address reliability and code quality.

## Recommended AI Model per Phase

| Phase | Model | Rationale |
|-------|-------|-----------|
| 1 — Battery Safety | **Opus** | Hardware-critical, silent failure modes |
| 2 — Reliability (most) | **Sonnet** | Well-defined, moderate complexity |
| 2.2 — Auto-update rollback | **Opus** | Novel logic, no existing pattern in codebase |
| 3 — Code Quality | **Haiku** | Mechanical changes, test suite backstops |

Phase 1 warrants Opus because a wrong fix leaves the device silently broken in a way that's hard
to detect until the battery dies. Phase 3 is mechanical enough that Haiku is fast and sufficient —
the test suite catches mistakes immediately.

---

## Phase 1 — Battery Safety (Critical)

Four independent failure modes all have the same outcome: the Pi stays powered on with no wake
alarm set. The battery drains to zero and the device may not boot again without external charging.

---

### 1.1 Remove indefinite network wait from `setAlarm`

**File:** `pySugarAlarm.py:362-370`

**Problem:** `setAlarm` loops forever pinging the internet before calling `rtc_alarm_set`. If the
device wakes in a location with no Wi-Fi (outage, moved, ISP down), the loop never exits. The Pi
burns battery doing HTTP probes and never issues the shutdown.

`rtc_alarm_set` is a local socket call to `pisugar-server` — it requires no network. NTP sync is
the OS's responsibility.

**Fix:** Delete the `while not self._isOnline(...)` loop and any associated sleep. Call
`rtc_alarm_set` directly. If the OS clock is unreliable, address that in issue 2.1 (RTC sanity
check) — not here.

**Done when:** `setAlarm` contains no network check. Alarm-set proceeds unconditionally.

---

### 1.2 Guarantee battery shutdown on all exception paths

**File:** `pyInkPictureFrame.py:530-541`

**Problem:** The outer `except Exception` calls `sys.exit(1)`. On battery this leaves the Pi
running indefinitely. Same for the `EPDNotFoundError` branch at line 530.

**Fix:** Add a helper:

```python
def _emergencyBatteryShutdown(alarmManager, alarmMinutes):
    """Last-resort: set alarm and shut down before exiting on error."""
    try:
        alarmManager.setAlarm(secondsInFuture=alarmMinutes * 60)
    except Exception as e:
        logging.error("Emergency alarm-set failed: %s", e)
    try:
        subprocess.run(["sudo", "shutdown", "now"], check=True)
    except Exception as e:
        logging.error("Emergency shutdown failed: %s", e)
```

Call it from both exception handlers when `powerMode == "battery"`.

**Done when:** Any unhandled exception on battery attempts alarm-set + shutdown before exiting.

---

### 1.3 Handle `setAlarm` failure in battery quiet-hours path

**File:** `pyInkPictureFrame.py:467`

**Problem:** `alarmManager.setAlarm(secondsInFuture=sleep_seconds)` in the battery quiet-hours
branch can raise. The exception propagates to the outer handler and exits without shutdown (same
outcome as 1.2).

**Fix:** Wrap in try/except. On failure, fall back to `alarmMinutes`-based alarm so the device
wakes at the normal interval rather than never. Then shut down regardless.

```python
try:
    alarmManager.setAlarm(secondsInFuture=sleep_seconds)
except Exception as e:
    logging.error("Quiet-hours alarm failed, falling back to normal interval: %s", e)
    alarmManager.setAlarm(secondsInFuture=merged["alarmMinutes"] * 60)
if not merged.get("noShutdown"):
    subprocess.run(["sudo", "shutdown", "now"], check=True)
```

**Done when:** A `setAlarm` failure in quiet-hours path does not prevent shutdown.

---

### 1.4 Fix `noShutdown` config value being silently ignored

**File:** `pyInkPictureFrame.py:172-173`

**Problem:** `argparse` with `action="store_true"` produces `False` (not `None`) when the flag is
absent. The guard `argVal is not None` is always `True`, so `noShutdown: true` in `config.yaml`
is silently ignored unless the CLI flag is also passed.

**Fix (option A — minimal change):**
```python
merged["noShutdown"] = argVal or bool(configVal)
```

**Fix (option B — explicit):**
```python
argParser.add_argument("--noShutdown", action="store_true", default=None)
# then original guard works correctly
```

Either fix must be accompanied by a test: set `noShutdown: true` in config, omit `--noShutdown`
from CLI, verify shutdown is suppressed.

**Done when:** `noShutdown: true` in config alone suppresses shutdown without requiring the CLI flag.

---

## Phase 2 — Reliability

---

### 2.1 RTC sanity check on first boot

**File:** `pySugarAlarm.py:402-433`

**Problem:** On first boot before NTP sync, `datetime.now()` may return epoch or last-shutdown
time. `_syncRtc` writes this to the PiSugar RTC, then `setAlarm` computes an alarm relative to
the corrupted clock. The alarm fires in the past or far future — the device never auto-wakes.

**Fix:** Before writing Pi time → RTC, check:
```python
if datetime.now().year < 2024:
    logging.warning("System clock looks wrong (year < 2024). Skipping RTC sync.")
    return  # use existing RTC time as authoritative
```

**Done when:** A Pi with a fresh/corrupt system clock still sets a valid future alarm.

---

### 2.2 Auto-update robustness

**File:** `pyUpdater.py`

Three independent sub-issues:

**a) `getLatestTag` uses stale local tags if `git fetch` fails**

`git tag --sort=-v:refname` reads local refs only. If the last `git fetch --tags` silently failed,
we compare against old tags and either never update or re-apply the same tag in a loop.

Fix: in `getLatestTag`, run `git fetch --tags` first; if it fails, log a warning and return `None`
(skip the update cycle rather than acting on stale data).

**b) Pip deps not reinstalled after update**

After `git checkout <tag>`, a new release that adds a dependency will fail at import time on the
next boot. `systemctl Restart=on-failure` hammers the SD card in a tight loop.

Fix: after `applyUpdate`, run `pip install -e .` (or the equivalent for the production install
path) as a subprocess. Check for install errors before issuing `restartService`.

**c) No rollback on a broken release**

A broken new tag causes a perpetual restart loop with no auto-recovery. Manual SSH required.

Fix: write a `~/.pyinkdisplay_last_good_tag` file after every successful display update. On
startup, if the current tag differs from `last_good_tag` and the service has restarted more than
3 times in the last 10 minutes (check via `systemctl is-failed` or a boot-count file), revert
to `last_good_tag` and restart.

**Done when:** A broken update tag is automatically detected and reverted without manual intervention.

---

### 2.3 Fix MQTT connection leak

**File:** `pyMqttDiscovery.py:136-155`, `pyInkPictureFrame.py:200-217`

**Problem:** If `client.publish` raises after a successful `client.connect`, the connection is
never closed and `loop_start`'s background thread keeps running. On USB mode this accumulates
leaked file descriptors and threads across hundreds of iterations.

**Fix:** Wrap each paho client lifecycle in try/finally:
```python
client.connect(...)
try:
    client.publish(...)
finally:
    try:
        client.disconnect()
    except Exception:
        pass
```

**Done when:** MQTT connections are always closed, even on publish failure.

---

### 2.4 Migrate paho-mqtt to v2 callback API

**File:** `pyMqttDiscovery.py`, `pyInkPictureFrame.py`

**Problem:** `mqtt.Client(protocol=mqtt.MQTTv5)` is deprecated in paho-mqtt ≥ 2.0. A
`DeprecationWarning` is emitted every loop iteration on USB mode.

**Fix (option A):** Update constructor:
```python
mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    protocol=mqtt.MQTTv5,
)
```

**Fix (option B):** Pin `paho-mqtt<2` in `pyproject.toml` until ready to migrate.

---

### 2.5 Fix Python 3.8 annotation incompatibility

**File:** `pyMqttDiscovery.py:72`

**Problem:** `_TELEMETRY_SENSORS: list[dict[str, object]] = [...]` uses PEP 585 generics
(`list[...]`, `dict[...]`) which fail at runtime on Python 3.8 with `TypeError: 'type' object is
not subscriptable`. `pyproject.toml` declares `requires-python = ">=3.8"`.

**Fix (option A):** Change to `from typing import List, Dict` and use `List[Dict[str, object]]`.

**Fix (option B):** Bump `requires-python = ">=3.9"` in `pyproject.toml` (simpler, and the Pi
Zero 2W ships with Bookworm which is 3.11).

---

### 2.6 `displayImage` should not swallow resize errors

**File:** `pyInkDisplay.py:106-113`

**Problem:** Resize failures are caught, logged, and the function returns silently. The caller
cannot distinguish "displayed successfully" from "did nothing". On battery this means we set the
alarm and shut down with an unchanged or blank frame.

**Fix:** Remove the `try/except` from the resize call. Let the exception propagate — the caller's
existing error handling will log and decide what to do.

**Done when:** A resize failure surfaces to the caller as an exception.

---

## Phase 3 — Code Quality

---

### 3.1 Remove dead power check after sleep loop

**File:** `pyInkPictureFrame.py:339-348`

The inner sleep loop already returns `True` on power disconnect. The `isSugarPowered()` check
immediately after the loop is unreachable in the power-loss case and redundant in the normal case.
Remove it along with its log block. Also remove the unreachable `return False` at the bottom of
`continuousEpdUpdateLoop`.

---

### 3.2 Move display creation after update check

**File:** `pyInkPictureFrame.py:409`

`PyInkDisplay(epd_type=...)` is called before `checkAndApplyUpdate`. If an update is applied and
the function returns early, GPIO was claimed and the panel was woken for no reason. Move
`displayManager = PyInkDisplay(...)` to after the update check block.

---

### 3.3 Pin `omni_epd` and `waveshare-epd` dependencies

**File:** `pyproject.toml`

Both packages are installed from git HEAD. An upstream breaking change propagates silently on the
next deploy or update. Pin to a specific commit SHA or release tag and update intentionally.

---

### 3.4 Namespace MQTT `unique_id` values

**File:** `pyMqttDiscovery.py`

Hardcoded `unique_id` values (e.g. `"pyinkdisplay_image_fetch_status"`) mean two frames running
on the same HA instance collide into one entity.

Fix: prefix with hostname or a config-supplied `device_id`:
```python
device_id = mqtt_config.get("device_id", socket.gethostname())
unique_id = f"pyinkdisplay_{device_id}_image_fetch_status"
```

---

## Out of Scope

The following were raised in the review but are not planned:

| Issue | Reason not planned |
|-------|--------------------|
| SIGTERM on battery should complete alarm-set | Low probability; `systemctl stop` rarely issued on the Pi |
| iNaturalist URL format fragility | API has been stable; low priority |
| `_createDefaultImage` returns 1-bit image | omni_epd converts; no observed rendering issue |
| `revert.sh` destroys direct edits to `config.yaml` | Add a warning comment to the script |
| HA heartbeat MQTT with TTL | Nice to have; no current HA automation depends on liveness |
