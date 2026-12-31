"""Sensor platform for TeleHEMS."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TeleHEMSDataUpdateCoordinator

_POWER_RE = re.compile(r"([\d.]+)\s*W")
_TEMP_RE = re.compile(r"([\d.]+)\s*℃")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: TeleHEMSDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[tuple[str, str]] = set()

    def _sync_entities() -> None:
        new_entities = []
        for aid in (coordinator.data or {}).get("appliances", {}):
            for kind, cls in (("detail", TeleHEMSSensor), ("power", TeleHEMSPowerSensor)):
                if (aid, kind) not in known:
                    known.add((aid, kind))
                    new_entities.append(cls(coordinator, aid))
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class TeleHEMSSensorBase(CoordinatorEntity[TeleHEMSDataUpdateCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: TeleHEMSDataUpdateCoordinator, appliance_id: str) -> None:
        super().__init__(coordinator)
        self.appliance_id = appliance_id

    @property
    def _meta(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("appliances", {}).get(self.appliance_id, {})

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


class TeleHEMSSensor(TeleHEMSSensorBase):
    """Human-readable status detail sensor (e.g. 加热26℃ 0.9W)."""

    _attr_icon = "mdi:text-box-outline"

    def __init__(self, coordinator: TeleHEMSDataUpdateCoordinator, appliance_id: str) -> None:
        super().__init__(coordinator, appliance_id)
        self._attr_name = "运行详情"
        self._attr_unique_id = f"{DOMAIN}_{appliance_id}_detail"

    @property
    def native_value(self) -> str:
        meta = self._meta
        detail = (meta.get("detail") or "").strip()
        if detail:
            return detail
        return "开机" if str(meta.get("runState")) in ("1", "2") else "关机"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        meta = self._meta
        nw = str(meta.get("netWorkState", ""))
        return {
            "详情原文": meta.get("detail") or "",
            "网络状态": "在线" if nw == "1" else "离线/未通电",
            "类型": meta.get("applianceType"),
            "品牌": meta.get("applianceBrand"),
        }


class TeleHEMSPowerSensor(TeleHEMSSensorBase):
    """Instantaneous power in Watts parsed from detail string."""

    _attr_name = "功率"
    _attr_native_unit_of_measurement = "W"
    _attr_device_class = "power"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:flash"

    def __init__(self, coordinator: TeleHEMSDataUpdateCoordinator, appliance_id: str) -> None:
        super().__init__(coordinator, appliance_id)
        self._attr_unique_id = f"{DOMAIN}_{appliance_id}_power"

    @property
    def native_value(self) -> float | None:
        detail = (self._meta.get("detail") or "").strip()
        m = _POWER_RE.search(detail)
        if m:
            return float(m.group(1))
        if str(self._meta.get("runState")) not in ("1", "2"):
            return 0.0
        return None
