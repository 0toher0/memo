"""급등·급락일 찾기 + 그 무렵 공시·뉴스 붙이기."""
from __future__ import annotations

import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Dict, List

from invest import news

KEY_DISCLOSURE = ("잠정", "실적", "손익구조", "유상증자", "무상증자", "감자", "자기주식", "배당", "공급계약", "합병", "분할",
                  "최대주주", "영업양수", "영업양도", "전환사채", "신주인수권", "교환사채", "사업보고서", "분기보고서",
                  "반기보고서", "감사보고서", "투자판단", "소송", "횡령", "배임", "거래정지", "상장폐지", "관리종목",
                  "시설투자", "타법인주식", "공개매수", "기업가치")


def is_key(title: str) -> bool:
    return any(k in title for k in KEY_DISCLOSURE)


def dart_url(rcept_no: str) -> str:
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"


def threshold(close: List[float]) -> float:
    """급등락 기준 — 이 종목 평소 하루 변동폭(표준편차)의 2.5배, 최소 5%."""
    rets = [close[i] / close[i - 1] - 1 for i in range(1, len(close))]
    sd = statistics.pstdev(rets) if len(rets) > 20 else 0.0
    return max(0.05, 2.5 * sd)


def find(daily: Dict[str, List], name: str, disclosures: List[Dict[str, str]], days: int = 365,
         top: int = 8) -> Dict[str, Any]:
    """최근 days일 일봉에서 급등·급락 상위 top개. 각 이벤트에 전 거래일~당일 공시, 전 거래일~이틀 뒤 뉴스."""
    dates, close = daily["date"], daily["close"]
    since = (date.today() - timedelta(days=days)).isoformat()
    start = max(1, next((i for i, d in enumerate(dates) if d >= since), len(dates)))
    thr = threshold(close[max(0, start - 250):])
    cands = [(close[i] / close[i - 1] - 1, i) for i in range(start, len(dates))]
    cands = [c for c in cands if abs(c[0]) >= thr]
    cands = sorted(sorted(cands, key=lambda c: -abs(c[0]))[:top], key=lambda c: c[1])

    def one(ret_i):
        ret, i = ret_i
        d, p = dates[i], dates[i - 1]
        d_ = date.fromisoformat(d)
        disc = [x for x in disclosures if p.replace("-", "") <= x.get("rcept_dt", "") <= d.replace("-", "")]
        disc.sort(key=lambda x: (not is_key(x.get("report_nm", "")), x.get("rcept_dt", "")))
        end = (d_ + timedelta(days=3)).isoformat()  # 당일 장 마감 뒤 '왜 올랐나' 기사까지
        return {
            "date": d, "ret": ret, "close": close[i],
            "disc": [{"title": x.get("report_nm", "").strip(), "url": dart_url(x.get("rcept_no", "")),
                      "at": x.get("rcept_dt", ""), "key": is_key(x.get("report_nm", ""))} for x in disc[:4]],
            "news": news.around(name, p, end, 4),
            "more": news.search_url(name, p, end),
        }

    with ThreadPoolExecutor(max_workers=6) as ex:
        evs = list(ex.map(one, cands))
    return {"threshold": thr, "events": evs}
