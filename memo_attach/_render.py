"""블록 → HTML / DataFrame / 내보내기 변환."""

from __future__ import annotations

import base64
import html as _html
import io
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

TABLE_CSS = """
<style>
.ma-wrap { overflow-x: auto; margin: 2px 0 6px 0; }
.ma-table {
  border-collapse: collapse;
  font-size: 13px;
  font-family: "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif;
  background: #fff;
  color: #111;
}
.ma-table td, .ma-table th {
  border: 1px solid #d0d3d8;
  padding: 3px 7px;
  white-space: pre-wrap;
  overflow-wrap: break-word;
  vertical-align: middle;
}
.ma-table th { background: #f2f3f5; font-weight: 600; }
.ma-fid { position: relative; display: inline-block; vertical-align: top; }
.ma-fid .ma-shape { position: absolute; pointer-events: none; max-width: none; }
.ma-table.ma-x { table-layout: fixed; }
.ma-table.ma-x td, .ma-table.ma-x th { padding: 0 3px; white-space: nowrap; line-height: 1.2; overflow-wrap: normal; }
.ma-cap { font-size: 12px; color: #6b7280; margin: 0 0 4px 0; }
.ma-rich {
  background: #fff; color: #111; border: 1px solid #e3e5e9; border-radius: 8px;
  padding: 10px 12px; overflow-x: auto; font-size: 14px;
}
.ma-rich table { border-collapse: collapse; }
.ma-rich td, .ma-rich th { border: 1px solid #d0d3d8; padding: 3px 7px; }
</style>
"""

_SCRIPT_RE = re.compile(r"<\s*(script|iframe|object|embed|link|meta)\b.*?(</\s*\1\s*>|>)", re.I | re.S)
_ON_ATTR_RE = re.compile(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I)


def sanitize_html(raw: str) -> str:
    """저장된 서식 텍스트를 다시 한 번 걸러낸다(방어적)."""
    out = _SCRIPT_RE.sub("", raw or "")
    out = _ON_ATTR_RE.sub("", out)
    out = re.sub(r"javascript\s*:", "", out, flags=re.I)
    return out


# --------------------------------------------------------------------------- #
# 표
# --------------------------------------------------------------------------- #
def _cell_style(cell: Dict[str, Any]) -> str:
    s: List[str] = []
    if cell.get("bg"):
        s.append(f"background-color:{cell['bg']}")
    if cell.get("fg"):
        s.append(f"color:{cell['fg']}")
    if cell.get("b"):
        s.append("font-weight:700")
    if cell.get("i"):
        s.append("font-style:italic")
    if cell.get("u"):
        s.append("text-decoration:underline")
    if cell.get("al"):
        s.append(f"text-align:{cell['al']}")
    if cell.get("va"):
        s.append(f"vertical-align:{cell['va']}")
    if cell.get("fs"):
        s.append(f"font-size:{cell['fs']}px")
    for key, css in (("bt", "border-top"), ("br", "border-right"), ("bb", "border-bottom"), ("bl", "border-left")):
        if cell.get(key):
            s.append(f"{css}:{cell[key]}")
    return ";".join(s)


def has_shapes(payload: Dict[str, Any]) -> bool:
    """엑셀 도형(화살표 등)이 함께 붙여넣어진 표인가."""
    return bool(payload.get("shapes")) and bool(payload.get("xw")) and bool(payload.get("xh"))


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default


def _px(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") + "px"


def _cell_at(payload: Dict[str, Any], x: float, y: float) -> Optional[tuple]:
    """엑셀 좌표(px)가 들어가는 칸(병합이면 병합 시작 칸)의 (행, 열)."""
    grid = payload.get("grid") or []
    xw = [_num(w, 64) for w in payload.get("xw") or []]
    xh = [_num(h, 20) for h in payload.get("xh") or []]
    if not grid or not xw or not xh:
        return None

    def index(edges: List[float], v: float) -> int:
        acc = 0.0
        for i, size in enumerate(edges):
            acc += size
            if v + 3 < acc:  # 칸 경계에 걸친 도형(측정 오차 1~2px)은 다음 칸으로
                return i
        return len(edges) - 1

    r, c = index(xh, y), index(xw, x)
    for rr in range(r, -1, -1):
        row = grid[rr] if rr < len(grid) else []
        for cc in range(min(c, len(row) - 1), -1, -1):
            cell = row[cc]
            if cell is None:
                continue
            if rr + int(cell.get("rs", 1) or 1) > r and cc + int(cell.get("cs", 1) or 1) > c:
                return (rr, cc)
            break
    return None


def _fidelity_rows(payload: Dict[str, Any], shapes_in_cells: bool = False) -> str:
    """엑셀 원래 열 너비·행 높이로 행을 그린다. 글자가 넘치면 옆 칸이 비었을 때만 이어서 보여준다(엑셀처럼)."""
    grid = payload.get("grid") or []
    xh = payload.get("xh") or []
    by_cell: Dict[tuple, List[Dict[str, Any]]] = {}
    if shapes_in_cells:
        # 엑셀은 붙여넣은 그림을 '들어있는 칸의 왼쪽 위'에 놓는다 → 도형 왼쪽 위 점이 실제로 놓인 칸을 찾는다
        for s in payload.get("shapes") or []:
            if not s.get("src"):
                continue
            rc = _cell_at(payload, _num(s.get("x")), _num(s.get("y")))
            if rc is None and s.get("r") is not None and s.get("c") is not None:
                rc = (int(s["r"]), int(s["c"]))
            if rc is not None:
                by_cell.setdefault(rc, []).append(s)

    col_left, row_top, acc = [], [], 0.0
    for w in payload.get("xw") or [64]:
        col_left.append(acc)
        acc += _num(w, 64)
    acc = 0.0
    for h in xh or [20]:
        row_top.append(acc)
        acc += _num(h, 20)
    nshape = [0]

    def empty(r: int, c: int) -> bool:
        if r >= len(grid) or c >= len(grid[r]):
            return False
        cell = grid[r][c]
        return cell is not None and not str(cell.get("v", "")).strip()

    out: List[str] = []
    for r, row in enumerate(grid):
        h = _num(xh[r]) if r < len(xh) else 0
        out.append(f'<tr height="{round(h)}" style="height:{h * 0.75:.1f}pt">' if h else "<tr>")
        for c, cell in enumerate(row):
            if cell is None:
                continue
            tag = "th" if cell.get("th") else "td"
            attrs = ""
            cs = int(cell.get("cs", 1) or 1)
            if cs > 1:
                attrs += f' colspan="{cs}"'
            if cell.get("rs"):
                attrs += f' rowspan="{int(cell["rs"])}"'
            style = _cell_style(cell)
            if cell.get("wr"):
                extra = "white-space:pre-wrap;overflow:hidden"
            elif empty(r, c + cs):
                extra = "overflow:visible"
            else:
                extra = "overflow:hidden"
            style = (style + ";" if style else "") + extra
            attrs += f' style="{style}"'
            text = _html.escape(str(cell.get("v", "")))
            pics = ""
            cell_shapes = by_cell.get((r, c), [])
            if cell_shapes:
                vml = []
                for s in cell_shapes:
                    nshape[0] += 1
                    w, h2 = _num(s.get("w")), _num(s.get("h"))
                    dx = max(0.0, _num(s.get("x")) - col_left[min(c, len(col_left) - 1)])
                    dy = max(0.0, _num(s.get("y")) - row_top[min(r, len(row_top) - 1)])
                    # 엑셀용: 엑셀 자체 HTML과 같은 VML — 칸 안 위치(pt)까지 정확히 놓인다
                    vml.append(
                        f"<v:shape id=\"ma_s{nshape[0]}\" type=\"#_x0000_t75\" style=\"position:absolute;"
                        f"margin-left:{dx * 0.75:.1f}pt;margin-top:{dy * 0.75:.1f}pt;width:{w * 0.75:.1f}pt;"
                        f"height:{h2 * 0.75:.1f}pt;z-index:{nshape[0]}\"><v:imagedata src=\"{s['src']}\" o:title=\"\"/>"
                        f"<x:ClientData ObjectType=\"Pict\"><x:SizeWithCells/></x:ClientData></v:shape>"
                    )
                # (엑셀은 '<![if !vml]>' 대체 그림까지 함께 넣어 도형이 두 번 생겨서 VML만 넣는다 — 워드·파워포인트도 VML을 읽는다)
                pics = "<!--[if gte vml 1]>" + "".join(vml) + "<![endif]-->"
            out.append(f"<{tag}{attrs}>{pics}{text}</{tag}>")
        out.append("</tr>")
    return "".join(out)


def _fidelity_table(payload: Dict[str, Any]) -> str:
    """도형이 있는 표 — 엑셀 원래 배치(열 너비·행 높이)대로 그리고 그 위에 도형을 원래 자리에 얹는다."""
    xw = [_num(w, 64) for w in payload.get("xw") or []]
    total = sum(xw)
    cols = "".join(f'<col style="width:{_px(w)}">' for w in xw)
    pics = []
    for s in payload.get("shapes") or []:
        if not s.get("src"):
            continue
        pics.append(
            f'<img class="ma-shape" alt="" src="{s["src"]}" style="left:{_px(_num(s.get("x")))};'
            f'top:{_px(_num(s.get("y")))};width:{_px(_num(s.get("w")))};height:{_px(_num(s.get("h")))}">'
        )
    return (
        f'<div class="ma-fid" style="width:{_px(total)}">'
        f'<table class="ma-table ma-x" style="width:{_px(total)}"><colgroup>{cols}</colgroup>'
        f"{_fidelity_rows(payload)}</table>{''.join(pics)}</div>"
    )


def table_to_copy_html(payload: Dict[str, Any]) -> str:
    """
    '엑셀로 복사'할 때 클립보드에 넣을 HTML.

    1) 엑셀 원본 HTML이 있으면 그대로 — 엑셀이 서식·도형(화살표 등)을 원래 도형으로 되살린다.
    2) 없으면(값을 편집했거나 엑셀이 아닌 곳에서 온 표) 서식 표 + 도형은 그림으로 원래 칸에 넣는다.
    """
    from ._store import read_raw

    raw = read_raw(payload)
    if raw:
        return raw
    if has_shapes(payload):
        xw = [_num(w, 64) for w in payload.get("xw") or []]
        cols = "".join(f'<col width="{round(w)}" style="width:{_px(w)}">' for w in xw)
        body = (
            f'<table style="border-collapse:collapse;table-layout:fixed;width:{_px(sum(xw))}">'
            f"{cols}{_fidelity_rows(payload, shapes_in_cells=True)}</table>"
        )
        return (
            '<html xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
            'xmlns:x="urn:schemas-microsoft-com:office:excel" xmlns="http://www.w3.org/TR/REC-html40">'
            f"<body>{body}</body></html>"
        )
    body = _table_to_html(payload, wrap=False)
    return f"<html><body>{body}</body></html>"


_CELL_STYLE_RE = re.compile(r'<(td|th)([^>]*?) style="([^"]*)"')


def compact_styles(html: str) -> str:
    """
    칸마다 반복되는 style="..."을 공통 CSS 클래스로 묶는다.
    600행×150열 공정표는 같은 서식이 수만 번 반복돼서, 이렇게 하면 화면용 HTML이 몇 분의 1로 준다.
    (엑셀로 복사하는 HTML에는 쓰지 않는다 — 엑셀은 칸마다 적힌 서식이 가장 확실하다)
    """
    classes: Dict[str, str] = {}

    def sub(m: "re.Match[str]") -> str:
        style = m.group(3)
        name = classes.get(style)
        if name is None:
            name = classes[style] = f"z{len(classes):x}"
        return f'<{m.group(1)}{m.group(2)} class="{name}"'

    out = _CELL_STYLE_RE.sub(sub, html)
    if not classes:
        return html
    rules = "".join(
        ".ma-table ." + name + "{" + ";".join(f"{d.strip()} !important" for d in style.split(";") if d.strip()) + "}"
        for style, name in classes.items()
    )
    return f"<style>{rules}</style>{out}"


def table_to_html(payload: Dict[str, Any], caption: str = "", wrap: bool = True) -> str:
    return compact_styles(_table_to_html(payload, caption, wrap))


def _table_to_html(payload: Dict[str, Any], caption: str = "", wrap: bool = True) -> str:
    grid = payload.get("grid") or []
    widths = payload.get("widths") or []
    parts: List[str] = ['<div class="ma-wrap">'] if wrap else []
    if caption:
        parts.append(f'<div class="ma-cap">{_html.escape(caption)}</div>')
    if has_shapes(payload):
        parts.append(_fidelity_table(payload))
        parts.append("</div>" if wrap else "")
        return "".join(parts)
    parts.append('<table class="ma-table">')
    # 열 너비는 colgroup(고정 폭) 대신 셀의 min-width 로 준다.
    # 그래야 ① 엑셀에서 넓게 잡아둔 열은 그 폭을 유지하고
    #      ② 내용이 더 길면 표가 알아서 늘어나 한글이 어색하게 잘리지 않는다.
    width_done = set()
    for row in grid:
        parts.append("<tr>")
        for col, cell in enumerate(row):
            if cell is None:
                continue
            tag = "th" if cell.get("th") else "td"
            attrs = ""
            if cell.get("cs"):
                attrs += f' colspan="{int(cell["cs"])}"'
            if cell.get("rs"):
                attrs += f' rowspan="{int(cell["rs"])}"'
            style = _cell_style(cell)
            if not cell.get("cs") and col not in width_done and col < len(widths) and widths[col]:
                width_done.add(col)
                style = (style + ";" if style else "") + f"min-width:{int(widths[col])}px"
            if style:
                attrs += f' style="{style}"'
            text = _html.escape(str(cell.get("v", "")))
            parts.append(f"<{tag}{attrs}>{text}</{tag}>")
        parts.append("</tr>")
    parts.append("</table></div>" if wrap else "</table>")
    return "".join(parts)


def table_to_rows(payload: Dict[str, Any], fill_merged: bool = False) -> List[List[str]]:
    """
    2차원 문자열 배열로 편다.

    fill_merged=False (기본) — 병합 셀은 왼쪽 위 칸에만 값을 두고 나머지는 빈칸.
                               엑셀이 실제로 동작하는 방식이라, 다시 엑셀에 붙일 때 자연스럽다.
    fill_merged=True         — 병합 범위 전체에 같은 값을 채운다 (표를 데이터로 분석할 때).
    """
    grid = payload.get("grid") or []
    if not grid:
        return []
    ncols = max((len(r) for r in grid), default=0)
    out = [["" for _ in range(ncols)] for _ in grid]
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if cell is None:
                continue
            v = str(cell.get("v", ""))
            if not fill_merged:
                if c < ncols:
                    out[r][c] = v
                continue
            rs = int(cell.get("rs", 1) or 1)
            cs = int(cell.get("cs", 1) or 1)
            for i in range(rs):
                for j in range(cs):
                    if r + i < len(out) and c + j < ncols:
                        out[r + i][c + j] = v
    return out


def table_to_dataframe(payload: Dict[str, Any], header: bool = True):
    import pandas as pd

    rows = table_to_rows(payload, fill_merged=True)
    if not rows:
        return pd.DataFrame()
    if header and len(rows) > 1:
        cols, body = rows[0], rows[1:]
        seen: Dict[str, int] = {}
        uniq = []
        for i, c in enumerate(cols):
            name = c.strip() or f"열{i + 1}"
            if name in seen:
                seen[name] += 1
                name = f"{name}_{seen[name]}"
            else:
                seen[name] = 0
            uniq.append(name)
        return pd.DataFrame(body, columns=uniq)
    return pd.DataFrame(rows)


def table_to_tsv(payload: Dict[str, Any]) -> str:
    """엑셀·메모장에 그대로 붙일 수 있는 탭 구분 텍스트."""
    rows = table_to_rows(payload)
    return "\n".join(
        "\t".join(c.replace("\t", " ").replace("\r", "").replace("\n", " ") for c in row) for row in rows
    )


def apply_values(payload: Dict[str, Any], rows: List[List[str]]) -> Dict[str, Any]:
    """편집한 값을 그리드에 되돌려 넣는다 (서식·병합은 그대로 유지)."""
    grid = payload.get("grid") or []
    for r, row in enumerate(grid):
        if r >= len(rows):
            break
        for c, cell in enumerate(row):
            if cell is None or c >= len(rows[r]):
                continue
            new = rows[r][c]
            cell["v"] = "" if new is None else str(new)
    payload["grid"] = grid
    # 값을 바꿨으니 엑셀 원본 HTML은 더 이상 맞지 않는다 → 이후 복사는 서식 표 + 도형 그림으로
    payload.pop("raw", None)
    payload.pop("raw_file", None)
    return payload


def table_to_csv_bytes(payload: Dict[str, Any]) -> bytes:
    import csv

    buf = io.StringIO()
    writer = csv.writer(buf)
    for row in table_to_rows(payload):
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")  # 엑셀에서 한글 안 깨지게 BOM


def table_to_xlsx_bytes(payload: Dict[str, Any]) -> Optional[bytes]:
    """서식(배경색/굵기/병합/열너비)까지 살려 xlsx로. openpyxl 없으면 None."""
    from ._store import read_raw
    from ._xlsx import build_xlsx

    if payload.get("xw"):
        # 엑셀에서 붙여넣은 표: 원래 열 너비·행 높이·도형까지 담는다
        return build_xlsx(payload, read_raw(payload))
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except Exception:
        return None

    grid = payload.get("grid") or []
    widths = payload.get("widths") or []
    wb = Workbook()
    ws = wb.active
    ws.title = "붙여넣은 표"

    for r, row in enumerate(grid, start=1):
        for c, cell in enumerate(row, start=1):
            if cell is None:
                continue
            target = ws.cell(row=r, column=c, value=cell.get("v", ""))
            font_kw: Dict[str, Any] = {}
            if cell.get("b"):
                font_kw["bold"] = True
            if cell.get("i"):
                font_kw["italic"] = True
            if cell.get("u"):
                font_kw["underline"] = "single"
            if cell.get("fg"):
                font_kw["color"] = str(cell["fg"]).lstrip("#").upper()
            if cell.get("fs"):
                font_kw["size"] = cell["fs"]
            if font_kw:
                target.font = Font(**font_kw)
            if cell.get("bg"):
                rgb = str(cell["bg"]).lstrip("#").upper()
                if len(rgb) == 6:
                    target.fill = PatternFill("solid", fgColor=rgb)
            if cell.get("al") or cell.get("va"):
                al = cell.get("al")
                al = al if al in ("left", "center", "right", "justify") else None
                target.alignment = Alignment(horizontal=al, vertical=cell.get("va") or None, wrap_text=True)
            rs = int(cell.get("rs", 1) or 1)
            cs = int(cell.get("cs", 1) or 1)
            if rs > 1 or cs > 1:
                ws.merge_cells(start_row=r, start_column=c, end_row=r + rs - 1, end_column=c + cs - 1)

    for i, w in enumerate(widths, start=1):
        if w:
            ws.column_dimensions[get_column_letter(i)].width = max(6, min(80, float(w) / 7.0))

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


# --------------------------------------------------------------------------- #
# 블록 전체 → HTML (메모 통째로 내보내기)
# --------------------------------------------------------------------------- #
def _img_data_uri(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    mime = "image/png"
    if p.suffix.lower() in (".jpg", ".jpeg"):
        mime = "image/jpeg"
    elif p.suffix.lower() == ".gif":
        mime = "image/gif"
    elif p.suffix.lower() == ".webp":
        mime = "image/webp"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"


def block_to_html(block: Dict[str, Any], embed_images: bool = True) -> str:
    kind = block["kind"]
    cap = block.get("caption") or ""
    if kind == "table":
        return table_to_html(block["payload"], cap)
    if kind == "image":
        src = _img_data_uri(block["file_path"]) if embed_images else Path(block["file_path"]).name
        capline = f'<div class="ma-cap">{_html.escape(cap)}</div>' if cap else ""
        return f'<div class="ma-wrap">{capline}<img src="{src}" style="max-width:100%;border:1px solid #e3e5e9;border-radius:6px"></div>'
    if kind == "html":
        capline = f'<div class="ma-cap">{_html.escape(cap)}</div>' if cap else ""
        return f'<div class="ma-wrap">{capline}<div class="ma-rich">{sanitize_html(block["payload"].get("html", ""))}</div></div>'
    text = _html.escape(block["payload"].get("text", ""))
    return f'<div class="ma-wrap"><pre style="white-space:pre-wrap;font-family:inherit;margin:0">{text}</pre></div>'


def memo_to_html(title: str, body_text: str, blocks: List[Dict[str, Any]]) -> str:
    """메모 본문 + 첨부 전체를 하나의 HTML 문서로."""
    parts = [
        "<!doctype html><html lang='ko'><head><meta charset='utf-8'>",
        f"<title>{_html.escape(title)}</title>",
        TABLE_CSS,
        "<style>body{font-family:'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif;"
        "max-width:1100px;margin:32px auto;padding:0 20px;color:#111;background:#fff;line-height:1.7}"
        "h1{border-bottom:2px solid #ff4b4b;padding-bottom:8px}"
        ".memo-body{white-space:pre-wrap;margin-bottom:24px}</style></head><body>",
        f"<h1>{_html.escape(title)}</h1>",
        f"<div class='memo-body'>{_html.escape(body_text or '')}</div>",
    ]
    for b in blocks:
        parts.append(block_to_html(b, embed_images=True))
    parts.append("</body></html>")
    return "".join(parts)


def memo_to_markdown(title: str, body_text: str, blocks: List[Dict[str, Any]]) -> str:
    lines = [f"# {title}", "", body_text or "", ""]
    for b in blocks:
        cap = b.get("caption") or ""
        if b["kind"] == "table":
            rows = table_to_rows(b["payload"])
            if cap:
                lines.append(f"**{cap}**")
            if rows:
                lines.append("| " + " | ".join(x.replace("|", "\\|") for x in rows[0]) + " |")
                lines.append("|" + "---|" * len(rows[0]))
                for r in rows[1:]:
                    lines.append("| " + " | ".join(x.replace("|", "\\|").replace("\n", "<br>") for x in r) + " |")
            lines.append("")
        elif b["kind"] == "image":
            lines.append(f"![{cap or '이미지'}]({Path(b['file_path']).name})")
            lines.append("")
        elif b["kind"] == "html":
            lines.append(b["payload"].get("plain") or "")
            lines.append("")
        else:
            lines.append(b["payload"].get("text", ""))
            lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# AI·메모장용 텍스트 — 칸 색(막대)과 선·화살표(도형)를 글로 풀어 쓴다
# --------------------------------------------------------------------------- #
_NAMED = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "yellow": (255, 255, 0),
          "blue": (0, 0, 255), "green": (0, 128, 0), "silver": (192, 192, 192), "gray": (128, 128, 128)}


def _rgb(color: Any) -> Optional[tuple]:
    s = str(color or "").strip().lower()
    if not s or s in ("transparent", "none", "inherit", "windowtext", "auto"):
        return None
    m = re.match(r"#([0-9a-f]{6})$", s) or re.match(r"#([0-9a-f]{3})$", s)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.match(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([\d.]+))?", s)
    if m:
        if m.group(4) is not None and float(m.group(4)) == 0:
            return None
        return tuple(int(m.group(i)) for i in (1, 2, 3))
    return _NAMED.get(s)


def _color_name(rgb: tuple) -> str:
    import colorsys

    r, g, b = (v / 255 for v in rgb)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if s < 0.18 or l > 0.93 or l < 0.08:
        name = "검정" if l < 0.2 else "흰색" if l > 0.93 else "진회색" if l < 0.45 else "회색" if l < 0.75 else "연회색"
    else:
        d = h * 360
        name = ("빨강" if d < 15 or d >= 340 else "주황" if d < 40 else "노랑" if d < 65 else "연두" if d < 90
                else "초록" if d < 160 else "청록" if d < 195 else "하늘" if d < 215 else "파랑" if d < 250
                else "보라" if d < 290 else "분홍")
        if l > 0.75:
            name = "연" + name if not name.startswith("연") else name
        elif l < 0.3:
            name = "진" + name
    return f"{name}(#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X})"


def _col_letter(c: int) -> str:
    s = ""
    c += 1
    while c:
        c, rem = divmod(c - 1, 26)
        s = chr(65 + rem) + s
    return s


def table_to_ai_text(payload: Dict[str, Any]) -> str:
    """
    글자만 받는 곳(AI 채팅·메모장·카톡)에 붙여도 공정표가 읽히도록,
    칸 색으로 그린 막대와 선·화살표 도형을 '어느 행, 어느 날짜(열)부터 어디까지'로 풀어 쓴 텍스트.
    """
    grid = payload.get("grid") or []
    if not grid:
        return table_to_tsv(payload)
    plain = table_to_rows(payload)
    full = table_to_rows(payload, fill_merged=True)
    nrows, ncols = len(full), max((len(r) for r in full), default=0)

    # 칸마다 그 칸을 덮는 셀(병합 포함)의 배경색
    bg: List[List[Optional[tuple]]] = [[None] * ncols for _ in range(nrows)]
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if cell is None:
                continue
            rgb = _rgb(cell.get("bg"))
            if rgb is None or min(rgb) >= 250:
                continue
            for i in range(int(cell.get("rs", 1) or 1)):
                for j in range(int(cell.get("cs", 1) or 1)):
                    if r + i < nrows and c + j < ncols:
                        bg[r + i][c + j] = rgb

    # 머리행: 위쪽 15행 중 칸이 대부분 차 있는 행(연·월·일·D-day 줄)
    def filled(r: int) -> int:
        return sum(1 for v in full[r] if v.strip())

    hdr = [r for r in range(min(15, nrows)) if ncols and filled(r) >= 0.6 * ncols]
    # 날짜 열 시작: 머리행 중 글자가 가장 많은 줄(대개 '일' 줄)에서 처음 값이 나오는 열
    c0 = 0
    if hdr:
        cnt = {r: sum(1 for v in plain[r] if v.strip()) for r in hdr}
        best = max(cnt.values())
        # 제목칸(공종·작업명 등)이 함께 든 첫 머리행보다, 날짜만 든 아래쪽 머리행이 기준으로 맞다
        day = max(r for r in hdr if cnt[r] >= 0.9 * best)
        c0 = next((c for c, v in enumerate(plain[day]) if v.strip()), 0)
    body0 = (max(hdr) + 1) if hdr else 0

    def col_label(c: int) -> str:
        parts: List[str] = []
        for r in hdr:
            v = full[r][c].strip() if c < len(full[r]) else ""
            if v and set(v) != {"#"} and v not in parts:  # '##'(칸이 좁아 엑셀이 못 보여준 값)은 뺀다
                parts.append(v)
        return _col_letter(c) + ("(" + " ".join(parts) + ")" if parts else "")

    def row_label(r: int) -> str:
        parts: List[str] = []
        for c in range(min(c0, ncols)):
            v = full[r][c].strip()
            if v and v not in parts:
                parts.append(v)
        return f"{r + 1}행" + (" " + " / ".join(parts) if parts else "")

    # 주말·공휴일처럼 열 전체를 칠한 색은 막대가 아니다
    col_bg = set()
    nbody = max(1, nrows - body0)
    for c in range(c0, ncols):
        cnt: Dict[tuple, int] = {}
        for r in range(body0, nrows):
            if bg[r][c]:
                cnt[bg[r][c]] = cnt.get(bg[r][c], 0) + 1
        for rgb, n in cnt.items():
            if n >= 0.6 * nbody:
                col_bg.add((c, rgb))

    bars: List[str] = []
    span = max(1, ncols - c0)
    for r in range(body0, nrows):
        c = c0
        while c < ncols:
            rgb = bg[r][c]
            if not rgb or (c, rgb) in col_bg:
                c += 1
                continue
            e = c
            while e + 1 < ncols and bg[r][e + 1] == rgb:
                e += 1
            if e - c + 1 < 0.9 * span:  # 행 전체를 칠한 것(구분 줄)은 막대가 아니다
                words = [plain[r][k].strip() for k in range(c, e + 1) if plain[r][k].strip()]
                txt = (" | 글자: " + " ".join(words)) if words else ""
                bars.append(f"- {row_label(r)} | {_color_name(rgb)} 막대 {col_label(c)} ~ {col_label(e)} "
                            f"({e - c + 1}칸){txt}")
            c = e + 1

    lines: List[str] = []
    for i, v in enumerate(payload.get("vml") or payload.get("shapes") or []):
        x, y, w, h = (_num(v.get(k)) for k in ("x", "y", "w", "h"))
        a, b = _cell_at(payload, x + 1, y + 1), _cell_at(payload, x + max(w - 1, 0), y + max(h - 1, 0))
        if not a or not b:
            continue
        kind = ("가로선" if a[0] == b[0] or h <= 6 else "세로선" if a[1] == b[1] or w <= 6
                else "대각선·꺾은선(상자 범위)")
        where = (f"{a[0] + 1}행 {col_label(a[1])}" if a == b else
                 f"{a[0] + 1}행 {col_label(a[1])} → {b[0] + 1}행 {col_label(b[1])}")
        lines.append(f"- 도형{i + 1}: {kind} {where}  ({row_label(a[0])})")

    out = [f"[엑셀 표 {nrows}행 × {ncols}열]",
           "※ 아래 '막대'는 엑셀에서 칸 색으로 칠한 공정 막대, '선·화살표'는 엑셀 도형입니다. "
           "열 이름 괄호 안은 그 열의 머리행 값(연·월·일·D-day 등)입니다."]
    if bars:
        out += ["", f"[막대 {len(bars)}개]"] + bars
    if lines:
        out += ["", f"[선·화살표 {len(lines)}개] (방향 표시는 없음 — 시작·끝 칸만)"] + lines
    out += ["", "[표 본문 — 탭 구분]", table_to_tsv(payload)]
    return "\n".join(out)
