import os
from dataclasses import dataclass, field
from typing import List


@dataclass
class ChinaMarketSettings:
    tushare_token: str = field(default_factory=lambda: os.getenv("TUSHARE_TOKEN", ""))
    market_type: str = field(default_factory=lambda: os.getenv("MARKET_TYPE", "china"))
    default_data_source: str = field(default_factory=lambda: os.getenv("DEFAULT_DATA_SOURCE", "tushare"))
    data_source_priority: List[str] = field(default_factory=lambda: ["tushare", "akshare", "baostock"])

    enable_t1_restriction: bool = field(
        default_factory=lambda: os.getenv("ENABLE_T1_RESTRICTION", "true").lower() == "true"
    )
    enable_price_limit: bool = field(
        default_factory=lambda: os.getenv("ENABLE_PRICE_LIMIT", "true").lower() == "true"
    )
    enable_lot_size_check: bool = field(
        default_factory=lambda: os.getenv("ENABLE_LOT_SIZE_CHECK", "true").lower() == "true"
    )
    enable_trading_hours_check: bool = field(
        default_factory=lambda: os.getenv("ENABLE_TRADING_HOURS_CHECK", "false").lower() == "true"
    )


_settings: ChinaMarketSettings = None


def get_china_market_settings() -> ChinaMarketSettings:
    global _settings
    if _settings is None:
        _settings = ChinaMarketSettings()
    return _settings


def reset_settings() -> None:
    global _settings
    _settings = None