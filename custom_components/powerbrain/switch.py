"""Switch platform of powerbrain integration."""
from typing import Any

from homeassistant.components.switch import SwitchDeviceClass
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .__init__ import get_entity_deviceinfo
from .__init__ import PowerbrainUpdateCoordinator
from .const import DOMAIN
from .powerbrain import Evse
from .powerbrain import Powerbrain


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the switch entities for powerbrain integration."""
    brain: Powerbrain = hass.data[DOMAIN][entry.entry_id]

    entities: list[SwitchEntity] = []
    for device in brain.devices.values():
        if device.attributes["is_evse"]:
            entities.append(
                EnableChargingSwitchEntity(
                    hass.data[DOMAIN][entry.entry_id + "_coordinator"],
                    device,
                    "Charging Enabled",
                )
            )
            entities.append(
                EnableRulesSwitchEntity(
                    hass.data[DOMAIN][entry.entry_id + "_coordinator"],
                    device,
                    "Charging Rules Enabled",
                )
            )
            entities.append(
                EnableUserRulesSwitchEntity(
                    hass.data[DOMAIN][entry.entry_id + "_coordinator"],
                    device,
                    "User Rules Enabled",
                )
            )
            if device.is_internal:
                entities.append(
                    PhaseLockSwitchEntity(
                        hass.data[DOMAIN][entry.entry_id + "_coordinator"],
                        device,
                        "Phase Switch Lock",
                    )
                )
    async_add_entities(entities)


class EnableChargingSwitchEntity(CoordinatorEntity, SwitchEntity):
    """Switch entity for evse."""

    def __init__(
        self, coordinator: PowerbrainUpdateCoordinator, device: Evse, name: str
    ) -> None:
        """Initialize entity for charging current override."""
        super().__init__(coordinator)
        self.device = device
        self._attr_has_entity_name = True
        self._attr_unique_id = f"{coordinator.brain.attributes['vsn']['serialno']}_{self.device.dev_id}_{name}"
        self._attr_name = name
        self._attr_device_class = SwitchDeviceClass.SWITCH
        self._attr_icon = "mdi:ev-station"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn switch on."""
        await self.hass.async_add_executor_job(self.device.disable_charging, False)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn switch off."""
        await self.hass.async_add_executor_job(self.device.disable_charging, True)
        await self.coordinator.async_request_refresh()

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Information of the parent device."""
        return get_entity_deviceinfo(self.device)

    @property
    def is_on(self) -> bool:
        """Switch status."""
        overridebit1 = self.device.attributes.get("overrides", 0) & 0b0001
        return not overridebit1


class EnableRulesSwitchEntity(CoordinatorEntity, SwitchEntity):
    """Switch entity for evse."""

    def __init__(
        self, coordinator: PowerbrainUpdateCoordinator, device: Evse, name: str
    ) -> None:
        """Initialize entity for evse rules switch."""
        super().__init__(coordinator)
        self.device = device
        self._attr_has_entity_name = True
        self._attr_unique_id = f"{coordinator.brain.attributes['vsn']['serialno']}_{self.device.dev_id}_{name}"
        self._attr_name = name
        self._attr_device_class = SwitchDeviceClass.SWITCH

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn switch on."""
        await self.hass.async_add_executor_job(
            self.device.disable_charging_rules, False
        )
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn switch off."""
        await self.hass.async_add_executor_job(self.device.disable_charging_rules, True)
        await self.coordinator.async_request_refresh()

    @callback
    def _handle_coordinator_update(self) -> None:
        self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Information of the parent device."""
        return get_entity_deviceinfo(self.device)

    @property
    def is_on(self) -> bool:
        """Switch status."""
        overridebit2 = self.device.attributes.get("overrides", 0) & 0b0010
        return not overridebit2


class EnableUserRulesSwitchEntity(EnableRulesSwitchEntity):
    """Switch entity for evse user rules."""

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn switch on."""
        await self.hass.async_add_executor_job(self.device.disable_user_rules, False)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn switch off."""
        await self.hass.async_add_executor_job(self.device.disable_user_rules, True)
        await self.coordinator.async_request_refresh()

    @property
    def is_on(self) -> bool:
        """Switch status."""
        overridebit3 = self.device.attributes.get("overrides", 0) & 0b0100
        return not overridebit3


class PhaseLockSwitchEntity(CoordinatorEntity, SwitchEntity, RestoreEntity):
    """While on, the phase mode can only be changed with no vehicle connected."""

    def __init__(
        self, coordinator: PowerbrainUpdateCoordinator, device: Evse, name: str
    ) -> None:
        """Initialize the lock."""
        super().__init__(coordinator)
        self.device = device
        self._attr_has_entity_name = True
        self._attr_unique_id = f"{coordinator.brain.attributes['vsn']['serialno']}_{self.device.dev_id}_{name}"
        self._attr_name = name
        self._attr_icon = "mdi:lock"

    async def async_added_to_hass(self) -> None:
        """Restore the lock after a restart, it is on unless it was turned off."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        self.device.phase_lock = last_state is None or last_state.state != "off"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn switch on."""
        self.device.phase_lock = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn switch off."""
        self.device.phase_lock = False
        self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Information of the parent device."""
        return get_entity_deviceinfo(self.device)

    @property
    def is_on(self) -> bool:
        """Switch status."""
        return self.device.phase_lock
