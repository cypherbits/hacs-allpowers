<p align="center">
  <img src="custom_components/allpowers_ble/brand/icon.png" width="128" height="128" alt="Allpowers BLE icon">
</p>

# Allpowers BLE

Home Assistant custom integration for Allpowers portable power stations and
solar generators over Bluetooth LE.

This is a maintained fork of
[jinglemansweep/hacs-allpowers](https://github.com/jinglemansweep/hacs-allpowers).
The upstream repository is archived; this fork keeps the same protocol and
entities and focuses on BLE reliability, clean unloads and compatibility with
current Home Assistant releases.

## Features

- Battery charge, remaining time and input/output power sensors.
- AC, DC and light switches.
- Automatic Bluetooth discovery and manual device selection.
- Passive runtime scanning with bounded reconnects and a cooldown after the
  retry window is exhausted.
- Local brand icon for Home Assistant and HACS/Marketplace.

## Entities

| Entity | Type | Description |
| --- | --- | --- |
| Remaining Charge | Sensor | Battery percentage |
| Remaining Time | Sensor | Estimated remaining runtime in minutes |
| Battery Watts Import | Sensor | Input power in watts |
| Battery Watts Export | Sensor | Output power in watts |
| AC | Switch | AC outlet |
| DC | Switch | DC output |
| Light | Switch | Built-in light |

## Requirements

- Home Assistant **2026.11** or newer. The integration is tested against
  2026.11.
- A Bluetooth adapter or an ESPHome Bluetooth proxy that supports active
  connections.
- The device must advertise as `AP S...` or `Allpowers...` and be in range.

## Installation

### HACS

1. Open **HACS → Integrations**.
2. Open the three-dot menu and choose **Custom repositories**.
3. Add `https://github.com/cypherbits/hacs-allpowers` with category
   **Integration**.
4. Search for **Allpowers BLE** and install it.
5. Restart Home Assistant.
6. Go to **Settings → Devices & services → Add integration** and select
   **Allpowers BLE Battery**.

### Manual

Copy `custom_components/allpowers_ble` into your Home Assistant
`config/custom_components/` directory, restart Home Assistant and add the
integration. See [INSTALL.md](INSTALL.md) for the release ZIP instructions.

## Configuration

The integration discovers supported devices automatically. If the device does
not appear, add the integration manually and pick it from the list. A short
active scan is requested while the list is built so devices whose name is only
present in the scan response can be found.

Only one config entry is allowed per Bluetooth address.

## Troubleshooting

- **The device is not discovered.** Check that it is powered on, in range and
  advertising. Try the manual setup flow. Bluetooth proxies must be able to
  establish an active connection, not only listen passively.
- **Entities are unavailable.** Sensors become unavailable when the device
  disconnects. Switches stay available so a command can trigger a reconnect;
  they report an assumed state until the device sends an update.
- **Reconnects stop after a while.** This is intentional. After the bounded
  retry window the integration waits for a fresh advertisement and a cooldown
  before trying again, instead of retrying forever in the background.
- **Enable debug logs.**

  ```yaml
  logger:
    logs:
      custom_components.allpowers_ble: debug
  ```

- **Other BLE integrations.** Passive scanning is used at runtime to avoid
  competing with BLE consumers such as Bermuda or BLE Monitor. Only the config
  flow requests a short active scan.

## Notes

- Local brand images are supported by Home Assistant 2026.3 and newer. The
  Home Assistant integration page shows the local icon; older HACS dashboards
  may still show a placeholder until they use the Marketplace brand endpoint.
- This project is not affiliated with Allpowers.

## Changelog

See the [releases](https://github.com/cypherbits/hacs-allpowers/releases) page.

## Credits

Based on the original work by
[jinglemansweep](https://github.com/jinglemansweep/hacs-allpowers).

## License

Apache License 2.0. See [LICENSE](LICENSE).
