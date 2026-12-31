"""Binary sensor platform for TeleHEMS (online state)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TeleHEMSDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TeleHEMSDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    def _sync_entities() -> None:
        new_entities = []
        for aid in (coordinator.data or {}).get("appliances", {}):
            if aid not in known:
                known.add(aid)
                new_entities.append(TeleHEMSOnlineBinarySensor(coordinator, aid))
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class TeleHEMSOnlineBinarySensor(
    CoordinatorEntity[TeleHEMSDataUpdateCoordinator], BinarySensorEntity
):
    """Online (powered / reachable by cloud) binary sensor."""

    _attr_has_entity_name = True
    _attr_name = "在线状态"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: TeleHEMSDataUpdateCoordinator, appliance_id: str) -> None:
        super().__init__(coordinator)
        self.appliance_id = appliance_id
        self._attr_unique_id = f"{DOMAIN}_{appliance_id}_online"

    @property
    def _meta(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("appliances", {}).get(self.appliance_id, {})

    @property
    def is_on(self) -> bool:
        return str(self._meta.get("netWorkState")) == "1"

    @property
    def device_info(self):
        meta = self._meta
        brand = meta.get("applianceBrand") or ""
        atype = meta.get("applianceType") or "电器"
        model = " ".join(x for x in (brand, atype) if x).strip()
        return {
            "identifiers": {(DOMAIN, self.appliance_id)},
            "name": meta.get("applianceName") or self.appliance_id,
            "manufacturer": "赫马 TeleHEMS",
            "model": model or "智能电器",
        }
