"""Switch platform for TeleHEMS."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import TeleHEMSError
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
                new_entities.append(TeleHEMSSwitch(coordinator, aid))
        if new_entities:
            async_add_entities(new_entities)

    _sync_entities()
    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))


class TeleHEMSSwitch(CoordinatorEntity[TeleHEMSDataUpdateCoordinator], SwitchEntity):
    """Represent a TeleHEMS appliance switch."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:power"

    def __init__(self, coordinator: TeleHEMSDataUpdateCoordinator, appliance_id: str) -> None:
        super().__init__(coordinator)
        self.appliance_id = appliance_id
        self._attr_name = None
        self._attr_unique_id = f"{DOMAIN}_{appliance_id}"

    @property
    def _meta(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("appliances", {}).get(self.appliance_id, {})

    @property
    def is_on(self) -> bool | None:
        run_state = str(self._meta.get("runState", "0"))
        return run_state in ("1", "2")

    @property
    def available(self) -> bool:
        # Keep switch controllable even when remote device is offline (netWorkState=0),
        # as long as coordinator data is loaded.
        return self.coordinator.last_update_success and bool(self._meta)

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
            "model": model or str(meta.get("deviceType") or "智能电器"),
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        meta = self._meta
        nw = str(meta.get("netWorkState", ""))
        return {
            "运行状态值": meta.get("runState"),
            "网络状态": "在线" if nw == "1" else "离线/未通电",
            "状态详情": meta.get("detail") or "",
        }

    async def _async_set_state(self, turn_on: bool) -> None:
        # 先更新卡片再发请求：与原 App 一致，点击后立即响应，
        # 后续迟到的旧快照由 coordinator 的 settle 窗口挡住。
        previous = self.coordinator.apply_switch_optimistic(self.appliance_id, turn_on)
        try:
            result = await self.hass.async_add_executor_job(
                self.coordinator.client.switch_appliance, self.appliance_id, turn_on
            )
        except TeleHEMSError as err:
            self.coordinator.restore_switch_state(self.appliance_id, previous)
            raise HomeAssistantError(f"赫马设备开关控制失败：{err}") from err
        self.coordinator.apply_switch_result(self.appliance_id, result, turn_on)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_state(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_state(False)
