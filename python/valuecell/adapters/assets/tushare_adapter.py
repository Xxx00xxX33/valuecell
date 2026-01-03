"""Tushare adapter for Chinese A-share market data.

Primary data source for A-share market with comprehensive coverage.
Requires Tushare Pro API token (minimum 120 points for daily data).
"""

import os
from datetime import datetime, timedelta
from decimal import Decimal
from typing import List, Optional, Set

import pandas as pd

try:
    import tushare as ts
except ImportError:
    ts = None

from valuecell.adapters.assets.base import AdapterCapability, BaseDataAdapter
from valuecell.adapters.assets.types import (
    Asset,
    AssetPrice,
    AssetSearchQuery,
    AssetSearchResult,
    AssetType,
    DataSource,
    Exchange,
    LocalizedName,
    MarketInfo,
    MarketStatus,
)


class TushareAdapter(BaseDataAdapter):
    """Tushare Pro API adapter for A-share market data."""

    def __init__(self, token: Optional[str] = None, **kwargs):
        """Initialize Tushare adapter.

        Args:
            token: Tushare Pro API token. Falls back to TUSHARE_TOKEN env var.
            **kwargs: Additional configuration parameters
        """
        self._token = token or os.getenv("TUSHARE_TOKEN", "")
        super().__init__(DataSource.AKSHARE, api_key=self._token, **kwargs)

        if ts is None:
            raise ImportError("tushare library required. Install: pip install tushare")

    def _initialize(self) -> None:
        """Initialize Tushare Pro API connection."""
        if not self._token:
            self.logger.warning("No TUSHARE_TOKEN provided, adapter may fail")
            self.pro = None
            return

        ts.set_token(self._token)
        self.pro = ts.pro_api()
        self.timeout = self.config.get("timeout", 10)

        self.exchange_mapping = {
            Exchange.SSE: "SH",
            Exchange.SZSE: "SZ",
            Exchange.BSE: "BJ",
        }

        self.field_mapping = {
            "ts_code": "symbol",
            "trade_date": "date",
            "open": "open",
            "high": "high",
            "low": "low",
            "close": "close",
            "vol": "volume",
            "amount": "amount",
            "pct_chg": "change_pct",
            "pre_close": "prev_close",
        }

        self.logger.info("Tushare adapter initialized")

    def get_capabilities(self) -> List[AdapterCapability]:
        """Return supported exchanges and asset types."""
        return [
            AdapterCapability(
                asset_type=AssetType.STOCK,
                exchanges={Exchange.SSE, Exchange.SZSE, Exchange.BSE},
            ),
            AdapterCapability(
                asset_type=AssetType.INDEX,
                exchanges={Exchange.SSE, Exchange.SZSE},
            ),
            AdapterCapability(
                asset_type=AssetType.ETF,
                exchanges={Exchange.SSE, Exchange.SZSE},
            ),
        ]

    def convert_to_source_ticker(self, internal_ticker: str) -> str:
        """Convert internal ticker (SSE:600519) to Tushare format (600519.SH)."""
        if ":" not in internal_ticker:
            return internal_ticker

        exchange_str, symbol = internal_ticker.split(":", 1)
        try:
            exchange = Exchange(exchange_str)
            suffix = self.exchange_mapping.get(exchange, "SH")
            return f"{symbol}.{suffix}"
        except ValueError:
            return internal_ticker

    def convert_to_internal_ticker(
        self, source_ticker: str, default_exchange: Optional[str] = None
    ) -> str:
        """Convert Tushare ticker (600519.SH) to internal format (SSE:600519)."""
        if "." not in source_ticker:
            if default_exchange:
                return f"{default_exchange}:{source_ticker}"
            return source_ticker

        symbol, suffix = source_ticker.rsplit(".", 1)
        exchange_map = {"SH": Exchange.SSE, "SZ": Exchange.SZSE, "BJ": Exchange.BSE}
        exchange = exchange_map.get(suffix.upper(), Exchange.SSE)
        return f"{exchange.value}:{symbol}"

    def search_assets(self, query: AssetSearchQuery) -> List[AssetSearchResult]:
        """Search for A-share stocks by name or code."""
        if not self.pro:
            return []

        try:
            df = self.pro.stock_basic(
                exchange="",
                list_status="L",
                fields="ts_code,symbol,name,area,industry,market",
            )
            if df is None or df.empty:
                return []

            q = query.query.upper()
            mask = df["symbol"].str.contains(q, na=False) | df["name"].str.contains(
                q, na=False
            )
            filtered = df[mask].head(query.limit)

            results = []
            for _, row in filtered.iterrows():
                ticker = self.convert_to_internal_ticker(row["ts_code"])
                exchange_str = ticker.split(":")[0] if ":" in ticker else "SSE"
                results.append(
                    AssetSearchResult(
                        ticker=ticker,
                        asset_type=AssetType.STOCK,
                        names={"zh-Hans": row["name"], "en-US": row["name"]},
                        exchange=exchange_str,
                        country="CN",
                        currency="CNY",
                    )
                )
            return results
        except Exception as e:
            self.logger.error(f"Search failed: {e}")
            return []

    def get_asset_info(self, ticker: str) -> Optional[Asset]:
        """Get detailed stock information."""
        if not self.pro:
            return None

        try:
            ts_code = self.convert_to_source_ticker(ticker)
            df = self.pro.stock_basic(
                ts_code=ts_code,
                fields="ts_code,symbol,name,area,industry,market,list_date,fullname",
            )
            if df is None or df.empty:
                return None

            row = df.iloc[0]
            exchange_str = ticker.split(":")[0] if ":" in ticker else "SSE"

            names = LocalizedName()
            names.set_name("zh-Hans", row.get("name", ""))
            names.set_name("en-US", row.get("name", ""))

            market_info = MarketInfo(
                exchange=exchange_str,
                country="CN",
                currency="CNY",
                timezone="Asia/Shanghai",
                market_status=MarketStatus.UNKNOWN,
            )

            asset = Asset(
                ticker=ticker,
                asset_type=AssetType.STOCK,
                names=names,
                market_info=market_info,
            )
            asset.add_property("industry", row.get("industry"))
            asset.add_property("area", row.get("area"))
            asset.add_property("list_date", row.get("list_date"))

            return asset
        except Exception as e:
            self.logger.error(f"Get asset info failed for {ticker}: {e}")
            return None

    def get_real_time_price(self, ticker: str) -> Optional[AssetPrice]:
        """Get latest price data (uses most recent daily close)."""
        if not self.pro:
            return None

        try:
            ts_code = self.convert_to_source_ticker(ticker)
            end_date = datetime.now().strftime("%Y%m%d")
            start_date = (datetime.now() - timedelta(days=10)).strftime("%Y%m%d")

            df = self.pro.daily(
                ts_code=ts_code,
                start_date=start_date,
                end_date=end_date,
            )
            if df is None or df.empty:
                return None

            row = df.iloc[0]
            return AssetPrice(
                ticker=ticker,
                price=Decimal(str(row["close"])),
                currency="CNY",
                timestamp=datetime.strptime(str(row["trade_date"]), "%Y%m%d"),
                open_price=Decimal(str(row["open"])),
                high_price=Decimal(str(row["high"])),
                low_price=Decimal(str(row["low"])),
                close_price=Decimal(str(row["close"])),
                volume=Decimal(str(row["vol"])) if row.get("vol") else None,
                change_percent=Decimal(str(row["pct_chg"]))
                if row.get("pct_chg")
                else None,
                source=DataSource.AKSHARE,
            )
        except Exception as e:
            self.logger.error(f"Get real-time price failed for {ticker}: {e}")
            return None

    def get_historical_prices(
        self,
        ticker: str,
        start_date: datetime,
        end_date: datetime,
        interval: str = "1d",
    ) -> List[AssetPrice]:
        """Get historical OHLCV data."""
        if not self.pro:
            return []

        try:
            ts_code = self.convert_to_source_ticker(ticker)
            start_str = start_date.strftime("%Y%m%d")
            end_str = end_date.strftime("%Y%m%d")

            if interval in ("1d", "d", "daily"):
                df = self.pro.daily(
                    ts_code=ts_code, start_date=start_str, end_date=end_str
                )
            elif interval in ("1w", "w", "weekly"):
                df = self.pro.weekly(
                    ts_code=ts_code, start_date=start_str, end_date=end_str
                )
            elif interval in ("1mo", "mo", "monthly"):
                df = self.pro.monthly(
                    ts_code=ts_code, start_date=start_str, end_date=end_str
                )
            else:
                df = self.pro.daily(
                    ts_code=ts_code, start_date=start_str, end_date=end_str
                )

            if df is None or df.empty:
                return []

            prices = []
            for _, row in df.iterrows():
                prices.append(
                    AssetPrice(
                        ticker=ticker,
                        price=Decimal(str(row["close"])),
                        currency="CNY",
                        timestamp=datetime.strptime(str(row["trade_date"]), "%Y%m%d"),
                        open_price=Decimal(str(row["open"])),
                        high_price=Decimal(str(row["high"])),
                        low_price=Decimal(str(row["low"])),
                        close_price=Decimal(str(row["close"])),
                        volume=Decimal(str(row["vol"])) if row.get("vol") else None,
                        change_percent=Decimal(str(row["pct_chg"]))
                        if row.get("pct_chg")
                        else None,
                        source=DataSource.AKSHARE,
                    )
                )
            return sorted(prices, key=lambda p: p.timestamp)
        except Exception as e:
            self.logger.error(f"Get historical prices failed for {ticker}: {e}")
            return []

    def get_trade_calendar(
        self, start_date: str, end_date: str, exchange: str = "SSE"
    ) -> List[str]:
        """Get trading calendar dates."""
        if not self.pro:
            return []

        try:
            df = self.pro.trade_cal(
                exchange=exchange,
                start_date=start_date,
                end_date=end_date,
                is_open="1",
            )
            if df is None or df.empty:
                return []
            return df["cal_date"].tolist()
        except Exception as e:
            self.logger.error(f"Get trade calendar failed: {e}")
            return []