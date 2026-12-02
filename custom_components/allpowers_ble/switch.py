from typing import Any

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .allpowers import AllpowersBLE
from .const import DOMAIN
from .coordinator import AllpowersBLECoordinator
from .models import AllpowersBLEData

AC_SWITCH_DESCRIPTION = SwitchEntityDescription(
    key="ac",
    device_class=SwitchDeviceClass.OUTLET,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="AC",
)

DC_SWITCH_DESCRIPTION = SwitchEntityDescription(
    key="dc",
    device_class=SwitchDeviceClass.OUTLET,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="DC",
)

TORCH_SWITCH_DESCRIPTION = SwitchEntityDescription(
    key="torch",
    device_class=SwitchDeviceClass.SWITCH,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="Light",
)

SWITCH_DESCRIPTIONS = [
    AC_SWITCH_DESCRIPTION,
    DC_SWITCH_DESCRIPTION,
    TORCH_SWITCH_DESCRIPTION,
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the platform for Allpowers BLE"""
    data: AllpowersBLEData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        AllpowersBLESwitch(
            data.coordinator,
            data.device,
            entry.title,
            description,
        )
        for description in SWITCH_DESCRIPTIONS
    )


class AllpowersBLESwitch(
    CoordinatorEntity[AllpowersBLECoordinator], SwitchEntity, RestoreEntity
):
    """Generic switch for Allpowers BLE"""

    def __init__(
        self,
        coordinator: AllpowersBLECoordinator,
        device: AllpowersBLE,
        name: str,
        description: SwitchEntityDescription,
    ) -> None:
        """Initialize switch"""
        super().__init__(coordinator)
        self._coordinator = coordinator
        self._device = device
        self._attr_is_on = False
        self._last_action = None
        self._last_state: bool | None = None
        self._last_connected: bool | None = None
        self._key = description.key
        self.entity_description = description
        self._attr_unique_id = f"{device.address}_{self._key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            name=name,
            manufacturer="Allpowers",
            connections={(dr.CONNECTION_BLUETOOTH, device.address)},
        )

    async def async_added_to_hass(self) -> None:
        """Run when entity about to be added."""
        await super().async_added_to_hass()
        if not (last_state := await self.async_get_last_state()):
            return
        self._attr_is_on = last_state.state == STATE_ON
        if (last_action := last_state.attributes.get("last_action")) in (
            "On",
            "Off",
        ):
            self._last_action = last_action

    def _device_is_on(self) -> bool:
        """Return the current state reported by the device."""
        if self._key == "ac":
            return self._device.ac_on
        if self._key == "dc":
            return self._device.dc_on
        if self._key == "torch":
            return self._device.light_on
        return False

    async def async_turn_off(self, **kwargs) -> None:
        """Turn entity off"""
        if self._key not in ["ac", "dc", "torch"]:
            return
        await getattr(self._device, f"set_{self._key}")(False)
        self._attr_is_on = False
        self._last_state = False
        self._last_connected = self._coordinator.connected
        self._last_action = "Off"
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs) -> None:
        """Turn entity on"""
        if self._key not in ["ac", "dc", "torch"]:
            return
        await getattr(self._device, f"set_{self._key}")(True)
        self._attr_is_on = True
        self._last_state = True
        self._last_connected = self._coordinator.connected
        self._last_action = "On"
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator"""
        # Notifications arrive in bursts (~1/s per battery): skip redundant
        # state writes so unchanged switches do not fire state_changed events.
        # Connection changes are always written because assumed_state depends
        # on them.
        is_on = self._device_is_on()
        connected = self._coordinator.connected
        if is_on == self._last_state and connected == self._last_connected:
            return
        self._attr_is_on = is_on
        self._last_state = is_on
        self._last_connected = connected
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Keep switches available so commands can trigger a reconnect."""
        return True

    @property
    def assumed_state(self) -> bool:
        """Return True when the real state cannot be read from the device."""
        return not self._coordinator.connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes"""
        return {"last_action": self._last_action}
