"""Constants for the TeleHEMS (赫马) integration."""

DOMAIN = "telehems"
DEFAULT_SCAN_INTERVAL = 12600  # 3.5 小时，随机范围 3～4 小时
MIN_SCAN_INTERVAL = 10800  # 3 小时
MAX_SCAN_INTERVAL = 14400  # 4 小时
APPLIANCE_CACHE_SECONDS = 600

CONF_SCAN_INTERVAL = "scan_interval"
