"""Streamlit UI — 붙여넣기 입력창과 첨부 목록 패널."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import streamlit as st
import streamlit.components.v1 as components

from . import _store
from ._xlsx import build_xlsx
from ._render import (
    TABLE_CSS,
    has_shapes,
    table_to_copy_html,
    apply_values,
    block_to_html,
    sanitize_html,
    table_to_csv_bytes,
    table_to_dataframe,
    table_to_html,
    table_to_rows,
    table_to_tsv,
    table_to_ai_text,
    table_to_xlsx_bytes,
)

_PASTE_DIR = Path(__file__).parent / "_paste"
_TABLE_DIR = Path(__file__).parent / "_table"
_component = None
_table_component = None


def _get_component():
    global _component
    if _component is None:
        _component = components.declare_component("memo_attach_paste", path=str(_PASTE_DIR))
    return _component


def _get_table_component():
    global _table_component
    if _table_component is None:
        _table_component = components.declare_component("memo_attach_table", path=str(_TABLE_DIR))
    return _table_component


# --------------------------------------------------------------------------- #
# 큰 첨부(공정표 등)는 화면에 그릴 때마다 통째로 보내지 않는다
#   Streamlit 정적 파일(static/ 폴더, .streamlit/config.toml 의 enableStaticServing)로
#   파일을 두고, 브라우저가 처음 한 번만 내려받는다. 정적 서빙이 꺼져 있으면 예전처럼 직접 보낸다.
# --------------------------------------------------------------------------- #
_INLINE_LIMIT = 300_000  # 이보다 큰 표·복사본은 파일로 보낸다 (글자 수)


def _static_url(path: Optional[str]) -> Optional[str]:
    """static/ 아래 파일이면 앱 기준 상대 주소(app/static/...)를 돌려준다."""
    if not path:
        return None
    try:
        if not st.get_option("server.enableStaticServing"):
            return None
        rel = Path(path).resolve().relative_to(Path("static").resolve())
    except Exception:
        return None
    return "app/static/" + rel.as_posix()


def _cached_file(block: Dict[str, Any], kind: str, make) -> Optional[str]:
    """블록 내용이 바뀔 때만 새로 만드는 화면용·복사용 파일. 정적 서빙이 아니면 None."""
    if not block.get("id") or not block.get("rev") or _static_url(str(_store.files_dir() / "x")) is None:
        return None
    path = _store.files_dir() / f"blk{block['id']}_{block['rev']}_{kind}"
    if not path.exists():
        _store.files_dir().mkdir(parents=True, exist_ok=True)
        for old in _store.files_dir().glob(f"blk{block['id']}_*_{kind}"):
            try:
                old.unlink()
            except Exception:
                pass
        path.write_text(make(), encoding="utf-8", newline="")
    return _static_url(str(path))


def table_view(payload: Dict[str, Any], key: str, caption: str = "", block: Optional[Dict[str, Any]] = None) -> None:
    """표를 서식 그대로 보여주고, 엑셀로 다시 복사할 수 있는 버튼을 함께 준다."""
    args: Dict[str, Any] = {"caption": caption, "mode": "table"}
    big = bool(block) and (int(payload.get("rows") or 0) * int(payload.get("cols") or 0) > 3000
                           or bool(payload.get("raw_file")) or len(payload.get("raw") or "") > _INLINE_LIMIT)
    src = _cached_file(block, "view.html", lambda: table_to_html(payload, wrap=False)) if big else None
    if src:
        args["html_src"] = src
        # 엑셀 원본이 파일로 있으면 그 파일을 그대로 복사본으로 쓴다 (같은 내용을 두 벌 만들지 않게)
        args["copy_src"] = _static_url(payload.get("raw_file")) or _cached_file(
            block, "copy.html", lambda: table_to_copy_html(payload))
        args["tsv_src"] = _cached_file(block, "tsv.txt", lambda: table_to_tsv(payload))
        args["ai_src"] = _cached_file(block, "ai.txt", lambda: table_to_ai_text(payload))
    else:
        args.update(html=table_to_html(payload, wrap=False), copy_html=table_to_copy_html(payload),
                    tsv=table_to_tsv(payload), ai=table_to_ai_text(payload))
    _get_table_component()(key=key, default=None, **args)


def _snap_size(block: Dict[str, Any]) -> tuple:
    payload = block["payload"]
    snap = payload.get("snap") or {}
    w = int(round(sum(float(x or 0) for x in payload.get("xw") or []))) or snap.get("w") or 0
    h = int(round(sum(float(x or 0) for x in payload.get("xh") or []))) or snap.get("h") or 0
    sw, sh = snap.get("w") or 0, snap.get("h") or 0
    if (not payload.get("xw")) and sw and sh:
        # 엑셀 크기를 모르면 화면 배율(대개 125%)을 되돌려 원래 크기에 가깝게
        w, h = int(sw / 1.25), int(sh / 1.25)
    return w, h


def snapshot_view(block: Dict[str, Any], key: str) -> None:
    """엑셀이 함께 복사해 준 '범위 전체 그림'을 원본 모습 그대로 보여주고, 그림으로 복사하게 한다."""
    import base64

    p = Path(block.get("file_path") or "")
    if not p.exists():
        st.warning("원본 그림 파일을 찾을 수 없습니다. (앱이 재배포되면서 사라졌을 수 있어요)")
        return
    w, h = _snap_size(block)
    size = f' width="{w}" height="{h}"' if w and h else ""
    url = _static_url(str(p))
    if url:
        # 그림은 파일 주소로 — 브라우저가 한 번만 내려받는다. 복사할 때 컴포넌트가 직접 읽어 넣는다.
        _get_table_component()(html="", img_src=url, img_w=w, img_h=h, caption="", mode="picture",
                               key=key, default=None)
        return
    uri = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")
    view = f'<img src="{uri}"{size} style="max-width:none;display:block">'
    _get_table_component()(
        html=view,
        copy_html=f"<html><body><img src=\"{uri}\"{size}></body></html>",
        tsv="",
        caption="",
        mode="picture",
        key=key,
        default=None,
    )


def _inject_css() -> None:
    if not st.session_state.get("_ma_css_done"):
        st.markdown(TABLE_CSS, unsafe_allow_html=True)
        st.session_state["_ma_css_done"] = True


# --------------------------------------------------------------------------- #
# 붙여넣기 입력창
# --------------------------------------------------------------------------- #
def paste_box(key: str = "memo_attach_paste", mode: str = "auto") -> Optional[Dict[str, Any]]:
    """
    붙여넣기 영역을 그리고, 새로 붙여넣은 값이 있을 때만 dict를 반환한다.
    (같은 값이 rerun 때마다 중복 반환되지 않도록 uid로 걸러준다)

    mode: "auto" — 엑셀 표를 최우선으로 인식 (기본)
          "image" — 무조건 그림으로 저장
    """
    value = _get_component()(key=key, mode=mode, default=None)
    if not isinstance(value, dict):
        return None
    uid = value.get("uid")
    if not uid:
        return None
    seen_key = f"_ma_seen_{key}"
    if st.session_state.get(seen_key) == uid:
        return None
    st.session_state[seen_key] = uid
    return value


# --------------------------------------------------------------------------- #
# 블록 렌더링
# --------------------------------------------------------------------------- #
def _render_block_body(block: Dict[str, Any], show_caption: bool = True, copyable: bool = True) -> None:
    kind = block["kind"]
    cap = block.get("caption") or ""

    if kind == "table":
        if copyable:
            snap_ok = bool(block.get("file_path")) and bool(block["payload"].get("snap"))
            view = "📊 표"
            if snap_ok:
                view = st.radio(
                    "보기", ["📊 표", "🖼️ 원본 그림", "📊+🖼️ 둘 다"], horizontal=True,
                    key=f"ma_view_{block['id']}", label_visibility="collapsed",
                    help="원본 그림은 엑셀에서 복사할 때 함께 들어온 그림 — 선·화살표·도형까지 엑셀 화면 그대로입니다. "
                         "'둘 다'로 표와 그림을 위아래로 맞춰 볼 수 있습니다.",
                )
            if view != "🖼️ 원본 그림":
                table_view(block["payload"], key=f"ma_tv_{block['id']}",
                           caption=cap if show_caption else "", block=block)
            if view != "📊 표":
                snapshot_view(block, key=f"ma_sv_{block['id']}")
        else:
            if show_caption and cap:
                st.markdown(f'<div class="ma-cap">{cap}</div>', unsafe_allow_html=True)
            st.markdown(table_to_html(block["payload"]), unsafe_allow_html=True)
    elif kind == "image":
        p = block.get("file_path") or ""
        if p and Path(p).exists():
            width = block["payload"].get("w") or 0
            try:
                st.image(p, caption=cap or None, use_container_width=(width == 0 or width > 900))
            except Exception:
                st.warning("이미지를 표시하지 못했습니다. (파일이 손상되었을 수 있어요)")
                st.download_button(
                    "원본 내려받기", Path(p).read_bytes(), file_name=Path(p).name,
                    key=f"ma_imgdl_{block['id']}",
                )
        else:
            st.warning("이미지 파일을 찾을 수 없습니다. (앱이 재배포되면서 사라졌을 수 있어요)")
    elif kind == "html":
        if show_caption and cap:
            st.markdown(f'<div class="ma-cap">{cap}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="ma-rich">{sanitize_html(block["payload"].get("html", ""))}</div>',
                    unsafe_allow_html=True)
    else:
        if show_caption and cap:
            st.markdown(f'<div class="ma-cap">{cap}</div>', unsafe_allow_html=True)
        st.text(block["payload"].get("text", ""))


def render_attachments(memo_id: str, title: str = "📎 첨부") -> None:
    """읽기 전용 렌더링(인쇄/공유용)."""
    _inject_css()
    blocks = _store.list_blocks(memo_id)
    if not blocks:
        return
    if title:
        st.markdown(f"#### {title}")
    for b in blocks:
        _render_block_body(b)


# --------------------------------------------------------------------------- #
# 전체 패널
# --------------------------------------------------------------------------- #
_KIND_LABEL = {"table": "📊 표", "image": "🖼️ 이미지", "html": "📝 서식 텍스트", "text": "📄 텍스트"}


def attachment_panel(
    memo_id: str,
    key: str = "main",
    expanded: bool = True,
    show_paste_box: bool = True,
) -> None:
    """붙여넣기 입력창 + 첨부 목록 + 편집 컨트롤 한 벌."""
    _inject_css()
    pkey = f"ma_paste_{key}"

    if show_paste_box:
        head_l, head_r = st.columns([3, 2])
        with head_l:
            st.markdown("##### 📎 엑셀 표 / 캡쳐 이미지 붙여넣기")
        with head_r:
            c_tab, c_img = st.columns(2)
            with c_tab:
                want_table = st.checkbox(
                    "📊 표(서식)", value=True, key=f"ma_want_table_{key}",
                    help="엑셀 셀 범위를 서식(색·병합·테두리·열 너비) 그대로 표로 저장합니다. 값 편집·엑셀 복사가 됩니다.",
                )
            with c_img:
                want_image = st.checkbox(
                    "🖼️ 원본 그림", value=True, key=f"ma_want_image_{key}",
                    help="엑셀이 복사할 때 함께 넣어주는 '범위 그림'도 저장합니다. 공정표 막대·연결선·화살표까지 "
                         "엑셀 화면 그대로 남아서 표와 맞춰 볼 수 있습니다.",
                )
        if want_table and want_image:
            mode = "both"
        elif want_table:
            mode = "auto"
        elif want_image:
            mode = "image"
        else:
            st.warning("표나 원본 그림 중 하나 이상은 체크해 주세요.")
            mode = "auto"
        pasted = paste_box(key=pkey, mode=mode)
        if pasted:
            new_id = _store.add_block(memo_id, pasted)
            if new_id:
                st.toast("첨부를 저장했습니다.", icon="✅")
                st.rerun()
            else:
                st.error("붙여넣은 내용을 저장하지 못했습니다.")

    blocks = _store.list_blocks(memo_id)
    if not blocks:
        st.caption("아직 첨부가 없습니다. 엑셀에서 표 범위를 복사(Ctrl+C)한 뒤 위 상자에 Ctrl+V 해보세요.")
        return

    st.markdown(f"##### 📁 첨부 {len(blocks)}개")
    for idx, b in enumerate(blocks):
        label = _KIND_LABEL.get(b["kind"], b["kind"])
        head = b.get("caption") or ""
        if b["kind"] == "table":
            p = b["payload"]
            head = head or f'{p.get("rows", "?")}행 × {p.get("cols", "?")}열'
            n_sh = max(len(p.get("shapes") or []), len(p.get("vml") or []))
            if n_sh:
                head += f' · 도형 {n_sh}개'
        elif b["kind"] == "image":
            p = b["payload"]
            if not head and p.get("w"):
                head = f'{p.get("w")}×{p.get("h")}'
        elif b["kind"] in ("html", "text"):
            p = b["payload"]
            preview = (p.get("plain") or p.get("text") or "").strip().replace("\n", " ")
            if not head and preview:
                head = preview[:40] + ("…" if len(preview) > 40 else "")
        title = f'{idx + 1}. {label} — {head}' if head else f'{idx + 1}. {label}'

        with st.expander(title, expanded=(expanded and idx == len(blocks) - 1)):
            _render_block_body(b, show_caption=False)

            c1, c2, c3, c4, c5 = st.columns([4, 1, 1, 1.4, 1.4])
            with c1:
                cap = st.text_input(
                    "설명", value=b.get("caption", ""), key=f"ma_cap_{b['id']}",
                    placeholder="예) 2026년 상반기 생산실적", label_visibility="collapsed",
                )
                if cap != b.get("caption", ""):
                    _store.update_caption(b["id"], cap)
            with c2:
                if st.button("⬆️", key=f"ma_up_{b['id']}", help="위로", disabled=(idx == 0)):
                    _store.move_block(memo_id, b["id"], -1)
                    st.rerun()
            with c3:
                if st.button("⬇️", key=f"ma_dn_{b['id']}", help="아래로", disabled=(idx == len(blocks) - 1)):
                    _store.move_block(memo_id, b["id"], +1)
                    st.rerun()
            with c4:
                if b["kind"] == "table":
                    try:
                        import openpyxl  # noqa: F401
                        has_xl = True
                    except Exception:
                        has_xl = False
                    if has_xl:
                        # 누를 때 만든다 (600행×150열 공정표는 몇 초 걸려서 화면을 그릴 때마다 만들지 않게)
                        st.download_button(
                            "엑셀", (lambda pl=b["payload"]: build_xlsx(pl, _store.read_raw(pl)) or b""),
                            file_name=f"표_{b['id']}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            key=f"ma_xlsx_{b['id']}", use_container_width=True, on_click="ignore",
                            help="열 너비·행 높이·서식·병합 + 선·화살표 같은 엑셀 도형까지 원본 그대로 담은 엑셀 파일. "
                                 "엑셀에 붙여넣으면 열 너비가 안 따라오는 큰 공정표는 이 파일을 여세요.",
                        )
                    else:
                        st.download_button(
                            "CSV", table_to_csv_bytes(b["payload"]), file_name=f"표_{b['id']}.csv",
                            mime="text/csv", key=f"ma_csv_{b['id']}", use_container_width=True,
                        )
                elif b["kind"] == "image" and b.get("file_path") and Path(b["file_path"]).exists():
                    st.download_button(
                        "저장", Path(b["file_path"]).read_bytes(),
                        file_name=Path(b["file_path"]).name, mime="image/png",
                        key=f"ma_img_{b['id']}", use_container_width=True,
                    )
            with c5:
                if st.button("🗑️ 삭제", key=f"ma_del_{b['id']}", use_container_width=True):
                    _store.delete_block(b["id"])
                    st.rerun()

            if b["kind"] == "table":
                _table_editor(b)


def _table_editor(block: Dict[str, Any]) -> None:
    """스프레드시트처럼 셀 값을 고칠 수 있는 편집기 (서식·병합은 그대로 유지)."""
    import pandas as pd

    if not st.toggle("✏️ 셀 값 편집 (스프레드시트처럼)", key=f"ma_edtog_{block['id']}"):
        return

    try:
        rows = table_to_rows(block["payload"])
        if not rows:
            st.info("편집할 내용이 없습니다.")
            return
        df = pd.DataFrame(rows, columns=[f"{c + 1}열" for c in range(len(rows[0]))])
        st.caption("값만 고칩니다. 색·굵기·테두리·병합 같은 서식은 그대로 유지됩니다. "
                   "병합된 칸은 왼쪽 위 칸에만 값이 들어갑니다.")
        edited = st.data_editor(
            df, use_container_width=True, num_rows="fixed",
            key=f"ma_ed_{block['id']}", height=min(560, 45 + 35 * len(rows)),
        )
        col_a, col_b, _ = st.columns([1, 1, 3])
        with col_a:
            if st.button("💾 표에 반영", key=f"ma_edsave_{block['id']}", type="primary",
                         use_container_width=True):
                new_rows = edited.astype(str).values.tolist()
                payload = apply_values(block["payload"], new_rows)
                _store.update_payload(block["id"], payload)
                st.toast("표를 저장했습니다.", icon="✅")
                st.rerun()
        with col_b:
            st.download_button(
                "CSV로 저장", table_to_csv_bytes(block["payload"]),
                file_name=f"표_{block['id']}.csv", mime="text/csv",
                key=f"ma_csv2_{block['id']}", use_container_width=True,
            )
    except Exception as exc:  # pragma: no cover
        st.warning(f"표를 데이터로 변환하지 못했습니다: {exc}")
