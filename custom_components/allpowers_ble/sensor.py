from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfPower, UnitOfTime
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

PERCENT_REMAIN_DESCRIPTION = SensorEntityDescription(
    key="percent_remain",
    device_class=SensorDeviceClass.BATTERY,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="Remaining Charge",
    native_unit_of_measurement=PERCENTAGE,
    state_class=SensorStateClass.MEASUREMENT,
)

MINUTES_REMAIN_DESCRIPTION = SensorEntityDescription(
    key="minutes_remain",
    device_class=SensorDeviceClass.DURATION,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="Remaining Time",
    native_unit_of_measurement=UnitOfTime.MINUTES,
    state_class=SensorStateClass.MEASUREMENT,
)

WATTS_IMPORT_DESCRIPTION = SensorEntityDescription(
    key="watts_import",
    device_class=SensorDeviceClass.POWER,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="Battery Watts Import",
    native_unit_of_measurement=UnitOfPower.WATT,
    state_class=SensorStateClass.MEASUREMENT,
)

WATTS_EXPORT_DESCRIPTION = SensorEntityDescription(
    key="watts_export",
    device_class=SensorDeviceClass.POWER,
    entity_registry_enabled_default=True,
    entity_registry_visible_default=True,
    has_entity_name=True,
    name="Battery Watts Export",
    native_unit_of_measurement=UnitOfPower.WATT,
    state_class=SensorStateClass.MEASUREMENT,
)

SENSOR_DESCRIPTIONS = [
    PERCENT_REMAIN_DESCRIPTION,
    MINUTES_REMAIN_DESCRIPTION,
    WATTS_IMPORT_DESCRIPTION,
    WATTS_EXPORT_DESCRIPTION,
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the platform for Allpowers BLE"""
    data: AllpowersBLEData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        AllpowersBLESensor(
            data.coordinator,
            data.device,
            entry.title,
            description,
        )
        for description in SENSOR_DESCRIPTIONS
    )


class AllpowersBLESensor(
    CoordinatorEntity[AllpowersBLECoordinator], SensorEntity, RestoreEntity
):
    """Generic sensor for Allpowers BLE"""

    def __init__(
        self,
        coordinator: AllpowersBLECoordinator,
        device: AllpowersBLE,
        name: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._coordinator = coordinator
        self._device = device
        self._key = description.key
        self._attr_native_value: int | None = None
        self._last_connected: bool | None = None
        self.entity_description = description
        self._attr_unique_id = f"{device.address}_{self._key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            name=name,
            manufacturer="Allpowers",
            connections={(dr.CONNECTION_BLUETOOTH, device.address)},
        )

    async def async_added_to_hass(self) -> None:
        """Restore the last known value."""
        await super().async_added_to_hass()
        if not (last_state := await self.async_get_last_state()):
            return
        try:
            self._attr_native_value = int(float(last_state.state))
        except (TypeError, ValueError):
            return

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator"""
        value = getattr(self._device, self._key)
        connected = self._coordinator.connected
        # Notifications arrive in bursts (~1/s per battery): only write the
        # state when the value actually changed, otherwise every notification
        # fires a state_changed event and wakes up listeners for nothing.
        # Connection changes must still be written because availability
        # depends on them.
        if value == self._attr_native_value and connected == self._last_connected:
            return
        self._attr_native_value = value
        self._last_connected = connected
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Return True while the device is connected."""
        return self._coordinator.connected
