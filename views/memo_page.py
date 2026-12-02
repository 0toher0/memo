"""📝 메모 — 기존 메모장(본문 + 엑셀 표/캡쳐 첨부). 본문은 저장소(store, ns='memo')에 둔다."""
from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

import memo_attach
from invest import store

NS = "memo"
LEGACY_FILE = Path("memos.json")  # 예전 버전의 로컬 저장 파일 — 저장소가 비어 있으면 한 번 옮겨 온다
MAX_CHARS = 500_000  # 메모 본문 최대 글자 수 (50만 자)


def _load() -> dict:
    memos = {k: (v.get("body", "") if isinstance(v, dict) else str(v)) for k, v in store.list_ns(NS).items()}
    if memos:
        return memos
    if LEGACY_FILE.exists():
        try:
            memos = json.loads(LEGACY_FILE.read_text(encoding="utf-8")) or {}
        except Exception:
            memos = {}
        for k, v in memos.items():
            store.put(NS, k, {"body": v})
    return memos or {"메모 1": ""}


def _save(name: str, body: str) -> None:
    store.put(NS, name, {"body": body})


def page() -> None:
    if "memos" not in st.session_state:
        st.session_state.memos = _load()
    if "current" not in st.session_state:
        st.session_state.current = list(st.session_state.memos.keys())[0]

    # --- 사이드바: 메모 목록 관리 ---
    with st.sidebar:
        st.header("📂 메모 목록")
        memo_names = list(st.session_state.memos.keys())
        if st.session_state.current not in memo_names:
            st.session_state.current = memo_names[0]

        counts = memo_attach.counts_by_memo()

        def _label(name):
            n = counts.get(name, 0)
            return f"{name}  📎{n}" if n else name

        st.session_state.current = st.radio("메모 선택", memo_names, index=memo_names.index(st.session_state.current),
                                            format_func=_label)
        st.divider()

        st.subheader("➕ 새 메모 추가")
        new_name = st.text_input("새 메모 제목", key="new_memo_name")
        if st.button("추가"):
            if not new_name.strip():
                st.warning("제목을 입력하세요.")
            elif new_name in st.session_state.memos or new_name.startswith("note:"):
                st.warning("이미 존재하거나 쓸 수 없는 제목입니다.")
            else:
                st.session_state.memos[new_name] = ""
                st.session_state.current = new_name
                _save(new_name, "")
                st.rerun()
        st.divider()

        if st.button("🗑️ 현재 메모 삭제", type="secondary"):
            if len(st.session_state.memos) > 1:
                memo_attach.delete_memo(st.session_state.current)
                store.delete(NS, st.session_state.current)
                del st.session_state.memos[st.session_state.current]
                st.session_state.current = list(st.session_state.memos.keys())[0]
                st.rerun()
            else:
                st.warning("최소 1개의 메모는 있어야 합니다.")
        st.divider()
        st.caption(f"💾 본문 저장: {store.kind()}" + ("" if store.durable() else " (재배포 시 사라짐)"))
        st.caption(f"📎 첨부 저장: {memo_attach.db_path()} (앱 서버 디스크)")

    # --- 메인 영역: 메모 편집 ---
    cur = st.session_state.current
    st.title(f"📝 {cur}")
    current_text = st.session_state.memos[cur]
    memo_text = st.text_area(label="내용", value=current_text, height=400, max_chars=MAX_CHARS,
                             placeholder=f"여기에 메모를 작성하세요. (최대 {MAX_CHARS:,}자)", key=f"editor_{cur}",
                             label_visibility="collapsed")
    if memo_text != current_text:
        st.session_state.memos[cur] = memo_text
        _save(cur, memo_text)

    st.divider()
    memo_attach.attachment_panel(cur, key="main")
    st.divider()

    col1, col2, col3 = st.columns([1, 1.2, 4])
    with col1:
        if st.button("🗑️ 이 메모 비우기"):
            st.session_state.memos[cur] = ""
            _save(cur, "")
            st.rerun()
    with col2:
        st.download_button("⬇️ HTML로 내보내기", memo_attach.export_html(cur, memo_text, cur),
                           file_name=f"{cur}.html", mime="text/html")
    with col3:
        st.caption(f"글자 수: {len(memo_text):,} / {MAX_CHARS:,}  |  전체 메모 개수: {len(st.session_state.memos)}개  |  "
                   f"첨부: {memo_attach.attachment_count(cur)}개  |  ✅ 자동 저장됨")
