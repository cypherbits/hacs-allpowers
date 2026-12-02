# Allpowers BLE (fork) — manual installation

This is the maintained fork of
[jinglemansweep/hacs-allpowers](https://github.com/jinglemansweep/hacs-allpowers).
The upstream repository is archived. Same protocol and entities; the changes
below are about BLE behaviour, stability and Home Assistant compatibility.

## Changes in 0.1.2

- **Bounded reconnect recovery.** After the retry window is exhausted, the
  integration waits for a fresh advertisement and a 5-minute cooldown before
  starting a new cycle. Frequent advertisements can no longer restart an
  unbounded reconnect loop.
- **Clean setup failures.** `async_setup_entry` now turns connection timeouts
  and other retryable BLE errors into `ConfigEntryNotReady`, so Home Assistant
  retries instead of marking the entry as failed.
- **Reliable commands.** AC, DC and light commands now use the connection lock,
  reconnect when needed and roll back the reported state if the write fails.
- **No leaked connections in the config flow.** A client is always disconnected
  after the connection test, including when notification setup fails.
- **Sensor restore fixed.** Restored sensor values are used instead of being
  overridden by the device property.
- **Availability.** Sensors become unavailable while disconnected; switches
  stay available and report an assumed state so a command can trigger a
  reconnect.
- **Cleaner lifecycle.** Dead command/disconnect code, the forced WARN log
  level and the duplicate characteristic exception were removed.
- **HACS/Marketplace metadata.** `issue_tracker`, local brand icon, correct
  `codeowners` and documentation links, sorted manifest keys and validation
  workflows.

## Changes in 0.1.1

- **Reconnect after the bounded window.** Advertisements restart the reconnect
  cycle when the device is back in range, so a device that was out of range for
  longer than the 10-attempt window recovers without reloading.
- **Clean unload.** `stop()` cancels and awaits the reconnect task, preventing a
  stale task from reconnecting after the config entry has been unloaded.
- **No final backoff.** The last failed attempt no longer sleeps before the
  "giving up" warning.
- **Active scan in the config flow.** A short active scan is requested while
  listing devices so scan-response-only names can be discovered; normal
  operation still uses passive scanning.
- **Correct switch state.** Switches use `_attr_is_on`, the dead
  `_last_run_success` checks are gone, and `assumed_state` reflects the
  connection state.
- **Connection-aware writes.** Sensors and switches write state when the
  connection state changes, even if the value is unchanged.

## Changes in 0.1.0

- **Bounded reconnection.** `DEFAULT_ATTEMPTS = sys.maxsize` is gone. Reconnects
  are limited to 10 attempts with exponential backoff and only one reconnect
  task can run per device at a time.
- **`_expected_disconnect` reset** after a successful connection. Previously it
  stayed `True` forever after the first explicit disconnect.
- **Removed the unbounded `self._buf` accumulator** in the notification handler
  (`bytes += bytearray` copied the whole buffer on every notification and the
  data was never read).
- **Passive scanning.** The integration only consumes GATT notifications; it
  never reads scan responses, so `BluetoothScanningMode.ACTIVE` was pure adapter
  contention with other BLE consumers (BLE Monitor, Bermuda, Bluetooth proxies).
- **No warning per advertisement.** `_async_update_ble` logs at debug level.
- **Fewer state writes.** Sensors and switches only write state when the value
  actually changes; notifications arrive about once per second per battery.
- **`turn_on` fix.** The switch no longer reports `is_on = False` after turning
  on.

## Install manually

1. Download `allpowers_ble-0.1.2.zip` from the release page.
2. Unzip it into `/config/` so you end up with
   `/config/custom_components/allpowers_ble/`.
3. Restart Home Assistant, or reload the integration from
   *Settings → Devices & Services → Allpowers BLE Battery → ⋮ → Reload*.

Keep a copy of the previous `custom_components/allpowers_ble` directory before
replacing it; rolling back is just restoring that directory and reloading.

## Install with HACS

This repository also works as a custom HACS repository
(`custom_components/allpowers_ble` layout + `hacs.json`). Add
`https://github.com/cypherbits/hacs-allpowers` as an **Integration** custom
repository, install it and restart Home Assistant.
