"""China market data provider with failover support."""

import logging
from datetime import datetime
from typing import List, Optional

from valuecell.adapters.assets.base import BaseDataAdapter
from valuecell.adapters.assets.types import Asset, AssetPrice, AssetSearchQuery, AssetSearchResult

logger = logging.getLogger(__name__)


class DataSourceError(Exception):
    pass


class ChinaMarketProvider:
    def __init__(self, providers: Optional[List[BaseDataAdapter]] = None):
        self.providers = providers or []
        self._healthy_providers: List[BaseDataAdapter] = list(self.providers)

    def add_provider(self, provider: BaseDataAdapter) -> None:
        self.providers.append(provider)
        self._healthy_providers.append(provider)

    def _try_providers(self, method_name: str, *args, **kwargs):
        last_error = None
        for provider in self._healthy_providers:
            try:
                method = getattr(provider, method_name)
                result = method(*args, **kwargs)
                if result is not None:
                    return result
            except Exception as e:
                logger.warning(f"{provider.__class__.__name__}.{method_name} failed: {e}")
                last_error = e
                continue

        if last_error:
            raise DataSourceError(f"All providers failed: {last_error}")
        return None

    def get_real_time_price(self, ticker: str) -> Optional[AssetPrice]:
        return self._try_providers("get_real_time_price", ticker)

    def get_historical_prices(
        self,
        ticker: str,
        start_date: datetime,
        end_date: datetime,
        interval: str = "1d",
    ) -> List[AssetPrice]:
        result = self._try_providers("get_historical_prices", ticker, start_date, end_date, interval)
        return result or []

    def get_asset_info(self, ticker: str) -> Optional[Asset]:
        return self._try_providers("get_asset_info", ticker)

    def search_assets(self, query: AssetSearchQuery) -> List[AssetSearchResult]:
        result = self._try_providers("search_assets", query)
        return result or []

    def health_check(self) -> dict:
        status = {}
        for provider in self.providers:
            name = provider.__class__.__name__
            try:
                result = provider.get_real_time_price("SSE:600519")
                status[name] = "healthy" if result else "degraded"
            except Exception as e:
                status[name] = f"unhealthy: {e}"
        return status