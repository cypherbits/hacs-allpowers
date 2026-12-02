from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakDBusError, BleakError
from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS as BLEAK_EXCEPTIONS
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    BleakNotFoundError,
    establish_connection,
    retry_bluetooth_connection_error,
)

from .const import CHARACTERISTIC_NOTIFY, CHARACTERISTIC_WRITE
from .models import AllpowersState

BLEAK_BACKOFF_TIME = 0.25
# Reconnection must be bounded: an out-of-range device must never turn into
# an unbounded reconnect loop that keeps a CPU core busy.
MAX_RECONNECT_ATTEMPTS = 10
MAX_RECONNECT_BACKOFF = 300
COMMAND_RETRIES = 3
# After giving up, wait for this long before an advertisement can start a new
# reconnect cycle. Without it, every advertisement would restart the loop.
RECONNECT_COOLDOWN = 300.0

_LOGGER = logging.getLogger(__name__)


class AllpowersBLE:
    """Allpowers BLE interface."""

    def __init__(
        self,
        ble_device: BLEDevice,
        advertisement_data: AdvertisementData | None = None,
    ) -> None:
        """Init the Allpowers BLE."""
        self._ble_device = ble_device
        self._advertisement_data = advertisement_data
        self._operation_lock = asyncio.Lock()
        self._state = AllpowersState()
        self._connect_lock: asyncio.Lock = asyncio.Lock()
        self._client: BleakClientWithServiceCache | None = None
        self._expected_disconnect = False
        self.loop = asyncio.get_running_loop()
        self._callbacks: list[Callable[[AllpowersState], None]] = []
        self._disconnected_callbacks: list[Callable[[], None]] = []
        self._reconnect_task: asyncio.Task | None = None
        self._stopped = False
        self._next_reconnect_at = 0.0
        self._gave_up_warned = False
        self._notifying = False

    def set_ble_device_and_advertisement_data(
        self, ble_device: BLEDevice, advertisement_data: AdvertisementData
    ) -> None:
        """Set the ble device and resume reconnecting if it is back in range."""
        self._ble_device = ble_device
        self._advertisement_data = advertisement_data
        # A device that was out of range for longer than the bounded reconnect
        # window will not produce another disconnect event. Advertisements are
        # then the only signal that it is reachable again. Respect the cooldown
        # so frequent advertisements cannot restart an unbounded retry loop.
        if not self._is_connected and self.loop.time() >= self._next_reconnect_at:
            self._schedule_reconnect()

    @property
    def address(self) -> str:
        """Return the address."""
        return self._ble_device.address

    @property
    def name(self) -> str:
        """Get the name of the device."""
        return self._ble_device.name or self._ble_device.address

    @property
    def rssi(self) -> int | None:
        """Get the rssi of the device."""
        if self._advertisement_data:
            return self._advertisement_data.rssi
        return None

    @property
    def state(self) -> AllpowersState:
        """Return the state."""
        return self._state

    @property
    def ac_on(self) -> bool:
        """Return the state of AC."""
        return self._state.ac_on

    @property
    def dc_on(self) -> bool:
        """Return the state of DC."""
        return self._state.dc_on

    @property
    def light_on(self) -> bool:
        """Return the state of Light."""
        return self._state.light_on

    @property
    def percent_remain(self) -> int:
        """Return percentage battery remaining."""
        return self._state.percent_remain

    @property
    def minutes_remain(self) -> int:
        """Return minutes of battery remaining."""
        return self._state.minutes_remain

    @property
    def watts_import(self) -> int:
        """Return incoming power in watts."""
        return self._state.watts_import

    @property
    def watts_export(self) -> int:
        """Return outgoing power in watts."""
        return self._state.watts_export

    def _build_status_payload(self) -> bytes:
        """Build the status command sent to the device."""
        payload = bytearray(bytes.fromhex("a56500b10101000071"))
        payload[7] = 0

        if self.light_on:
            payload[7] |= 1 << 5
        if self.dc_on:
            payload[7] |= 1 << 0
        if self.ac_on:
            payload[7] |= 1 << 1

        # Reverse-engineered checksum: it works for the states we support.
        payload[8] = 113 - payload[7]
        if self.ac_on:
            payload[8] += 4

        return bytes(payload)

    async def _change_status_to_device(self) -> None:
        """Send the current state back to the device."""
        await self._send_command(self._build_status_payload())

    async def _set_state(self, attribute: str, enabled: bool) -> None:
        """Update a state flag and write it, rolling back on failure."""
        previous = getattr(self._state, attribute)
        setattr(self._state, attribute, enabled)
        try:
            await self._change_status_to_device()
        except BaseException:
            # Roll back on errors and cancellation so the entity does not
            # report a state the device never received.
            setattr(self._state, attribute, previous)
            raise

    async def set_torch(self, enabled: bool) -> None:
        """Set the current value of the light."""
        await self._set_state("light_on", enabled)

    async def set_ac(self, enabled: bool) -> None:
        """Set the current value of the AC."""
        await self._set_state("ac_on", enabled)

    async def set_dc(self, enabled: bool) -> None:
        """Set the current value of the DC."""
        await self._set_state("dc_on", enabled)

    async def stop(self) -> None:
        """Stop the Allpowers BLE."""
        self._stopped = True
        task = self._reconnect_task
        self._reconnect_task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await self._execute_disconnect()

    def _fire_callbacks(self) -> None:
        """Fire the callbacks."""
        for callback in self._callbacks:
            callback(self._state)

    def register_callback(
        self, callback: Callable[[AllpowersState], None]
    ) -> Callable[[], None]:
        """Register a callback to be called when the state changes."""

        def unregister_callback() -> None:
            self._callbacks.remove(callback)

        self._callbacks.append(callback)
        return unregister_callback

    def _fire_disconnected_callbacks(self) -> None:
        """Fire the disconnected callbacks."""
        for callback in self._disconnected_callbacks:
            callback()

    def register_disconnected_callback(
        self, callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Register a callback to be called when the device disconnects."""

        def unregister_callback() -> None:
            self._disconnected_callbacks.remove(callback)

        self._disconnected_callbacks.append(callback)
        return unregister_callback

    async def initialise(self) -> None:
        """Initialize the device."""
        await self._ensure_connected()
        await self._start_notify()

    async def _start_notify(self) -> None:
        """Subscribe to notifications once per connection."""
        client = self._client
        if client is None:
            raise BleakError(f"{self.name}: not connected")
        if self._notifying:
            return
        # Mark it first so a concurrent command does not subscribe twice.
        self._notifying = True
        try:
            await client.start_notify(
                CHARACTERISTIC_NOTIFY, self._notification_handler
            )
        except BLEAK_EXCEPTIONS:
            # A client that cannot subscribe is unusable. Drop it so the next
            # attempt starts from a clean connection instead of a half-set-up
            # client that still reports is_connected.
            self._notifying = False
            await self._execute_disconnect()
            raise

    @property
    def _is_connected(self) -> bool:
        """Return True if the client is currently connected."""
        return self._client is not None and self._client.is_connected

    async def _ensure_connected(self) -> None:
        """Ensure connection to device is established."""
        if self._stopped:
            raise BleakError(f"{self.name}: device is stopped")
        if self._connect_lock.locked():
            _LOGGER.debug(
                "%s: Connection already in progress, "
                + "waiting for it to complete; RSSI: %s",
                self.name,
                self.rssi,
            )
        if self._is_connected:
            return
        async with self._connect_lock:
            # Check again while holding the lock
            if self._stopped:
                raise BleakError(f"{self.name}: device is stopped")
            if self._is_connected:
                return
            _LOGGER.debug("%s: Connecting; RSSI: %s", self.name, self.rssi)
            client = await establish_connection(
                BleakClientWithServiceCache,
                self._ble_device,
                self.name,
                self._disconnected,
                use_services_cache=True,
                ble_device_callback=lambda: self._ble_device,
            )
            _LOGGER.debug("%s: Connected; RSSI: %s", self.name, self.rssi)

            self._client = client
            self._expected_disconnect = False
            self._next_reconnect_at = 0.0
            self._gave_up_warned = False
            self._notifying = False

    def _schedule_reconnect(self) -> None:
        """Start a reconnect task unless one is already running."""
        if self._stopped:
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = asyncio.create_task(
            self._reconnect(), name=f"{self.name} reconnect"
        )

    async def _reconnect(self) -> None:
        """Attempt to reconnect with a bounded, exponential backoff."""
        try:
            for attempt in range(1, MAX_RECONNECT_ATTEMPTS + 1):
                if self._stopped:
                    return
                delay = min(
                    BLEAK_BACKOFF_TIME * (2 ** (attempt - 1)),
                    MAX_RECONNECT_BACKOFF,
                )
                try:
                    await self.initialise()
                except BLEAK_EXCEPTIONS as ex:
                    if attempt == MAX_RECONNECT_ATTEMPTS:
                        _LOGGER.debug(
                            "%s: Reconnect attempt %s/%s failed: %s",
                            self.name,
                            attempt,
                            MAX_RECONNECT_ATTEMPTS,
                            ex,
                        )
                        break
                    _LOGGER.debug(
                        "%s: Reconnect attempt %s/%s failed: %s; retrying in %ss",
                        self.name,
                        attempt,
                        MAX_RECONNECT_ATTEMPTS,
                        ex,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue

                self._next_reconnect_at = 0.0
                self._gave_up_warned = False
                # Notifications are the usual "connected" signal, but a quiet
                # device should not stay marked as disconnected after a
                # successful GATT connection.
                self._fire_callbacks()
                _LOGGER.debug(
                    "%s: Reconnected after %s attempt(s)", self.name, attempt
                )
                return
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("%s: Unexpected error while reconnecting", self.name)
            self._next_reconnect_at = self.loop.time() + RECONNECT_COOLDOWN
            return

        if self._stopped:
            return

        self._next_reconnect_at = self.loop.time() + RECONNECT_COOLDOWN
        if self._gave_up_warned:
            _LOGGER.debug(
                "%s: Still disconnected; next retry after an advertisement "
                "and %ss cooldown",
                self.name,
                RECONNECT_COOLDOWN,
            )
            return

        _LOGGER.warning(
            "%s: Giving up reconnecting after %s attempts; retrying only after "
            "an advertisement and %ss cooldown; RSSI: %s",
            self.name,
            MAX_RECONNECT_ATTEMPTS,
            RECONNECT_COOLDOWN,
            self.rssi,
        )
        self._gave_up_warned = True

    def _notification_handler(self, _sender: int, data: bytearray) -> None:
        """Handle notification responses."""
        _LOGGER.debug("%s: Notification received: %s", self.name, data.hex())

        if len(data) <= 14:
            return

        battery_percentage = data[8]
        dc_on = data[7] >> 0 & 1 == 1
        ac_on = data[7] >> 1 & 1 == 1
        torch_on = data[7] >> 4 & 1 == 1
        output_power = (256 * data[11]) + data[12]
        input_power = (256 * data[9]) + data[10]
        minutes_remaining = (256 * data[13]) + data[14]

        self._state = AllpowersState(
            ac_on=ac_on,
            dc_on=dc_on,
            light_on=torch_on,
            percent_remain=battery_percentage,
            minutes_remain=minutes_remaining,
            watts_export=output_power,
            watts_import=input_power,
        )

        self._fire_callbacks()

        _LOGGER.debug(
            "%s: Notification received; RSSI: %s: %s %s",
            self.name,
            self.rssi,
            data.hex(),
            self._state,
        )

    def _disconnected(self, client: BleakClientWithServiceCache) -> None:
        """Disconnected callback."""
        if self._client is not None and self._client is not client:
            # A stale callback from an older client must not mark the new
            # connection as disconnected.
            return
        self._notifying = False
        self._fire_disconnected_callbacks()
        if self._expected_disconnect:
            _LOGGER.debug(
                "%s: Disconnected from device; RSSI: %s", self.name, self.rssi
            )
            return
        _LOGGER.warning(
            "%s: Device unexpectedly disconnected; RSSI: %s",
            self.name,
            self.rssi,
        )
        if self.loop.time() >= self._next_reconnect_at:
            self._schedule_reconnect()

    async def _execute_disconnect(self) -> None:
        """Execute disconnection."""
        async with self._connect_lock:
            client = self._client
            self._expected_disconnect = True
            self._client = None
            self._notifying = False
            if client is None or not client.is_connected:
                return
            with suppress(*BLEAK_EXCEPTIONS):
                await client.stop_notify(CHARACTERISTIC_NOTIFY)
            with suppress(*BLEAK_EXCEPTIONS):
                await client.disconnect()

    async def _send_command(self, commands: list[bytes] | bytes) -> None:
        """Send commands to the device, connecting if needed."""
        if self._stopped:
            raise BleakError(f"{self.name}: device is stopped")
        if not isinstance(commands, list):
            commands = [commands]
        await self.initialise()
        await self._send_command_while_connected(commands)

    async def _send_command_while_connected(self, commands: list[bytes]) -> None:
        """Send commands while holding the operation lock."""
        _LOGGER.debug(
            "%s: Sending commands %s",
            self.name,
            [command.hex() for command in commands],
        )
        if self._operation_lock.locked():
            _LOGGER.debug(
                "%s: Operation already in progress, "
                + "waiting for it to complete; RSSI: %s",
                self.name,
                self.rssi,
            )
        async with self._operation_lock:
            try:
                await self._send_command_locked(commands)
            except BleakNotFoundError:
                _LOGGER.exception(
                    "%s: device not found, no longer in range, or poor RSSI: %s",
                    self.name,
                    self.rssi,
                )
                raise
            except BLEAK_EXCEPTIONS:
                _LOGGER.debug("%s: communication failed", self.name, exc_info=True)
                raise

    @retry_bluetooth_connection_error(COMMAND_RETRIES)
    async def _send_command_locked(self, commands: list[bytes]) -> None:
        """Send commands, disconnecting so a retry can reconnect."""
        try:
            await self.initialise()
            await self._execute_command_locked(commands)
        except BleakDBusError as ex:
            # Disconnect so we can reset state and try again
            await asyncio.sleep(BLEAK_BACKOFF_TIME)
            _LOGGER.debug(
                "%s: RSSI: %s; Backing off %ss; Disconnecting due to error: %s",
                self.name,
                self.rssi,
                BLEAK_BACKOFF_TIME,
                ex,
            )
            await self._execute_disconnect()
            raise
        except BleakError as ex:
            # Disconnect so we can reset state and try again
            _LOGGER.debug(
                "%s: RSSI: %s; Disconnecting due to error: %s",
                self.name,
                self.rssi,
                ex,
            )
            await self._execute_disconnect()
            raise

    async def _execute_command_locked(self, commands: list[bytes]) -> None:
        """Write commands to the device."""
        if self._client is None or not self._client.is_connected:
            raise BleakError(f"{self.name}: not connected")
        for command in commands:
            await self._client.write_gatt_char(CHARACTERISTIC_WRITE, command)
