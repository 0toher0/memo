"""시세 — Yahoo Finance 차트 API(비공식, 키 불필요). 유가증권 .KS / 코스닥 .KQ."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests
import streamlit as st

KST = timezone(timedelta(hours=9))
# 봉 종류 → (Yahoo interval, 받아올 기간)
BARS = {"일봉": ("1d", "2y"), "주봉": ("1wk", "5y"), "월봉": ("1mo", "10y")}


def _symbol(stock_code: str, corp_cls: str) -> str:
    return f"{stock_code}.{'KQ' if corp_cls == 'K' else 'KS'}"


def _chart(stock_code: str, corp_cls: str, interval: str, rng: str) -> Optional[Dict[str, Any]]:
    first = _symbol(stock_code, corp_cls)
    other = f"{stock_code}.{'KS' if first.endswith('KQ') else 'KQ'}"
    for sym in (first, other):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                             params={"interval": interval, "range": rng}, headers={"User-Agent": "Mozilla/5.0"},
                             timeout=10)
            res = (r.json().get("chart") or {}).get("result") or []
        except Exception:
            continue
        if res and (res[0].get("meta") or {}).get("regularMarketPrice"):
            return {"symbol": sym, **res[0]}
    return None


@st.cache_data(ttl=300, show_spinner=False)
def quote(stock_code: str, corp_cls: str = "Y") -> Optional[Dict[str, Any]]:
    res = _chart(stock_code, corp_cls, "1d", "5d")
    if not res:
        return None
    meta = res.get("meta") or {}
    closes = [c for c in ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or [] if c is not None]
    prev = closes[-2] if len(closes) > 1 else meta.get("chartPreviousClose")
    return {"symbol": res["symbol"], "price": float(meta["regularMarketPrice"]), "prev": float(prev) if prev else None,
            "time": meta.get("regularMarketTime")}


@st.cache_data(ttl=1800, show_spinner=False)
def ohlc(stock_code: str, corp_cls: str = "Y", bar: str = "일봉") -> Optional[Dict[str, List]]:
    """봉 데이터 — {"date","open","high","low","close","volume"} 리스트. 실패 시 None."""
    interval, rng = BARS[bar]
    res = _chart(stock_code, corp_cls, interval, rng)
    if not res:
        return None
    q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    keys = ("open", "high", "low", "close")
    out: Dict[str, List] = {k: [] for k in ("date",) + keys + ("volume",)}
    for i, t in enumerate(res.get("timestamp") or []):
        vals = [(q.get(k) or [])[i] if i < len(q.get(k) or []) else None for k in keys]
        if any(v is None for v in vals):
            continue
        d = datetime.fromtimestamp(t, KST).strftime("%Y-%m-%d")
        if out["date"] and out["date"][-1] == d:  # 진행 중인 봉이 겹쳐 오는 경우 — 뒤의 것을 쓴다
            for k in out:
                out[k].pop()
        out["date"].append(d)
        for k, v in zip(keys, vals):
            out[k].append(float(v))
        vol = q.get("volume") or []
        out["volume"].append(float(vol[i] or 0) if i < len(vol) else 0.0)
    return out if len(out["date"]) >= 2 else None


def history(stock_code: str, corp_cls: str = "Y") -> Optional[Dict[str, Any]]:
    """일봉 종가만 — {"dates", "close"}."""
    d = ohlc(stock_code, corp_cls, "일봉")
    return {"dates": d["date"], "close": d["close"]} if d else None
