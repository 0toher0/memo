"""📒 종목 노트 — 종목마다 지표 카드 + 내 투자 논리 + 점검 기록 + 첨부."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any, Dict, List

import pandas as pd
import streamlit as st

import memo_attach
from invest import chart, dart, events, metrics, news, price, store
from invest.events import KEY_DISCLOSURE

NS = "note"
STATUSES = ["관심", "보유", "매도 완료", "제외"]
STATUS_ICON = {"관심": "👀", "보유": "💼", "매도 완료": "✅", "제외": "🚫"}
HOME = "__home__"  # 사이드바 첫 항목 — 관심종목 한눈에 보기
BAR_KINDS = ["일봉", "주봉", "월봉"]


def _lines(note: Dict[str, Any]) -> Dict[str, tuple]:
    return {"매수 검토가": (note.get("buy_below"), "#1a9e55"), "내 적정가": (note.get("my_fair"), "#8a5cd6")}


def _ret(close: List[float], n: int):
    return (close[-1] / close[-1 - n] - 1) * 100 if len(close) > n else None


def _won(v: float) -> str:
    if not metrics.ok(v):
        return "—"
    return f"{v:,.0f}원"


def _eok(v: float) -> str:
    """원 → 억원."""
    if not metrics.ok(v):
        return "—"
    return f"{v / 1e8:,.0f}억"


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%" if metrics.ok(v) else "—"


def _x(v: float) -> str:
    return f"{v:.1f}배" if metrics.ok(v) else "—"


def _today() -> str:
    return date.today().isoformat()


def _create(pick: Dict[str, str], notes: Dict[str, Any]) -> None:
    code = pick["stock_code"]
    if code not in notes:
        info: Dict[str, Any] = {}
        try:
            info = dart.company(pick["corp_code"])
        except dart.DartError:
            pass
        q0 = price.quote(code, info.get("corp_cls", "Y"))
        store.put(NS, code, {
            "name": pick["corp_name"], "corp_code": pick["corp_code"], "corp_cls": info.get("corp_cls", ""),
            "status": "관심", "created": _today(), "created_price": q0["price"] if q0 else None,
            "thesis": "", "sell_if": "", "my_fair": None, "buy_below": None, "review_date": None,
            "tags": "", "log": [],
        })
    st.session_state.note_code = code
    st.session_state.note_q = ""  # 검색칸 비우기 (콜백 안이라 가능)


# --------------------------------------------------------------------------- #
# 사이드바: 내 종목 + 새 종목 추가
# --------------------------------------------------------------------------- #
def _sidebar(notes: Dict[str, Any]) -> None:
    with st.sidebar:
        st.header("📒 내 종목")
        if notes:
            shown = st.multiselect("상태", STATUSES, default=["관심", "보유"], key="note_status_filter",
                                   label_visibility="collapsed", placeholder="상태 거르기")
            codes = [c for c, n in sorted(notes.items(), key=lambda kv: kv[1].get("name", ""))
                     if not shown or n.get("status", "관심") in shown]
            today = _today()
            if codes:
                opts = [HOME] + codes
                cur = st.session_state.get("note_code")
                if cur not in opts:
                    cur = HOME

                def label(c: str) -> str:
                    if c == HOME:
                        return "🏠 한눈에 보기"
                    n = notes[c]
                    due = n.get("review_date") and n["review_date"] <= today
                    return f"{STATUS_ICON.get(n.get('status', '관심'), '')} {n.get('name', c)}" + ("  ⏰" if due else "")

                st.session_state.note_code = st.radio("종목", opts, index=opts.index(cur), format_func=label,
                                                      label_visibility="collapsed")
            else:
                st.caption("이 상태의 종목이 없습니다.")
        else:
            st.caption("아직 노트가 없습니다. 아래에서 종목을 찾아 추가하세요.")

        st.divider()
        st.subheader("➕ 종목 추가")
        if not dart.has_key():
            st.warning("DART_API_KEY 가 없어 종목을 찾을 수 없습니다. 앱 Settings → Secrets 에 넣어 주세요.")
            return
        q = st.text_input("종목명 또는 코드", key="note_q", placeholder="예: 삼성전자, 005930")
        if q.strip():
            try:
                found = dart.search(q)
            except dart.DartError as e:
                st.error(str(e))
                return
            if not found:
                st.caption("찾는 상장사가 없습니다.")
                return
            pick = st.selectbox("검색 결과", found, format_func=lambda c: f"{c['corp_name']} ({c['stock_code']})",
                                key="note_pick")
            st.button("노트 만들기", type="primary", use_container_width=True, on_click=_create, args=(pick, notes))


# --------------------------------------------------------------------------- #
# 탭: 지표
# --------------------------------------------------------------------------- #
def _metrics_tab(code: str, note: Dict[str, Any], q: Dict[str, Any] | None) -> None:
    if not dart.has_key():
        st.warning("DART_API_KEY 가 없어 재무를 불러올 수 없습니다.")
        return
    fs = st.radio("재무 기준", ["연결", "별도"], horizontal=True, key=f"fs_{code}",
                  help="연결: 자회사 포함(기본). 별도: 회사 단독. 연결재무가 없는 회사는 자동으로 별도를 씁니다.")
    try:
        years = dart.annual_financials(note["corp_code"], "CFS" if fs == "연결" else "OFS")
        shares = dart.shares_outstanding(note["corp_code"], years[-1]["year"]) if years else float("nan")
    except dart.DartError as e:
        st.error(str(e))
        return
    if not years:
        st.info("DART 사업보고서 재무가 없습니다(신규 상장·금융업 일부 등).")
        return
    used = "연결" if years[-1]["fsDiv"] == "CFS" else "별도"
    if used != fs:
        st.caption(f"ℹ️ {fs} 재무가 없어 {used} 기준으로 보여드립니다.")

    p = q["price"] if q else float("nan")
    c = metrics.card(years, shares, p)
    st.caption(f"{years[-1]['year']}년 사업보고서 · {used} 기준 · 주가는 현재가")
    cols = st.columns(3) + st.columns(3)  # 3개씩 두 줄 — 좁은 화면에서도 숫자가 잘리지 않게
    cols[0].metric("PER", _x(c.get("per", float("nan"))), help="현재가 ÷ 주당순이익(지배)")
    cols[1].metric("PBR", _x(c.get("pbr", float("nan"))), help="현재가 ÷ 주당순자산(지배)")
    cols[2].metric("ROE", _pct(c.get("roe", float("nan"))), help=f"최근 3년 평균 {_pct(c.get('roe3', float('nan')))}")
    cols[3].metric("영업이익률", _pct(c.get("opMargin", float("nan"))))
    cols[4].metric("부채비율", _pct(c.get("debtRatio", float("nan"))), help="부채총계 ÷ 자본총계")
    cols[5].metric("시가총액", _eok(c.get("mcap", float("nan"))))

    rows: List[Dict[str, Any]] = []
    for y in years:
        d = metrics.derive(y, shares)
        rows.append({
            "연도": str(y["year"]), "매출액": y.get("revenue"), "영업이익": y.get("operatingIncome"), "순이익(지배)": d["ni"],
            "자본(지배)": d["eq"], "영업CF": y.get("cfo"), "FCF": d["fcf"],
            "ROE": d["roe"], "영업이익률": d["opMargin"], "부채비율": d["debtRatio"], "EPS": d["eps"], "BPS": d["bps"],
        })
    df = pd.DataFrame(rows).set_index("연도")
    view = df.copy()
    for k in ("매출액", "영업이익", "순이익(지배)", "자본(지배)", "영업CF", "FCF"):
        view[k] = view[k].map(_eok)
    for k in ("ROE", "영업이익률", "부채비율"):
        view[k] = view[k].map(_pct)
    for k in ("EPS", "BPS"):
        view[k] = view[k].map(_won)
    st.dataframe(view.T, use_container_width=True)

    trend = df[["매출액", "영업이익", "순이익(지배)"]].astype(float) / 1e8
    st.caption("매출·이익 추이 (억원)")
    st.bar_chart(trend, stack=False, height=260)
    st.caption("과거 연도 EPS·BPS는 현재 유통주식수로 나눈 근사치입니다. 자료: DART 사업보고서")


# --------------------------------------------------------------------------- #
# 탭: 투자 논리
# --------------------------------------------------------------------------- #
def _thesis_tab(code: str, note: Dict[str, Any], q: Dict[str, Any] | None) -> None:
    with st.form(f"thesis_{code}"):
        c1, c2, c3, c4 = st.columns(4)
        status = c1.selectbox("상태", STATUSES, index=STATUSES.index(note.get("status", "관심")))
        my_fair = c2.number_input("내 적정가(원)", min_value=0, step=100, value=int(note.get("my_fair") or 0))
        buy_below = c3.number_input("이 가격 아래면 매수 검토(원)", min_value=0, step=100,
                                    value=int(note.get("buy_below") or 0))
        rd = note.get("review_date")
        review = c4.date_input("다음 점검일", value=date.fromisoformat(rd) if rd else None, format="YYYY-MM-DD")
        thesis = st.text_area("왜 이 회사인가 (투자 논리)", value=note.get("thesis", ""), height=180,
                              placeholder="예: 점유율 1위, 경기 회복 시 마진 개선, 순현금 …")
        sell_if = st.text_area("무엇이 틀리면 파는가 (매도 조건·리스크)", value=note.get("sell_if", ""), height=120,
                               placeholder="예: 2개 분기 연속 영업이익률 10% 미만, 대규모 유상증자 …")
        tags = st.text_input("태그 (쉼표로 구분)", value=note.get("tags", ""), placeholder="배당, 반도체, 턴어라운드")
        if st.form_submit_button("💾 저장", type="primary"):
            note.update(status=status, my_fair=my_fair or None, buy_below=buy_below or None,
                        review_date=review.isoformat() if review else None, thesis=thesis, sell_if=sell_if, tags=tags,
                        updated=_today())
            store.put(NS, code, note)
            st.toast("저장했습니다")
            st.rerun()

    if q and note.get("my_fair"):
        gap = note["my_fair"] / q["price"] - 1
        st.info(f"현재가 {_won(q['price'])} → 내 적정가 {_won(note['my_fair'])} 까지 {gap * 100:+.1f}%")
    if q and note.get("buy_below") and q["price"] <= note["buy_below"]:
        st.success(f"🔔 현재가가 매수 검토가({_won(note['buy_below'])}) 이하입니다. 투자 논리를 다시 점검해 보세요.")
    if note.get("created_price"):
        st.caption(f"노트 만든 날 {note.get('created')} 주가 {_won(note['created_price'])}"
                   + (f" → 지금 {(q['price'] / note['created_price'] - 1) * 100:+.1f}%" if q else ""))


# --------------------------------------------------------------------------- #
# 탭: 점검 기록
# --------------------------------------------------------------------------- #
def _log_tab(code: str, note: Dict[str, Any], q: Dict[str, Any] | None) -> None:
    with st.form(f"log_{code}", clear_on_submit=True):
        text = st.text_area("새 기록", height=100, placeholder="실적 발표 소감, 공시 메모, 논리가 바뀐 점 …")
        if st.form_submit_button("➕ 기록 추가") and text.strip():
            note.setdefault("log", []).append({"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "text": text.strip(),
                                               "price": q["price"] if q else None})
            store.put(NS, code, note)
            st.rerun()
    log = note.get("log") or []
    if not log:
        st.caption("아직 기록이 없습니다.")
    for i in range(len(log) - 1, -1, -1):
        e = log[i]
        with st.container(border=True):
            c1, c2 = st.columns([8, 1])
            c1.caption(f"{e['at']}" + (f" · 당시 주가 {_won(e['price'])}" if e.get("price") else ""))
            c1.markdown(e["text"].replace("\n", "  \n"))
            if c2.button("🗑️", key=f"logdel_{code}_{i}", help="이 기록 삭제"):
                log.pop(i)
                store.put(NS, code, note)
                st.rerun()


def _disclosure_tab(note: Dict[str, Any]) -> None:
    left, right = st.columns(2)
    with left:
        st.markdown("**📑 공시 (최근 90일)**")
        items: List[Dict[str, str]] = []
        if not dart.has_key():
            st.caption("DART_API_KEY 가 없어 공시를 불러올 수 없습니다.")
        else:
            try:
                items = dart.disclosures(note["corp_code"], 90)
            except dart.DartError as e:
                st.error(str(e))
            if not items:
                st.caption("최근 90일 공시가 없습니다.")
        for it in items[:40]:
            d = it.get("rcept_dt", "")
            title = it.get("report_nm", "").strip()
            mark = "⭐ " if any(k in title for k in KEY_DISCLOSURE) else ""
            url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={it.get('rcept_no')}"
            st.markdown(f"`{d[2:4]}/{d[4:6]}/{d[6:]}` {mark}[{title}]({url}) · {it.get('flr_nm', '')}")
    with right:
        st.markdown("**🗞️ 뉴스 (최근 7일)**")
        nw = news.search(note.get("name", ""), 7, 20)
        if not nw:
            st.caption("제목에 종목명이 들어간 최근 뉴스가 없습니다.")
        for it in nw:
            st.markdown(f"`{it['at'][5:10].replace('-', '/')} {it['at'][11:]}` [{it['title']}]({it['link']})"
                        + (f" · {it['source']}" if it["source"] else ""))


# --------------------------------------------------------------------------- #
# 🏠 한눈에 보기 — 관심종목 차트 + 주요 공시 + 뉴스
# --------------------------------------------------------------------------- #
def _open(code: str) -> None:
    st.session_state.note_code = code


def _fetch_all(items: List[tuple], bar: str) -> Dict[str, Dict[str, Any]]:
    """종목별 시세(일봉 + 고른 봉)·공시·뉴스를 병렬로 받는다(각 함수는 캐시됨)."""
    def one(code: str, note: Dict[str, Any]) -> Dict[str, Any]:
        cls = note.get("corp_cls") or "Y"
        out: Dict[str, Any] = {"daily": price.ohlc(code, cls, "일봉"), "disc": [], "news": [], "disc_err": None}
        out["bars"] = out["daily"] if bar == "일봉" else price.ohlc(code, cls, bar)
        if dart.has_key() and note.get("corp_code"):
            try:
                out["disc"] = dart.disclosures(note["corp_code"], 30)
            except dart.DartError as e:
                out["disc_err"] = str(e)
        out["news"] = news.search(note.get("name", code))
        return out

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {code: ex.submit(one, code, note) for code, note in items}
    return {code: f.result() for code, f in futs.items()}


def _dashboard(notes: Dict[str, Any]) -> None:
    st.title("📒 관심종목 한눈에")
    shown = st.session_state.get("note_status_filter") or ["관심", "보유"]
    items = [(c, n) for c, n in sorted(notes.items(), key=lambda kv: kv[1].get("name", ""))
             if n.get("status", "관심") in shown]
    if not items:
        st.info("보여 줄 종목이 없습니다. 왼쪽 상태 거르기를 바꾸거나 ➕ 종목 추가에서 관심종목을 넣어 주세요.")
        return

    with st.spinner("시세·공시·뉴스를 불러오는 중…"):
        data = _fetch_all(items, st.session_state.get("dash_bar") or "일봉")
    today = _today()

    # ---- 요약표 ----
    rows = []
    for code, note in items:
        o = data[code]["daily"]
        cl = o["close"] if o else []
        alerts = []
        if cl and note.get("buy_below") and cl[-1] <= note["buy_below"]:
            alerts.append("🔔 매수 검토가")
        if note.get("review_date") and note["review_date"] <= today:
            alerts.append("⏰ 점검일")
        rows.append({
            "종목": f"{STATUS_ICON.get(note.get('status', '관심'), '')} {note.get('name', code)}",
            "현재가": cl[-1] if cl else None, "전일": _ret(cl, 1), "1개월": _ret(cl, 21), "3개월": _ret(cl, 63),
            "1년": _ret(cl, 245), "고점": (cl[-1] / max(cl[-245:]) - 1) * 100 if cl else None,
            "추이": cl[-63:], "알림": " · ".join(alerts),
        })
    pctcol = lambda t, f="%+.1f": st.column_config.NumberColumn(t, format=f, width="small")  # noqa: E731
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True, column_config={
        "현재가": st.column_config.NumberColumn(format="localized"),
        "전일": pctcol("전일(%)", "%+.2f"), "1개월": pctcol("1개월(%)"), "3개월": pctcol("3개월(%)"),
        "1년": pctcol("1년(%)"), "고점": pctcol("1년 고점 대비(%)"),
        "추이": st.column_config.LineChartColumn("3개월 추이", width="small"),
    })

    # ---- 차트 ----
    head = st.columns([3, 2])
    head[0].subheader("📈 차트")
    with head[1]:
        st.segmented_control("봉", BAR_KINDS, default="일봉", key="dash_bar", label_visibility="collapsed")
    bar = st.session_state.get("dash_bar") or "일봉"
    st.caption(f"캔들: 빨강 상승 · 파랑 하락 · 선: {'/'.join(str(w) for w in chart.MA[bar])}{bar[0]} 이동평균"
               " · 점선: 초록 매수 검토가, 보라 내 적정가 · 마우스를 올리면 값")
    cols = st.columns(2)
    for i, (code, note) in enumerate(items):
        o = data[code]["bars"]
        with cols[i % 2].container(border=True):
            top = st.columns([4, 1])
            name = note.get("name", code)
            d = data[code]["daily"]
            if d:
                chg = _ret(d["close"], 1)
                color = chart.UP if (chg or 0) >= 0 else chart.DOWN
                top[0].markdown(f"**{name}** &nbsp; {d['close'][-1]:,.0f}원 "
                                f"<span style='color:{color}'>{chg:+.2f}%</span>", unsafe_allow_html=True)
            else:
                top[0].markdown(f"**{name}**")
            top[1].button("노트 ›", key=f"open_{code}", on_click=_open, args=(code,), use_container_width=True)
            if o:
                st.altair_chart(chart.candle(o, bar, height=200, lines=_lines(note)), use_container_width=True)
            else:
                st.caption("시세를 불러오지 못했습니다.")

    # ---- 공시 · 뉴스 ----
    left, right = st.columns(2)
    with left:
        st.subheader("📑 공시 (최근 30일)")
        only_key = st.toggle("주요 공시만", value=True, key="dash_keydisc",
                             help="실적·증자·자사주·배당·공급계약·합병·최대주주·정기보고서 등")
        disc = []
        for code, note in items:
            for it in data[code]["disc"]:
                title = (it.get("report_nm") or "").strip()
                if only_key and not any(k in title for k in KEY_DISCLOSURE):
                    continue
                disc.append((it.get("rcept_dt", ""), note.get("name", code), title, it.get("rcept_no"), it.get("flr_nm", "")))
            if data[code]["disc_err"]:
                st.caption(f"⚠️ {note.get('name', code)}: {data[code]['disc_err']}")
        if not dart.has_key():
            st.caption("DART_API_KEY 가 없어 공시를 불러올 수 없습니다.")
        elif not disc:
            st.caption("해당 공시가 없습니다.")
        for d, nm, title, no, flr in sorted(disc, reverse=True)[:40]:
            url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={no}"
            st.markdown(f"`{d[4:6]}/{d[6:]}` **{nm}** · [{title}]({url})" + (f" · {flr}" if flr and flr != nm else ""))
    with right:
        st.subheader("🗞️ 뉴스 (최근 7일)")
        # 종목마다 최신 5건까지 — 기사 많은 대형주가 목록을 독차지하지 않게
        nw = [(it["at"], note.get("name", code), it) for code, note in items for it in data[code]["news"][:5]]
        if not nw:
            st.caption("제목에 종목명이 들어간 최근 뉴스가 없습니다.")
        seen = set()
        for at, nm, it in sorted(nw, key=lambda x: x[0], reverse=True)[:40]:
            if it["title"] in seen:
                continue
            seen.add(it["title"])
            st.markdown(f"`{at[5:10].replace('-', '/')} {at[11:]}` **{nm}** · [{it['title']}]({it['link']})"
                        + (f" · {it['source']}" if it["source"] else ""))
        st.caption("자료: Google 뉴스 검색 (제목에 종목명이 있는 기사, 종목당 최신 5건 — 더 보려면 각 노트에서)")


# --------------------------------------------------------------------------- #
# 종목 화면 맨 위 — 캔들 차트 + 급등·급락 이벤트(그 무렵 공시·뉴스 링크)
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=3600, show_spinner=False)
def _events_for(code: str, cls: str, name: str, corp_code: str) -> Dict[str, Any]:
    daily = price.ohlc(code, cls, "일봉")
    if not daily:
        return {"threshold": None, "events": []}
    disc: List[Dict[str, str]] = []
    if dart.has_key() and corp_code:
        try:
            disc = dart.disclosures(corp_code, 370)
        except dart.DartError:
            pass
    return events.find(daily, name, disc)


def _event_chart(code: str, note: Dict[str, Any]) -> None:
    cls = note.get("corp_cls") or "Y"
    head = st.columns([3, 2])
    with head[1]:
        bar = st.segmented_control("봉", BAR_KINDS, default="일봉", key=f"bar_{code}",
                                   label_visibility="collapsed") or "일봉"
    show_ev = head[0].toggle("⚡ 급등·급락 표시", value=True, key=f"ev_{code}",
                             help="최근 1년 중 하루 등락이 이 종목 평소 변동폭의 2.5배(최소 ±5%)를 넘은 날. "
                                  "▲▼를 누르면 관련 공시·뉴스가 열립니다.")
    o = price.ohlc(code, cls, bar)
    if not o:
        st.caption("시세를 불러오지 못했습니다.")
        return
    ev: Dict[str, Any] = {"threshold": None, "events": []}
    if show_ev:
        with st.spinner("급등·급락일의 공시·뉴스를 찾는 중…"):
            ev = _events_for(code, cls, note.get("name", code), note.get("corp_code", ""))
    st.altair_chart(chart.candle(o, bar, height=340, lines=_lines(note), events=ev["events"] if show_ev else None,
                                 n=250 if bar == "일봉" else None),  # 일봉은 이벤트 기간(1년)과 맞춤
                    use_container_width=True)
    st.caption(f"빨강 상승 · 파랑 하락 · 선: {'/'.join(str(w) for w in chart.MA[bar])}{bar[0]} 이동평균"
               " · 점선: 초록 매수 검토가, 보라 내 적정가")
    if not show_ev:
        return
    evs = ev["events"]
    title = f"⚡ 급등·급락 이벤트 (최근 1년 · {len(evs)}건"
    title += f" · 기준 하루 ±{ev['threshold'] * 100:.1f}%)" if ev["threshold"] else ")"
    with st.expander(title, expanded=bool(evs)):
        if not evs:
            st.caption("최근 1년에 기준을 넘는 급등·급락이 없었습니다.")
        for e in reversed(evs):
            up = e["ret"] > 0
            color = chart.UP if up else chart.DOWN
            st.markdown(f"**{e['date']}** &nbsp; <span style='color:{color};font-weight:700'>"
                        f"{'▲' if up else '▼'} {e['ret'] * 100:+.1f}%</span> &nbsp; 종가 {e['close']:,.0f}원",
                        unsafe_allow_html=True)
            lines = []
            for d in e["disc"]:
                lines.append(f"- 📑 {'⭐ ' if d['key'] else ''}[{d['title']}]({d['url']}) `{d['at'][4:6]}/{d['at'][6:]}`")
            for n in e["news"]:
                lines.append(f"- 🗞️ [{n['title']}]({n['link']}) · {n['source']} `{n['at'][5:10].replace('-', '/')}`")
            if not lines:
                lines.append("- 그 무렵 공시·뉴스를 찾지 못했습니다 (시장 전체 흐름일 수 있음)")
            lines.append(f"- [🔎 그 무렵 뉴스 더 보기]({e['more']})")
            st.markdown("\n".join(lines))
            if e is not evs[0]:
                st.divider()


# --------------------------------------------------------------------------- #
def page() -> None:
    try:
        notes = store.list_ns(NS)
    except store.StoreError as e:
        st.error(f"저장소를 읽지 못했습니다: {e}")
        return
    _sidebar(notes)

    code = st.session_state.get("note_code")
    if notes and (not code or code not in notes):
        _dashboard(notes)
        _footer()
        return
    if not code or code not in notes:
        st.title("📒 종목 노트")
        st.markdown(
            "종목마다 **DART 재무 지표 카드**와 **내 투자 논리**(왜 샀나 · 무엇이 틀리면 파나 · 적정가 · 다음 점검일),"
            " **점검 기록**을 한곳에 모읍니다.\n\n왼쪽 **➕ 종목 추가**에서 시작하세요.")
        _footer()
        return

    note = notes[code]
    q = price.quote(code, note.get("corp_cls") or "Y")
    st.title(f"{STATUS_ICON.get(note.get('status', '관심'), '')} {note['name']}")
    head = f"`{code}` · {'코스닥' if note.get('corp_cls') == 'K' else '유가증권' if note.get('corp_cls') == 'Y' else ''}"
    if q:
        chg = (q["price"] / q["prev"] - 1) * 100 if q.get("prev") else None
        head += f" · **{_won(q['price'])}**" + (f" ({chg:+.2f}%)" if chg is not None else "")
    else:
        head += " · 현재가를 불러오지 못했습니다"
    if note.get("tags"):
        head += " · " + " ".join(f"#{t.strip()}" for t in note["tags"].split(",") if t.strip())
    st.markdown(head)
    if note.get("review_date") and note["review_date"] <= _today():
        st.warning(f"⏰ 점검일({note['review_date']})이 됐습니다. 투자 논리가 아직 유효한지 확인하고 점검일을 새로 잡으세요.")

    _event_chart(code, note)

    t1, t2, t3, t4, t5 = st.tabs(["📊 지표", "🧭 투자 논리", "🗒️ 점검 기록", "📰 공시·뉴스", "📎 첨부"])
    with t1:
        _metrics_tab(code, note, q)
    with t2:
        _thesis_tab(code, note, q)
    with t3:
        _log_tab(code, note, q)
    with t4:
        _disclosure_tab(note)
    with t5:
        st.caption("엑셀 표·캡쳐를 붙여 둘 수 있습니다. ⚠️ 첨부는 아직 앱 서버 디스크에 있어 재배포 때 사라질 수 있습니다"
                   " (지표·투자 논리·기록은 저장소에 안전하게 남습니다).")
        memo_attach.attachment_panel(f"note:{code}", key=f"note_{code}")

    with st.expander("노트 삭제"):
        if st.checkbox("이 종목 노트와 기록을 모두 지웁니다", key=f"delchk_{code}"):
            if st.button("🗑️ 삭제", key=f"del_{code}"):
                store.delete(NS, code)
                memo_attach.delete_memo(f"note:{code}")
                st.session_state.pop("note_code", None)
                st.rerun()
    _footer()


def _footer() -> None:
    st.divider()
    st.caption(f"저장: {store.kind()}" + ("" if store.durable() else " (⚠️ 재배포 시 사라짐 — Supabase 연결 필요)")
               + " · 시세: Yahoo Finance(지연 가능) · 재무·공시: DART · 뉴스: Google 뉴스 · 참고용이며 투자 권유가 아닙니다.")


__all__ = ["page"]
