"""캔들 차트(Altair) — 국내 관행: 상승 빨강, 하락 파랑. 이동평균·거래량·급등락 표시."""
from __future__ import annotations

import bisect
from typing import Any, Dict, List, Optional

import altair as alt
import pandas as pd

UP, DOWN = "#e5383b", "#1e6fd9"
MA = {"일봉": (20, 60), "주봉": (13, 26), "월봉": (12, 24)}
SHOW = {"일봉": 130, "주봉": 104, "월봉": 120}  # 기본 화면 봉 개수 ≈ 6개월 / 2년 / 10년


def candle(o: Dict[str, List], bar: str, *, height: int = 220, events: Optional[List[Dict[str, Any]]] = None,
           lines: Optional[Dict[str, float]] = None, volume: bool = True, n: Optional[int] = None):
    n = n or SHOW[bar]
    df = pd.DataFrame(o)
    for w in MA[bar]:
        df[f"MA{w}"] = df["close"].rolling(w).mean()
    df["chg"] = df["close"].pct_change() * 100
    df = df.tail(n).reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"])
    df["up"] = df["close"] >= df["open"]

    x = alt.X("date:T", title=None, axis=alt.Axis(format="%y/%m" if bar != "일봉" else "%m/%d", labelAngle=0,
                                                   tickCount=6, grid=False))
    color = alt.condition("datum.up", alt.value(UP), alt.value(DOWN))
    tip = [alt.Tooltip("date:T", title="날짜", format="%Y-%m-%d"), alt.Tooltip("open:Q", title="시가", format=",.0f"),
           alt.Tooltip("high:Q", title="고가", format=",.0f"), alt.Tooltip("low:Q", title="저가", format=",.0f"),
           alt.Tooltip("close:Q", title="종가", format=",.0f"), alt.Tooltip("chg:Q", title="등락(%)", format="+.2f"),
           alt.Tooltip("volume:Q", title="거래량", format=",.0f")]
    base = alt.Chart(df).encode(x=x)
    lo, hi = float(df["low"].min()), float(df["high"].max())
    pad = (hi - lo) or hi * 0.1
    # 아래 30%는 거래량 자리로 비워 둔다
    dom = [max(0.0, lo - pad * (0.45 if volume else 0.1)), hi + pad * 0.12]
    y = alt.Y("low:Q", title=None, scale=alt.Scale(domain=dom, zero=False, nice=False),
              axis=alt.Axis(format=",.0f", grid=True, gridOpacity=0.35, orient="right"))
    body_w = max(1.5, min(9.0, 520 / max(len(df), 1)))
    layers = [
        base.mark_rule(strokeWidth=1).encode(y=y, y2="high:Q", color=color, tooltip=tip),
        base.mark_bar(size=body_w).encode(y="open:Q", y2="close:Q", color=color, tooltip=tip),
    ]
    ma_colors = ["#f4a259", "#7b61ff"]
    for w, c in zip(MA[bar], ma_colors):
        layers.append(base.mark_line(color=c, strokeWidth=1.3, opacity=0.9).encode(
            y=f"MA{w}:Q", tooltip=[alt.Tooltip(f"MA{w}:Q", title=f"{w}{bar[0]} 이동평균", format=",.0f")]))

    for label, (v, c) in (lines or {}).items():
        if v and dom[0] <= v <= dom[1]:
            rule = pd.DataFrame({"y": [v], "t": [f"{label} {v:,.0f}원"]})
            layers.append(alt.Chart(rule).mark_rule(color=c, strokeDash=[5, 4], strokeWidth=1.2).encode(
                y="y:Q", tooltip=[alt.Tooltip("t:N", title="")]))

    if events:
        dates = [d.strftime("%Y-%m-%d") for d in df["date"]]
        rows = []
        for e in events:
            k = bisect.bisect_right(dates, e["date"]) - 1  # 이벤트 날이 들어 있는 봉
            if k < 0 or (k == 0 and e["date"] < dates[0]):
                continue
            up = e["ret"] > 0
            link = (e["disc"][0]["url"] if e["disc"] else e["news"][0]["link"] if e["news"] else e["more"])
            why = (e["disc"][0]["title"] if e["disc"] else e["news"][0]["title"] if e["news"] else "관련 공시·뉴스 검색")
            rows.append({"date": df["date"][k], "y": df["high"][k] + pad * 0.06 if up else df["low"][k] - pad * 0.06,
                         "shape": "triangle-up" if up else "triangle-down", "c": UP if up else DOWN,
                         "label": f"{e['date']}  {e['ret'] * 100:+.1f}%", "why": why, "url": link})
        if rows:
            ev = pd.DataFrame(rows)
            layers.append(alt.Chart(ev).mark_point(filled=True, size=110, opacity=0.95, stroke="white",
                                                   strokeWidth=1).encode(
                x="date:T", y="y:Q", shape=alt.Shape("shape:N", scale=None), color=alt.Color("c:N", scale=None),
                href="url:N", tooltip=[alt.Tooltip("label:N", title="급등락"), alt.Tooltip("why:N", title="관련"),
                                       alt.Tooltip("url:N", title="클릭하면 열림")]))

    price = alt.layer(*layers)
    if volume:
        # 거래량은 같은 그림 아래쪽 1/4에 — 한 장짜리 차트라 화면 폭에 맞게 늘고 준다
        vmax = float(df["volume"].max() or 1)
        vol = base.mark_bar(size=body_w, opacity=0.35).encode(
            y=alt.Y("volume:Q", title=None, axis=None, scale=alt.Scale(domain=[0, vmax * 4])), color=color,
            tooltip=tip)
        price = alt.layer(vol, price).resolve_scale(y="independent")
    return price.properties(height=height).configure_view(strokeWidth=0)
