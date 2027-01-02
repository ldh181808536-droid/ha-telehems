"""Constants for the TeleHEMS (赫马) integration."""

DOMAIN = "telehems"
DEFAULT_SCAN_INTERVAL = 12600  # 3.5 小时，随机范围 3～4 小时
MIN_SCAN_INTERVAL = 10800  # 3 小时
MAX_SCAN_INTERVAL = 14400  # 4 小时
APPLIANCE_CACHE_SECONDS = 600

# 控制受理后设备回报可能滞后：这段窗口内压住迟到快照，避免卡片闪回旧状态。
CONTROL_HOLD_SECONDS = 8.0
CONTROL_TTL_SECONDS = 60.0
CONTROL_MISMATCHES = 2

CONF_SCAN_INTERVAL = "scan_interval"
