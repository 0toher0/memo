"""
OpenDART 래퍼 — 상장사 검색, 회사 개요, 연간 재무(최대 6년), 유통주식수.

stock-analyzer(src/lib/dart.ts)의 계정 찾기 규칙을 그대로 옮겼다.
키는 Secrets/환경변수 DART_API_KEY. 오류 메시지에 키가 든 주소가 새지 않게 감싼다.
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from datetime import date
from typing import Any, Dict, List
from xml.etree import ElementTree as ET

import requests
import streamlit as st

from .config import secret

BASE = "https://opendart.fss.or.kr/api"
NaN = float("nan")


class DartError(Exception):
    pass


def has_key() -> bool:
    return bool(secret("DART_API_KEY"))


def _key() -> str:
    k = secret("DART_API_KEY")
    if not k:
        raise DartError("DART_API_KEY 가 설정되지 않았습니다 (앱 Settings → Secrets).")
    return k


def _http(endpoint: str, params: Dict[str, str]) -> requests.Response:
    try:
        r = requests.get(f"{BASE}/{endpoint}", params={"crtfc_key": _key(), **params}, timeout=30)
    except requests.RequestException:
        raise DartError(f"DART 서버에 연결하지 못했습니다 ({endpoint}).") from None
    if r.status_code != 200:
        raise DartError(f"DART {endpoint}: HTTP {r.status_code}")
    return r


def _json(endpoint: str, **params: str) -> Dict[str, Any]:
    j = _http(f"{endpoint}.json", params).json()
    # 000 정상, 013 데이터 없음 — 나머지는 오류
    if j.get("status") not in ("000", "013"):
        raise DartError(f"DART {endpoint}: {j.get('status')} {j.get('message')}")
    return j


# 흔히 부르는 이름 → DART 정식 회사명
ALIASES = {
    "현대차": "현대자동차", "삼전": "삼성전자", "하이닉스": "SK하이닉스", "엘지전자": "LG전자", "엘지화학": "LG화학",
    "네이버": "NAVER", "포스코": "POSCO홀딩스", "삼바": "삼성바이오로직스",
}


@st.cache_data(ttl=86400, show_spinner="DART 상장사 목록을 받는 중…")
def listed_corps() -> List[Dict[str, str]]:
    r = _http("corpCode.xml", {})
    try:
        z = zipfile.ZipFile(io.BytesIO(r.content))
    except zipfile.BadZipFile:
        raise DartError("DART 고유번호 목록을 받지 못했습니다 (키를 확인하세요).") from None
    root = ET.fromstring(z.read(z.namelist()[0]))
    out = []
    for el in root.iter("list"):
        code = (el.findtext("stock_code") or "").strip()
        if len(code) == 6:
            out.append({"corp_code": el.findtext("corp_code") or "", "corp_name": (el.findtext("corp_name") or "").strip(),
                        "stock_code": code})
    return out


def search(q: str, limit: int = 20) -> List[Dict[str, str]]:
    q = (q or "").strip()
    if not q:
        return []
    q = ALIASES.get(q, q)
    corps = listed_corps()
    if re.fullmatch(r"\d{6}", q):
        return [c for c in corps if c["stock_code"] == q]
    ql = q.lower().replace(" ", "")
    exact, starts, contains = [], [], []
    for c in corps:
        n = c["corp_name"].lower().replace(" ", "")
        if n == ql:
            exact.append(c)
        elif n.startswith(ql):
            starts.append(c)
        elif ql in n:
            contains.append(c)
    return (exact + sorted(starts, key=lambda c: len(c["corp_name"])) + contains)[:limit]


@st.cache_data(ttl=86400, show_spinner=False)
def company(corp_code: str) -> Dict[str, Any]:
    return _json("company", corp_code=corp_code)


# ── 연간 재무 ──
ACCOUNTS: Dict[str, Dict[str, Any]] = {
    "revenue": {"sj": ["IS", "CIS"], "ids": ["ifrs-full_Revenue", "ifrs-full_RevenueFromContractsWithCustomers"],
                "names": r"^(매출액|수익\(매출액\)|영업수익|매출)$"},
    "grossProfit": {"sj": ["IS", "CIS"], "ids": ["ifrs-full_GrossProfit"], "names": r"^매출총이익"},
    "operatingIncome": {"sj": ["IS", "CIS"], "ids": ["dart_OperatingIncomeLoss"], "names": r"^영업이익"},
    "netIncome": {"sj": ["IS", "CIS"], "ids": ["ifrs-full_ProfitLoss"], "names": r"^(당기순이익|연결당기순이익)"},
    "netIncomeOwners": {"sj": ["IS", "CIS"], "ids": ["ifrs-full_ProfitLossAttributableToOwnersOfParent"],
                        "names": r"지배기업.*소유주"},
    "totalAssets": {"sj": ["BS"], "ids": ["ifrs-full_Assets"], "names": r"^자산총계$"},
    "currentAssets": {"sj": ["BS"], "ids": ["ifrs-full_CurrentAssets"], "names": r"^유동자산$"},
    "cash": {"sj": ["BS"], "ids": ["ifrs-full_CashAndCashEquivalents"], "names": r"^현금및현금성자산$"},
    "totalLiabilities": {"sj": ["BS"], "ids": ["ifrs-full_Liabilities"], "names": r"^부채총계$"},
    "currentLiabilities": {"sj": ["BS"], "ids": ["ifrs-full_CurrentLiabilities"], "names": r"^유동부채$"},
    "equity": {"sj": ["BS"], "ids": ["ifrs-full_Equity"], "names": r"^자본총계$"},
    "equityOwners": {"sj": ["BS"], "ids": ["ifrs-full_EquityAttributableToOwnersOfParent"], "names": r"지배기업.*소유주"},
    "cfo": {"sj": ["CF"], "ids": ["ifrs-full_CashFlowsFromUsedInOperatingActivities"], "names": r"^영업활동.*현금흐름"},
    "capexPPE": {"sj": ["CF"], "ids": ["ifrs-full_PurchaseOfPropertyPlantAndEquipment"], "names": r"^유형자산의\s*취득"},
    "capexIntangible": {"sj": ["CF"], "ids": ["ifrs-full_PurchaseOfIntangibleAssets"], "names": r"^무형자산의\s*취득"},
    "dividendsPaid": {"sj": ["CF"], "ids": ["ifrs-full_DividendsPaidClassifiedAsFinancingActivities", "ifrs-full_DividendsPaid"],
                      "names": r"배당금.*지급"},
}
DEBT_IDS = {
    "ifrs-full_ShorttermBorrowings", "dart_ShortTermBorrowings", "ifrs-full_LongtermBorrowings", "dart_LongTermBorrowingsGross",
    "dart_BondsIssued", "ifrs-full_BondsIssued", "ifrs-full_CurrentPortionOfLongtermBorrowings",
    "dart_CurrentPortionOfLongTermBorrowings", "dart_CurrentPortionOfBonds", "ifrs-full_LeaseLiabilities",
    "ifrs-full_CurrentLeaseLiabilities", "ifrs-full_NoncurrentLeaseLiabilities",
}
DEBT_NAMES = re.compile(r"^(단기차입금|장기차입금|사채|유동성장기부채|유동성장기차입금|유동성사채|리스부채|유동리스부채|비유동리스부채)$")


def _num(s: Any) -> float:
    try:
        return float(str(s).replace(",", "").strip())
    except Exception:
        return NaN


def _pick(rows: List[Dict[str, str]], field: str) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for k, d in ACCOUNTS.items():
        cand = [r for r in rows if r.get("sj_div") in d["sj"]]
        r = next((x for x in cand if x.get("account_id") in d["ids"]), None)
        if r is None:
            pat = re.compile(d["names"])
            r = next((x for x in cand if pat.search(re.sub(r"^[ⅠⅡⅢⅣⅤ\d.()]+", "",
                                                          re.sub(r"\s", "", x.get("account_nm", ""))))), None)
        out[k] = _num(r.get(field)) if r else NaN
    seen, debt = set(), 0.0
    for r in rows:
        if r.get("sj_div") != "BS":
            continue
        nm = re.sub(r"\s", "", r.get("account_nm", ""))
        if (r.get("account_id") in DEBT_IDS or DEBT_NAMES.match(nm)) and nm not in seen:
            seen.add(nm)
            v = _num(r.get(field))
            if not math.isnan(v):
                debt += v
    out["totalDebt"] = debt
    for k in ("capexPPE", "capexIntangible", "dividendsPaid"):
        out[k] = abs(out[k])
    return out


def _annual_rows(corp_code: str, year: int, fs_div: str) -> List[Dict[str, str]]:
    return _json("fnlttSinglAcntAll", corp_code=corp_code, bsns_year=str(year), reprt_code="11011",
                 fs_div=fs_div).get("list") or []


@st.cache_data(ttl=43200, show_spinner="DART 재무제표를 받는 중…")
def annual_financials(corp_code: str, prefer: str = "CFS") -> List[Dict[str, Any]]:
    """최근 연간 재무 최대 6년(사업보고서 1건 = 당기·전기·전전기). prefer: CFS 연결 / OFS 별도."""
    today = date.today()
    newest = today.year - 1 if today.month >= 4 else today.year - 2  # 사업보고서는 3월 말 제출
    order = ["CFS", "OFS"] if prefer == "CFS" else ["OFS", "CFS"]
    rows: List[Dict[str, str]] = []
    latest, fs_div = newest, prefer
    for y in (newest, newest - 1):
        for f in order:
            rows = _annual_rows(corp_code, y, f)
            if rows:
                latest, fs_div = y, f
                break
        if rows:
            break
    if not rows:
        return []
    older = _annual_rows(corp_code, latest - 3, fs_div)
    years: List[Dict[str, Any]] = []
    for src, y, field in ((older, latest - 5, "bfefrmtrm_amount"), (older, latest - 4, "frmtrm_amount"),
                          (older, latest - 3, "thstrm_amount"), (rows, latest - 2, "bfefrmtrm_amount"),
                          (rows, latest - 1, "frmtrm_amount"), (rows, latest, "thstrm_amount")):
        if not src:
            continue
        p = _pick(src, field)
        if not math.isnan(p["totalAssets"]):
            years.append({"year": y, "fsDiv": fs_div, **p})
    return years


@st.cache_data(ttl=86400, show_spinner=False)
def shares_outstanding(corp_code: str, year: int) -> float:
    """유통 보통주식수 — 최신 사업보고서 기준."""
    for y in (year, year - 1):
        lst = _json("stockTotqySttus", corp_code=corp_code, bsns_year=str(y), reprt_code="11011").get("list") or []
        common = next((r for r in lst if "보통" in (r.get("se") or "")), None) or \
            next((r for r in lst if "합계" in (r.get("se") or "")), None)
        if common:
            v = _num(common.get("distb_stock_co"))
            if not v or math.isnan(v):
                v = _num(common.get("istc_totqy")) - (_num(common.get("tlstk")) or 0)
            if v and not math.isnan(v) and v > 0:
                return v
    return NaN


@st.cache_data(ttl=3600, show_spinner=False)
def disclosures(corp_code: str, days: int = 90) -> List[Dict[str, str]]:
    from datetime import timedelta

    end = date.today()
    begin = end - timedelta(days=days)
    out: List[Dict[str, str]] = []
    page = 1
    while page <= 10:  # 1년치 대형주도 수백 건 — 100건씩 최대 1,000건
        j = _json("list", corp_code=corp_code, bgn_de=begin.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                  page_no=str(page), page_count="100")
        out += j.get("list") or []
        if page >= int(j.get("total_page") or 1):
            break
        page += 1
    return out
