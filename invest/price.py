"""현재가 — Yahoo Finance 차트 API(비공식, 키 불필요). 유가증권 .KS / 코스닥 .KQ."""
from __future__ import annotations

from typing import Any, Dict, Optional

import requests
import streamlit as st


def _symbol(stock_code: str, corp_cls: str) -> str:
    return f"{stock_code}.{'KQ' if corp_cls == 'K' else 'KS'}"


@st.cache_data(ttl=300, show_spinner=False)
def quote(stock_code: str, corp_cls: str = "Y") -> Optional[Dict[str, Any]]:
    first = _symbol(stock_code, corp_cls)
    other = f"{stock_code}.{'KS' if first.endswith('KQ') else 'KQ'}"
    for sym in (first, other):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                             params={"interval": "1d", "range": "5d"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            res = (r.json().get("chart") or {}).get("result") or []
        except Exception:
            continue
        if not res:
            continue
        meta = res[0].get("meta") or {}
        closes = [c for c in ((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or [] if c is not None]
        price = meta.get("regularMarketPrice")
        if not price:
            continue
        prev = closes[-2] if len(closes) > 1 else meta.get("chartPreviousClose")
        return {"symbol": sym, "price": float(price), "prev": float(prev) if prev else None,
                "time": meta.get("regularMarketTime")}
    return None
