"""
표 블록 → 원본에 가까운 엑셀 파일(.xlsx).

클립보드로 엑셀에 붙여넣으면 엑셀이 '열 너비'를 가져오지 않아서 공정표처럼 칸이 좁은 표는 모양이 무너진다.
그래서 파일로 만든다:
  - 열 너비·행 높이: 붙여넣을 때 잰 엑셀 원래 크기(xw/xh, px)
  - 서식: 배경색·글자색·굵게·기울임·밑줄·정렬·줄바꿈·테두리·글자 크기·병합
  - 도형(선·화살표·상자 등): 엑셀이 HTML 안에 넣어 준 도형 원본(o:gfxdata = DrawingML)을 그대로 꺼내
    원래 자리에 '엑셀 도형'으로 다시 넣는다 (그림이 아님 — 선 굵기·색·화살촉 그대로, 편집 가능)
"""

from __future__ import annotations

import base64
import io
import re
import zipfile
from typing import Any, Dict, List, Optional, Tuple

EMU_PER_PX = 9525

_NUM_RE = re.compile(r"^-?(0|[1-9]\d{0,14})(\.\d+)?$")
_BORDER_RE = re.compile(r"(\d+)px\s+(\w+)\s+(#[0-9a-fA-F]{6})")


# --------------------------------------------------------------------------- #
# 1) 표 (openpyxl)
# --------------------------------------------------------------------------- #
def _side(spec: Optional[str]):
    from openpyxl.styles import Side

    if not spec:
        return None
    m = _BORDER_RE.search(spec)
    if not m:
        return Side(style="thin")
    w, st, col = int(m.group(1)), m.group(2).lower(), m.group(3).lstrip("#").upper()
    if st == "double":
        style = "double"
    elif st == "dashed":
        style = "mediumDashed" if w >= 2 else "dashed"
    elif st == "dotted":
        style = "dotted"
    else:
        style = "thick" if w >= 3 else "medium" if w == 2 else "thin"
    return Side(style=style, color=col)


def _build_sheet(payload: Dict[str, Any]):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill
    from openpyxl.utils import get_column_letter

    grid = payload.get("grid") or []
    xw = payload.get("xw") or []
    xh = payload.get("xh") or []
    widths = payload.get("widths") or []

    wb = Workbook()
    # 한국어 엑셀 기본 글꼴 — 열 너비 1 = 6pt 로 원본과 같은 폭이 된다
    wb._named_styles["Normal"].font = Font(name="맑은 고딕", size=11)
    ws = wb.active
    ws.title = "붙여넣은 표"
    ws.sheet_view.showGridLines = True

    cache: Dict[Tuple, Any] = {}

    def cached(key: Tuple, make):
        obj = cache.get(key)
        if obj is None:
            obj = cache[key] = make()
        return obj

    for r, row in enumerate(grid, start=1):
        for c, cell in enumerate(row, start=1):
            if cell is None:
                continue
            v: Any = cell.get("v", "")
            if isinstance(v, str) and _NUM_RE.match(v.strip() or "x"):
                try:
                    v = int(v) if "." not in v else float(v)
                except Exception:
                    pass
            target = ws.cell(row=r, column=c, value=v if v != "" else None)

            fk = (bool(cell.get("b")), bool(cell.get("i")), bool(cell.get("u")),
                  str(cell.get("fg") or "").lstrip("#").upper(), cell.get("xf") or 11)
            target.font = cached(("f",) + fk, lambda: Font(
                name="맑은 고딕", size=fk[4], bold=fk[0], italic=fk[1],
                underline="single" if fk[2] else None, color=fk[3] if len(fk[3]) == 6 else None))
            bg = str(cell.get("bg") or "").lstrip("#").upper()
            if len(bg) == 6:
                target.fill = cached(("bg", bg), lambda: PatternFill("solid", fgColor=bg))
            al = cell.get("al")
            al = al if al in ("left", "center", "right", "justify") else None
            va = {"top": "top", "bottom": "bottom"}.get(cell.get("va") or "", "center")
            wrap = bool(cell.get("wr"))
            target.alignment = cached(("al", al, va, wrap), lambda: Alignment(horizontal=al, vertical=va, wrap_text=wrap))
            bk = tuple(cell.get(k) or "" for k in ("bt", "br", "bb", "bl"))
            if any(bk):
                target.border = cached(("bd",) + bk, lambda: Border(
                    top=_side(bk[0]), right=_side(bk[1]), bottom=_side(bk[2]), left=_side(bk[3])))
            rs = int(cell.get("rs", 1) or 1)
            cs = int(cell.get("cs", 1) or 1)
            if rs > 1 or cs > 1:
                ws.merge_cells(start_row=r, start_column=c, end_row=r + rs - 1, end_column=c + cs - 1)

    xwc = payload.get("xwc") or []
    src = [float(w or 64) for w in xw] or [float(w or 64) for w in widths]
    stored: List[float] = []
    for i, px in enumerate(src):
        # 엑셀이 적어 준 원래 열 너비 값(mso-width-alt/256)이 있으면 그대로, 없으면 px/8 (= px×0.75pt ÷ 6pt)
        w = float(xwc[i]) if i < len(xwc) and xwc[i] else max(0.5, px) / 8.0
        stored.append(w)
        ws.column_dimensions[get_column_letter(i + 1)].width = round(w, 4)
    for i, px in enumerate(xh, start=1):
        ws.row_dimensions[i].height = round(float(px or 20) * 0.75, 2)
    # 엑셀에서 실제로 그려질 칸 크기(px) — 열 너비 1 = 6pt = 8px
    col_px = [w * 8.0 for w in stored]
    return wb, col_px, [float(h or 20) for h in xh]


# --------------------------------------------------------------------------- #
# 2) 도형 (o:gfxdata → DrawingML)
# --------------------------------------------------------------------------- #
_VML_TAG_RE = re.compile(r"<v:\w+\b[^>]*?o:gfxdata\s*=\s*\"([^\"]+)\"", re.S)
_XMLNS_RE = re.compile(r'\sxmlns:(\w+)="([^"]+)"')
_STRUCT = ("sp", "cxnSp", "grpSp", "pic", "nvSpPr", "nvCxnSpPr", "nvGrpSpPr", "nvPicPr", "spPr", "grpSpPr", "style",
           "cNvPr", "cNvSpPr", "cNvCxnSpPr", "cNvGrpSpPr", "cNvPicPr")


def _gfx_items(raw: str) -> List[Dict[str, Any]]:
    """엑셀 원본 HTML에서 도형마다 DrawingML 조각·위치·그림 파일을 꺼낸다 (문서 순서 = 붙여넣을 때 잰 vml 순서)."""
    out: List[Dict[str, Any]] = []
    for m in _VML_TAG_RE.finditer(raw):
        item: Dict[str, Any] = {"ok": False}
        out.append(item)
        try:
            z = zipfile.ZipFile(io.BytesIO(base64.b64decode(re.sub(r"\s", "", m.group(1)))))
            xml = z.read("clipboard/drawings/drawing1.xml").decode("utf-8")
            rels: Dict[str, bytes] = {}
            names = set(z.namelist())
            if "clipboard/drawings/_rels/drawing1.xml.rels" in names:
                rx = z.read("clipboard/drawings/_rels/drawing1.xml.rels").decode("utf-8")
                for rel in re.findall(r"<Relationship[^>]*>", rx):
                    rid = re.search(r'Id="([^"]+)"', rel)
                    target = re.search(r'Target="([^"]+)"', rel)
                    if not rid or not target or not re.search(r'Type="[^"]*/image"', rel):
                        continue  # 그림만 옮긴다 (테마 등은 통합 문서 것을 쓴다)
                    rid, target = rid.group(1), target.group(1)
                    path = "clipboard/" + target.replace("../", "")
                    if path in names:
                        rels[rid] = (path, z.read(path))
            lc = re.search(r"<lc:lockedCanvas\b([^>]*)>(.*)</lc:lockedCanvas>", xml, re.S)
            if not lc:
                continue
            inner = lc.group(2)
            ns = dict(_XMLNS_RE.findall(xml.split("<lc:lockedCanvas", 1)[0] + lc.group(1)))
            grp = re.match(r"\s*<a:nvGrpSpPr>.*?</a:nvGrpSpPr>\s*<a:grpSpPr>(.*?)</a:grpSpPr>(.*)$", inner, re.S)
            if not grp:
                continue
            off = re.search(r'<a:off x="(-?\d+)" y="(-?\d+)"/>', grp.group(1))
            ext = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"/>', grp.group(1))
            if not off or not ext:
                continue
            item.update(ok=True, x=int(off.group(1)), y=int(off.group(2)), cx=int(ext.group(1)), cy=int(ext.group(2)),
                        children=grp.group(2), ns=ns, media=rels)
        except Exception:
            continue
    return out


def _convert_shapes(children: str) -> Tuple[str, int]:
    """lockedCanvas 안의 a:도형들 → 시트 도형(xdr:). (변환한 문자열, 도형 수)"""
    # 차트·스마트아트(graphicFrame)는 별도 파트가 필요해서 뺀다
    children = re.sub(r"<a:graphicFrame\b.*?</a:graphicFrame>", "", children, flags=re.S)
    # 다른 도형과의 연결 정보는 같이 오지 않으므로 뺀다 (선 모양은 그대로)
    children = re.sub(r"<a:(stCxn|endCxn)\b[^>]*/>", "", children)

    def fix_sp(m: "re.Match[str]") -> str:
        body = m.group(0)
        tx = re.search(r"<a:txSp>\s*<a:txBody>(.*?)</a:txBody>.*?</a:txSp>", body, re.S)
        if tx:
            body = body.replace(tx.group(0), "")
            txb = f"<xdr:txBody>{tx.group(1)}</xdr:txBody>"
            if "</a:style>" in body:
                body = body.replace("</a:style>", "</a:style>" + txb, 1)
            else:
                body = body[: body.rfind("</a:sp>")] + txb + "</a:sp>"
        return body

    children = re.sub(r"<a:sp>.*?</a:sp>|<a:sp\s[^>]*>.*?</a:sp>", fix_sp, children, flags=re.S)
    # 그림 도형의 blipFill 은 xdr: (도형 채우기용 a:blipFill 은 그대로)
    children = children.replace("</a:nvPicPr><a:blipFill", "</a:nvPicPr><xdr:blipFill")
    children = re.sub(r"(<xdr:blipFill\b.*?)</a:blipFill>", r"\1</xdr:blipFill>", children, flags=re.S)
    for name in _STRUCT:
        children = re.sub(rf"<a:{name}([\s>/])", rf"<xdr:{name}\1", children)
        children = children.replace(f"</a:{name}>", f"</xdr:{name}>")
    n = len(re.findall(r"<xdr:(sp|cxnSp|pic)[\s>]", children))
    return children, n


def _pads(children: str, extra_x: float, extra_y: float) -> Tuple[float, float]:
    """
    VML 그림 상자가 도형보다 큰 만큼(extra, px) 중 '왼쪽·위쪽' 몫.
    선 굵기는 양쪽에 반씩, 화살촉은 화살촉이 달린 끝 쪽에만 붙는다.
    """
    def half(e: float) -> Tuple[float, float]:
        return e / 2, e / 2

    shapes = re.findall(r"<a:(?:cxnSp|sp)\b", children)
    if len(shapes) != 1:
        return half(extra_x)[0], half(extra_y)[0]
    xf = re.search(r"<a:xfrm\b([^>]*)>", children)
    attrs = xf.group(1) if xf else ""
    flip_h = 'flipH="1"' in attrs
    flip_v = 'flipV="1"' in attrs
    lw_m = re.search(r'<a:ln\b[^>]*\bw="(\d+)"', children)
    lw = (int(lw_m.group(1)) if lw_m else 9525) / EMU_PER_PX
    head = bool(re.search(r'<a:headEnd\b[^>]*type="(?!none)', children))   # 시작점 장식
    tail = bool(re.search(r'<a:tailEnd\b[^>]*type="(?!none)', children))   # 끝점 장식

    def lead(extra: float, flipped: bool) -> float:
        base = min(extra / 2, lw / 2)
        arrow = max(0.0, extra - 2 * base)
        # 뒤집히지 않았으면 시작점이 왼쪽(위쪽), 끝점이 오른쪽(아래쪽)
        start_side_has = head
        end_side_has = tail
        lead_has = end_side_has if flipped else start_side_has
        other_has = start_side_has if flipped else end_side_has
        if lead_has and other_has:
            return base + arrow / 2
        if lead_has:
            return base + arrow
        if other_has:
            return base
        return extra / 2

    # 그 방향 길이가 화살촉보다 짧으면(세로선의 가로 방향 등) 화살촉이 양쪽에 고르게 퍼진다
    ext = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"/>', children)
    gx, gy = ((int(ext.group(1)) / EMU_PER_PX, int(ext.group(2)) / EMU_PER_PX) if ext else (0.0, 0.0))
    px_ = extra_x / 2 if gx < extra_x else lead(extra_x, flip_h)
    py_ = extra_y / 2 if gy < extra_y else lead(extra_y, flip_v)
    return px_, py_


def _shift_first_off(xml: str, dx: int, dy: int) -> str:
    def sub(m: "re.Match[str]") -> str:
        return f'<a:off x="{int(m.group(1)) + dx}" y="{int(m.group(2)) + dy}"/>'
    return re.sub(r'<a:off x="(-?\d+)" y="(-?\d+)"/>', sub, xml, count=1)


def _cell_pos(edges_px: List[float], emu: int) -> Tuple[int, int]:
    """시트 좌표(EMU) → (0부터 센 칸 번호, 칸 안 오프셋 EMU)."""
    acc = 0
    for i, px in enumerate(edges_px):
        size = int(round(px * EMU_PER_PX))
        if emu < acc + size:
            return i, max(0, emu - acc)
        acc += size
    if not edges_px:
        return 0, max(0, emu)
    return len(edges_px) - 1, int(round(edges_px[-1] * EMU_PER_PX))


def _drawing_xml(payload: Dict[str, Any], raw: str, col_px: List[float], row_px: List[float]):
    """(drawing1.xml 문자열, [(rId, 경로, bytes)], 도형 수) — 도형이 없으면 None."""
    items = _gfx_items(raw)
    vml = payload.get("vml") or []
    if not items or not any(i.get("ok") for i in items):
        return None

    col_left = [0]
    for px in col_px:
        col_left.append(col_left[-1] + int(round(px * EMU_PER_PX)))
    row_top = [0]
    for px in row_px:
        row_top.append(row_top[-1] + int(round(px * EMU_PER_PX)))

    def place(c: int, r: int, dx: int, dy: int) -> Tuple[int, int, int, int]:
        """칸(c, r) 왼쪽 위에서 (dx, dy) EMU 떨어진 점 → 실제로 들어가는 칸과 칸 안 오프셋."""
        x = col_left[min(max(c, 0), len(col_px))] + dx
        y = row_top[min(max(r, 0), len(row_px))] + dy
        cc, co = _cell_pos(col_px, max(0, x))
        rr, ro = _cell_pos(row_px, max(0, y))
        return cc, co, rr, ro

    ns = {"xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
          "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    anchors: List[str] = []
    media: List[Tuple[str, str, bytes]] = []
    next_id = [2]
    count = 0
    for idx, it in enumerate(items):
        if not it.get("ok"):
            continue
        v = vml[idx] if idx < len(vml) else {}
        for k, uri in it["ns"].items():
            if k not in ("lc",) and k not in ns:
                ns[k] = uri
        body, n = _convert_shapes(it["children"])
        if not n:
            continue
        # 그림이 들어간 도형: 그림 파일을 같이 옮기고 관계 번호를 새로 매긴다
        for rid, (path, data) in (it.get("media") or {}).items():
            new_rid = f"rIdM{len(media) + 1}"
            ext = path.rsplit(".", 1)[-1].lower()
            media.append((new_rid, f"image_ma{len(media) + 1}.{ext}", data))
            body = body.replace(f'r:embed="{rid}"', f'r:embed="{new_rid}"')
        # 고유 번호
        def renum(m: "re.Match[str]") -> str:
            next_id[0] += 1
            return f'<xdr:cNvPr id="{next_id[0]}"'
        body = re.sub(r'<xdr:cNvPr id="\d+"', renum, body)

        # 도형은 '원래 칸 + 칸 안 위치'로 놓는다 → 열 너비가 조금 달라도 칸을 따라간다.
        # VML 상자는 화살촉·선 굵기만큼 도형보다 조금 크므로 가운데를 맞춘다.
        gw, gh = it["cx"] / EMU_PER_PX, it["cy"] / EMU_PER_PX
        px_, py_ = _pads(it["children"], max(0.0, float(v.get("w", 0)) - gw), max(0.0, float(v.get("h", 0)) - gh))
        if v.get("c") is not None and v.get("r") is not None:
            dx = (float(v.get("mx", 0)) + px_) * EMU_PER_PX
            dy = (float(v.get("my", 0)) + py_) * EMU_PER_PX
            fc, fco, fr, fro = place(int(v["c"]), int(v["r"]), int(dx), int(dy))
        else:
            fx = (float(v.get("x", 0)) + px_) * EMU_PER_PX
            fy = (float(v.get("y", 0)) + py_) * EMU_PER_PX
            fc, fco, fr, fro = place(0, 0, int(fx), int(fy))
        nx = col_left[fc] + fco
        ny = row_top[fr] + fro
        if n == 1 and len(re.findall(r"<xdr:(sp|cxnSp|pic|grpSp)[\s>]", body)) == 1:
            shape = _shift_first_off(body, nx - it["x"], ny - it["y"])
        else:
            next_id[0] += 1
            shape = (
                f'<xdr:grpSp><xdr:nvGrpSpPr><xdr:cNvPr id="{next_id[0]}" name="그룹 {next_id[0]}"/>'
                f"<xdr:cNvGrpSpPr/></xdr:nvGrpSpPr><xdr:grpSpPr><a:xfrm>"
                f'<a:off x="{nx}" y="{ny}"/><a:ext cx="{it["cx"]}" cy="{it["cy"]}"/>'
                f'<a:chOff x="{it["x"]}" y="{it["y"]}"/><a:chExt cx="{it["cx"]}" cy="{it["cy"]}"/>'
                f"</a:xfrm></xdr:grpSpPr>{body}</xdr:grpSp>"
            )
        # 시작 칸 + 크기(ext): 열 너비가 조금 달라도 도형 크기는 원본 그대로
        anchors.append(
            "<xdr:oneCellAnchor>"
            f"<xdr:from><xdr:col>{fc}</xdr:col><xdr:colOff>{fco}</xdr:colOff><xdr:row>{fr}</xdr:row><xdr:rowOff>{fro}</xdr:rowOff></xdr:from>"
            f'<xdr:ext cx="{it["cx"]}" cy="{it["cy"]}"/>'
            f"{shape}<xdr:clientData/></xdr:oneCellAnchor>"
        )
        count += n
    if not anchors:
        return None
    decl = " ".join(f'xmlns:{k}="{v}"' for k, v in ns.items())
    xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<xdr:wsDr {decl}>{"".join(anchors)}</xdr:wsDr>'
    return xml, media, count


def _inject_drawing(xlsx: bytes, drawing: str, media: List[Tuple[str, str, bytes]]) -> bytes:
    """openpyxl이 만든 파일에 도형 파트(xl/drawings/drawing1.xml)를 끼워 넣는다."""
    src = zipfile.ZipFile(io.BytesIO(xlsx))
    out = io.BytesIO()
    dst = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    names = src.namelist()
    sheet = "xl/worksheets/sheet1.xml"
    sheet_rels = "xl/worksheets/_rels/sheet1.xml.rels"
    for name in names:
        data = src.read(name)
        if name == sheet:
            text = data.decode("utf-8")
            if "<drawing " not in text:
                tag = '<drawing xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rIdMaDr"/>'
                for before in ("<legacyDrawing", "<tableParts", "<extLst", "</worksheet>"):
                    i = text.find(before)
                    if i >= 0:
                        text = text[:i] + tag + text[i:]
                        break
            data = text.encode("utf-8")
        elif name == sheet_rels:
            text = data.decode("utf-8").replace(
                "</Relationships>",
                '<Relationship Id="rIdMaDr" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
                'Target="../drawings/drawing_ma1.xml"/></Relationships>')
            data = text.encode("utf-8")
        elif name == "[Content_Types].xml":
            text = data.decode("utf-8")
            add = ('<Override PartName="/xl/drawings/drawing_ma1.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>')
            for ext in sorted({m[1].rsplit(".", 1)[-1] for m in media}):
                if f'Extension="{ext}"' not in text:
                    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
                            "emf": "image/x-emf", "wmf": "image/x-wmf"}.get(ext, "application/octet-stream")
                    add += f'<Default Extension="{ext}" ContentType="{mime}"/>'
            data = text.replace("</Types>", add + "</Types>").encode("utf-8")
        dst.writestr(name, data)
    if sheet_rels not in names:
        dst.writestr(sheet_rels, (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdMaDr" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
            'Target="../drawings/drawing_ma1.xml"/></Relationships>'))
    dst.writestr("xl/drawings/drawing_ma1.xml", drawing)
    if media:
        rels = "".join(
            f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            f'Target="../media/{fname}"/>' for rid, fname, _ in media)
        dst.writestr("xl/drawings/_rels/drawing_ma1.xml.rels", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>'))
        for _, fname, data in media:
            dst.writestr(f"xl/media/{fname}", data)
    dst.close()
    return out.getvalue()


def build_xlsx(payload: Dict[str, Any], raw: str = "") -> Optional[bytes]:
    """표 블록 → .xlsx 바이트. openpyxl 이 없으면 None."""
    try:
        wb, col_px, row_px = _build_sheet(payload)
    except ImportError:
        return None
    bio = io.BytesIO()
    wb.save(bio)
    data = bio.getvalue()
    if raw and row_px and col_px and "gfxdata" in raw:
        try:
            built = _drawing_xml(payload, raw, col_px, row_px)
            if built:
                data = _inject_drawing(data, built[0], built[1])
        except Exception:
            pass  # 도형을 못 넣어도 표는 그대로 준다
    return data
