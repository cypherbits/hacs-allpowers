import logging

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .allpowers import AllpowersBLE
from .const import DOMAIN
from .models import AllpowersState

_LOGGER = logging.getLogger(__name__)


class AllpowersBLECoordinator(DataUpdateCoordinator[None]):
    """Data coordinator for receiving updates from Allpowers BLE battery"""

    def __init__(self, hass: HomeAssistant, allpowers_ble: AllpowersBLE) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
        )
        self._allpowers_ble = allpowers_ble
        self.connected: bool = True
        allpowers_ble.register_callback(self._async_handle_update)
        allpowers_ble.register_disconnected_callback(self._async_handle_disconnect)

    @callback
    def _async_handle_update(self, _state: AllpowersState) -> None:
        """Trigger the entity callbacks."""
        self.connected = True
        self.async_set_updated_data(None)

    @callback
    def _async_handle_disconnect(self) -> None:
        """Trigger the callbacks for disconnected."""
        self.connected = False
        self.async_update_listeners()
