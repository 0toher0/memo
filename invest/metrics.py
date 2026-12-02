"""연간 재무 → 파생 지표 (stock-analyzer valuation.ts derive 와 같은 정의)."""
from __future__ import annotations

import math
from typing import Any, Dict, List

NaN = float("nan")


def ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not math.isnan(v) and not math.isinf(v)


def _div(a: float, b: float) -> float:
    return a / b if ok(a) and ok(b) and b != 0 else NaN


def derive(y: Dict[str, Any], shares: float) -> Dict[str, float]:
    ni = y["netIncomeOwners"] if ok(y.get("netIncomeOwners")) else y.get("netIncome", NaN)
    eq = y["equityOwners"] if ok(y.get("equityOwners")) else y.get("equity", NaN)
    capex = (y.get("capexPPE") if ok(y.get("capexPPE")) else 0) + (y.get("capexIntangible") if ok(y.get("capexIntangible")) else 0)
    fcf = y["cfo"] - capex if ok(y.get("cfo")) else NaN
    return {
        "ni": ni, "eq": eq, "fcf": fcf,
        "eps": _div(ni, shares), "bps": _div(eq, shares),
        "roe": _div(ni, eq),
        "opMargin": _div(y.get("operatingIncome", NaN), y.get("revenue", NaN)),
        "debtRatio": _div(y.get("totalLiabilities", NaN), y.get("equity", NaN)),  # 부채비율(부채/자본) — 국내 관행
        "currentRatio": _div(y.get("currentAssets", NaN), y.get("currentLiabilities", NaN)),
        "netDebt": (y.get("totalDebt", NaN) - y.get("cash", NaN)) if ok(y.get("cash")) else NaN,
    }


def card(years: List[Dict[str, Any]], shares: float, price: float) -> Dict[str, float]:
    """최신 연도 기준 핵심 지표 카드."""
    if not years:
        return {}
    d = derive(years[-1], shares)
    out = dict(d)
    out["per"] = _div(price, d["eps"]) if ok(d["eps"]) and d["eps"] > 0 else NaN
    out["pbr"] = _div(price, d["bps"])
    out["mcap"] = price * shares if ok(price) and ok(shares) else NaN
    # 최근 3년 평균 ROE (일회성 흔들림 완화)
    rs = [derive(y, shares)["roe"] for y in years[-3:]]
    rs = [r for r in rs if ok(r)]
    out["roe3"] = sum(rs) / len(rs) if rs else NaN
    return out
