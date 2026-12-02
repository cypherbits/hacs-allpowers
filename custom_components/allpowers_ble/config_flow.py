from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS as BLEAK_EXCEPTIONS
from bluetooth_data_tools import human_readable_name
from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.data_entry_flow import FlowResult

from .allpowers import AllpowersBLE
from .const import DOMAIN, LOCAL_NAMES

_LOGGER = logging.getLogger(__name__)


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for Allpowers BLE"""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """Handle the bluetooth discovery step."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {
            "name": human_readable_name(
                None, discovery_info.name, discovery_info.address
            )
        }
        return await self.async_step_user()

    async def _async_request_active_scan(self) -> None:
        """Request a short active scan to expose scan-response-only names."""
        request_active_scan = getattr(bluetooth, "async_request_active_scan", None)
        if request_active_scan is None:
            return
        try:
            await request_active_scan(self.hass, duration=5)
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Could not request an active Bluetooth scan", exc_info=True)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the user step to pick discovered device."""
        errors: dict[str, str] = {}

        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            discovery_info = self._discovered_devices.get(address)
            if discovery_info is None:
                errors["base"] = "unknown"
            else:
                local_name = discovery_info.name or discovery_info.address
                await self.async_set_unique_id(
                    discovery_info.address, raise_on_progress=False
                )
                self._abort_if_unique_id_configured()
                allpowers_ble = AllpowersBLE(discovery_info.device)
                try:
                    await allpowers_ble.initialise()
                except BLEAK_EXCEPTIONS:
                    errors["base"] = "cannot_connect"
                except Exception:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected error")
                    errors["base"] = "unknown"
                else:
                    return self.async_create_entry(
                        title=local_name,
                        data={
                            CONF_ADDRESS: discovery_info.address,
                        },
                    )
                finally:
                    await allpowers_ble.stop()

        if discovery := self._discovery_info:
            self._discovered_devices[discovery.address] = discovery
        else:
            if user_input is None:
                # The runtime callback only needs passive advertisements, but
                # discovery by local_name may need the scan response.
                await self._async_request_active_scan()
            current_addresses = self._async_current_ids()
            for discovery in async_discovered_service_info(self.hass):
                name = discovery.name or ""
                if (
                    discovery.address in current_addresses
                    or discovery.address in self._discovered_devices
                    or not any(name.startswith(local_name) for local_name in LOCAL_NAMES)
                ):
                    continue
                self._discovered_devices[discovery.address] = discovery

        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")

        data_schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS): vol.In(
                    {
                        service_info.address: (
                            f"{service_info.name or service_info.address} "
                            f"({service_info.address})"
                        )
                        for service_info in self._discovered_devices.values()
                    }
                ),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
        )
