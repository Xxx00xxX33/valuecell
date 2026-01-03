"""Symbol converter for A-share market codes."""

from enum import Enum
from typing import Optional


class SymbolFormat(str, Enum):
    INTERNAL = "internal"  # SSE:600519
    TUSHARE = "tushare"    # 600519.SH
    AKSHARE = "akshare"    # sh600519
    BAOSTOCK = "baostock"  # sh.600519


class SymbolConverter:
    EXCHANGE_MAP = {
        "6": "SSE",   # Shanghai main board
        "688": "SSE", # STAR Market
        "0": "SZSE",  # Shenzhen main board
        "3": "SZSE",  # ChiNext
        "8": "BSE",   # Beijing
        "4": "BSE",   # Beijing
    }

    @staticmethod
    def detect_exchange(code: str) -> str:
        code = code.lstrip("0")
        if code.startswith("6"):
            return "SSE"
        elif code.startswith("688"):
            return "SSE"
        elif code.startswith("0") or code.startswith("3"):
            return "SZSE"
        elif code.startswith("8") or code.startswith("4"):
            return "BSE"
        return "SSE"

    @staticmethod
    def to_internal(symbol: str, exchange: Optional[str] = None) -> str:
        symbol = symbol.strip().upper()

        if ":" in symbol:
            return symbol

        # BaoStock format: sh.600519 (check before Tushare due to "." overlap)
        if "." in symbol and len(symbol) > 2 and symbol[:2].upper() in ("SH", "SZ", "BJ"):
            prefix, code = symbol.split(".", 1)
            ex_map = {"SH": "SSE", "SZ": "SZSE", "BJ": "BSE"}
            return f"{ex_map.get(prefix.upper(), 'SSE')}:{code}"

        # Tushare format: 600519.SH
        if "." in symbol:
            code, suffix = symbol.rsplit(".", 1)
            ex_map = {"SH": "SSE", "SZ": "SZSE", "BJ": "BSE"}
            return f"{ex_map.get(suffix, 'SSE')}:{code}"

        # AKShare format: sh600519
        if symbol.startswith(("SH", "SZ", "BJ")):
            prefix = symbol[:2]
            code = symbol[2:]
            ex_map = {"SH": "SSE", "SZ": "SZSE", "BJ": "BSE"}
            return f"{ex_map.get(prefix, 'SSE')}:{code}"

        # Pure code: detect exchange
        ex = exchange or SymbolConverter.detect_exchange(symbol)
        return f"{ex}:{symbol}"

    @staticmethod
    def to_tushare(symbol: str) -> str:
        internal = SymbolConverter.to_internal(symbol)
        exchange, code = internal.split(":", 1)
        suffix_map = {"SSE": "SH", "SZSE": "SZ", "BSE": "BJ"}
        return f"{code}.{suffix_map.get(exchange, 'SH')}"

    @staticmethod
    def to_akshare(symbol: str) -> str:
        internal = SymbolConverter.to_internal(symbol)
        exchange, code = internal.split(":", 1)
        prefix_map = {"SSE": "sh", "SZSE": "sz", "BSE": "bj"}
        return f"{prefix_map.get(exchange, 'sh')}{code}"

    @staticmethod
    def to_baostock(symbol: str) -> str:
        internal = SymbolConverter.to_internal(symbol)
        exchange, code = internal.split(":", 1)
        prefix_map = {"SSE": "sh", "SZSE": "sz", "BSE": "bj"}
        return f"{prefix_map.get(exchange, 'sh')}.{code}"

    @staticmethod
    def convert(symbol: str, target: SymbolFormat) -> str:
        converters = {
            SymbolFormat.INTERNAL: SymbolConverter.to_internal,
            SymbolFormat.TUSHARE: SymbolConverter.to_tushare,
            SymbolFormat.AKSHARE: SymbolConverter.to_akshare,
            SymbolFormat.BAOSTOCK: SymbolConverter.to_baostock,
        }
        return converters[target](symbol)