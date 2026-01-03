from dataclasses import dataclass, field
from datetime import datetime, time, date
from typing import Dict, List, Optional, Tuple
from enum import Enum

import pytz

from valuecell.agents.common.trading.models import (
    FeatureVector,
    TradeInstruction,
    TradeSide,
    TxResult,
    TxStatus,
)
from valuecell.agents.common.trading.execution.paper_trading import PaperExecutionGateway
from valuecell.agents.common.trading.utils import extract_price_map


class OrderRejectReason(str, Enum):
    T1_RESTRICTION = "T+1 restriction: shares bought today cannot be sold"
    PRICE_LIMIT_EXCEEDED = "Order price exceeds price limit"
    INVALID_LOT_SIZE = "Quantity must be multiple of 100 shares"
    OUTSIDE_TRADING_HOURS = "Order placed outside trading hours"
    INSUFFICIENT_SELLABLE = "Insufficient sellable shares"


@dataclass
class TodayBuyRecord:
    symbol: str
    quantity: float
    buy_date: date


class PriceLimitChecker:
    @staticmethod
    def get_limit_percent(symbol: str) -> float:
        code = symbol.split(":")[-1] if ":" in symbol else symbol
        if code.startswith("ST") or code.startswith("*ST"):
            return 0.05
        if code.startswith("688") or code.startswith("300"):
            return 0.20
        return 0.10

    @staticmethod
    def get_price_limits(symbol: str, prev_close: float) -> Tuple[float, float]:
        limit_pct = PriceLimitChecker.get_limit_percent(symbol)
        lower = round(prev_close * (1 - limit_pct), 2)
        upper = round(prev_close * (1 + limit_pct), 2)
        return (lower, upper)

    @staticmethod
    def validate_price(symbol: str, order_price: float, prev_close: float) -> bool:
        lower, upper = PriceLimitChecker.get_price_limits(symbol, prev_close)
        return lower <= order_price <= upper


class LotSizeValidator:
    STANDARD_LOT = 100

    @staticmethod
    def validate(quantity: float) -> bool:
        return quantity >= 100 and quantity % 100 == 0

    @staticmethod
    def round_down(quantity: float) -> int:
        return (int(quantity) // 100) * 100


class ChinaTradingHours:
    TZ = pytz.timezone("Asia/Shanghai")
    MORNING_OPEN = time(9, 30)
    MORNING_CLOSE = time(11, 30)
    AFTERNOON_OPEN = time(13, 0)
    AFTERNOON_CLOSE = time(15, 0)

    @classmethod
    def is_trading_time(cls, dt: Optional[datetime] = None) -> bool:
        if dt is None:
            dt = datetime.now(cls.TZ)
        elif dt.tzinfo is None:
            dt = cls.TZ.localize(dt)

        t = dt.time()
        morning = cls.MORNING_OPEN <= t <= cls.MORNING_CLOSE
        afternoon = cls.AFTERNOON_OPEN <= t <= cls.AFTERNOON_CLOSE
        return morning or afternoon

    @classmethod
    def is_weekday(cls, dt: Optional[datetime] = None) -> bool:
        if dt is None:
            dt = datetime.now(cls.TZ)
        return dt.weekday() < 5


class ChinaPaperExecutionGateway(PaperExecutionGateway):
    def __init__(
        self,
        fee_bps: float = 10.0,
        enable_t1: bool = True,
        enable_price_limit: bool = True,
        enable_lot_size: bool = True,
        enable_trading_hours: bool = False,
    ):
        super().__init__(fee_bps=fee_bps)
        self.enable_t1 = enable_t1
        self.enable_price_limit = enable_price_limit
        self.enable_lot_size = enable_lot_size
        self.enable_trading_hours = enable_trading_hours

        self._today_buys: Dict[str, float] = {}
        self._positions: Dict[str, float] = {}
        self._last_trading_date: Optional[date] = None
        self._prev_closes: Dict[str, float] = {}

    def set_prev_close(self, symbol: str, price: float) -> None:
        self._prev_closes[symbol] = price

    def get_position(self, symbol: str) -> float:
        return self._positions.get(symbol, 0.0)

    def get_sellable_quantity(self, symbol: str) -> float:
        total = self.get_position(symbol)
        today_bought = self._today_buys.get(symbol, 0.0)
        return max(0.0, total - today_bought)

    def _check_new_trading_day(self) -> None:
        today = date.today()
        if self._last_trading_date != today:
            self._today_buys.clear()
            self._last_trading_date = today

    def _validate_order(
        self, inst: TradeInstruction, price_map: Dict[str, float]
    ) -> Optional[str]:
        symbol = inst.instrument.symbol
        self._check_new_trading_day()

        if self.enable_trading_hours and not ChinaTradingHours.is_trading_time():
            return OrderRejectReason.OUTSIDE_TRADING_HOURS.value

        if self.enable_lot_size and not LotSizeValidator.validate(inst.quantity):
            return OrderRejectReason.INVALID_LOT_SIZE.value

        if inst.side == TradeSide.SELL and self.enable_t1:
            sellable = self.get_sellable_quantity(symbol)
            if inst.quantity > sellable:
                return OrderRejectReason.T1_RESTRICTION.value

        if self.enable_price_limit:
            prev_close = self._prev_closes.get(symbol) or price_map.get(symbol)
            if prev_close and inst.limit_price:
                if not PriceLimitChecker.validate_price(symbol, inst.limit_price, prev_close):
                    return OrderRejectReason.PRICE_LIMIT_EXCEEDED.value

        return None

    async def execute(
        self,
        instructions: List[TradeInstruction],
        market_features: Optional[List[FeatureVector]] = None,
    ) -> List[TxResult]:
        results: List[TxResult] = []
        price_map = extract_price_map(market_features or [])

        for inst in instructions:
            reject_reason = self._validate_order(inst, price_map)

            if reject_reason:
                results.append(
                    TxResult(
                        instruction_id=inst.instruction_id,
                        instrument=inst.instrument,
                        side=inst.side,
                        requested_qty=float(inst.quantity),
                        filled_qty=0.0,
                        status=TxStatus.REJECTED,
                        reason=reject_reason,
                        meta=inst.meta,
                    )
                )
                continue

            parent_results = await super().execute([inst], market_features)
            if parent_results:
                result = parent_results[0]
                if result.status == TxStatus.FILLED:
                    symbol = inst.instrument.symbol
                    if inst.side == TradeSide.BUY:
                        self._positions[symbol] = self.get_position(symbol) + result.filled_qty
                        self._today_buys[symbol] = self._today_buys.get(symbol, 0.0) + result.filled_qty
                    else:
                        self._positions[symbol] = self.get_position(symbol) - result.filled_qty
                results.append(result)

        return results

    def reset_day(self) -> None:
        self._today_buys.clear()
        self._last_trading_date = date.today()

    def reset_all(self) -> None:
        self._today_buys.clear()
        self._positions.clear()
        self._prev_closes.clear()
        self._last_trading_date = None
        self.executed.clear()