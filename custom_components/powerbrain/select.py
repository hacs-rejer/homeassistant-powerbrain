"""Select platform for cFos Powerbrain — phase mode selection."""
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .__init__ import get_entity_deviceinfo
from .__init__ import PowerbrainUpdateCoordinator
from .const import DOMAIN
from .powerbrain import Evse
from .powerbrain import Powerbrain

PHASE_TO_INT = {"1 phase": 1, "3 phases": 3}
INT_TO_PHASE = {value: option for option, value in PHASE_TO_INT.items()}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the select entities for powerbrain integration."""
    brain: Powerbrain = hass.data[DOMAIN][entry.entry_id]

    entities = []
    for device in brain.devices.values():
        if device.attributes["is_evse"] and device.is_internal:
            await hass.async_add_executor_job(device.update_phase_mode)
            entities.append(
                EvsePhaseSelectEntity(
                    hass.data[DOMAIN][entry.entry_id + "_coordinator"],
                    device,
                    "Phase Mode",
                )
            )
    async_add_entities(entities)


class EvsePhaseSelectEntity(CoordinatorEntity, SelectEntity):
    """Select entity for EVSE phase mode (1-phase / 3-phase)."""

    def __init__(
        self,
        coordinator: PowerbrainUpdateCoordinator,
        device: Evse,
        name: str,
    ) -> None:
        """Initialize phase select entity."""
        super().__init__(coordinator)
        self.device = device
        self._attr_has_entity_name = True
        self._attr_unique_id = (
            f"{coordinator.brain.attributes['vsn']['serialno']}"
            f"_{self.device.dev_id}_{name}"
        )
        self._attr_name = name
        self._attr_options = list(PHASE_TO_INT)
        self._attr_icon = "mdi:sine-wave"

    @property
    def current_option(self) -> str | None:
        """Selected phase mode, as last read from the wallbox."""
        return INT_TO_PHASE.get(self.device.phases)

    async def async_select_option(self, option: str) -> None:
        """Change phase mode."""
        try:
            await self.hass.async_add_executor_job(
                self.device.set_phase_mode, PHASE_TO_INT[option]
            )
        except ValueError as exc:
            raise HomeAssistantError(str(exc)) from exc
        self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Information of the parent device."""
        return get_entity_deviceinfo(self.device)
