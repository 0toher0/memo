"""memo_attach 저장소 — SQLite(메타/표/서식텍스트) + 파일(이미지)."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_DB_PATH = Path("memo_data") / "attachments.db"
_FILES_DIR = Path("memo_data") / "files"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS blocks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    memo_id     TEXT    NOT NULL,
    ord         INTEGER NOT NULL DEFAULT 0,
    kind        TEXT    NOT NULL,          -- table | image | html | text
    caption     TEXT    NOT NULL DEFAULT '',
    payload     TEXT,                      -- JSON (table/html/text)
    file_path   TEXT,                      -- 이미지 파일 경로
    created_at  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_blocks_memo ON blocks(memo_id, ord, id);
"""

_MIME_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}


# --------------------------------------------------------------------------- #
# 설정
# --------------------------------------------------------------------------- #
def configure(db_path: str | Path | None = None, files_dir: str | Path | None = None) -> None:
    """저장 위치를 바꾼다. 앱 시작 시 1회만 호출하면 된다."""
    global _DB_PATH, _FILES_DIR
    if db_path is not None:
        _DB_PATH = Path(db_path)
    if files_dir is not None:
        _FILES_DIR = Path(files_dir)
    _init()


def db_path() -> Path:
    return _DB_PATH


def files_dir() -> Path:
    return _FILES_DIR


def _connect() -> sqlite3.Connection:
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


_initialized = False


def _init() -> None:
    global _initialized
    _FILES_DIR.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript(_SCHEMA)
    _initialized = True


def _ensure() -> None:
    if not _initialized:
        _init()


# --------------------------------------------------------------------------- #
# CRUD
# --------------------------------------------------------------------------- #
def _next_ord(conn: sqlite3.Connection, memo_id: str) -> int:
    row = conn.execute("SELECT COALESCE(MAX(ord), -1) AS m FROM blocks WHERE memo_id = ?", (memo_id,)).fetchone()
    return int(row["m"]) + 1


def _save_data_url(data_url: str) -> Optional[tuple]:
    """data:URL 이미지를 파일로 저장하고 (경로, mime)을 돌려준다."""
    m = re.match(r"^data:([^;]+);base64,(.*)$", data_url or "", re.S)
    if not m:
        return None
    mime, b64 = m.group(1), m.group(2)
    ext = _MIME_EXT.get(mime.lower(), ".png")
    _FILES_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}{ext}"
    target = _FILES_DIR / name
    target.write_bytes(base64.b64decode(b64))
    return str(target), mime


def _save_text(text: str, suffix: str) -> str:
    _FILES_DIR.mkdir(parents=True, exist_ok=True)
    target = _FILES_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}{suffix}"
    # newline="" — 줄바꿈을 바꾸지 않는다. 바꾸면 엑셀 도형 데이터(o:gfxdata)의 \r\n 이 \r\r\n 이 되어 엑셀이 일부 도형을 그림으로 넣는다(실측 298개 중 104개)
    target.write_text(text, encoding="utf-8", newline="")
    return str(target)


def read_raw(payload: Dict[str, Any]) -> str:
    """표 블록의 엑셀 원본 HTML (없으면 빈 문자열)."""
    if payload.get("raw"):
        return payload["raw"]
    p = payload.get("raw_file")
    if p and Path(p).exists():
        try:
            with open(p, encoding="utf-8", newline="") as fh:  # 원본 줄바꿈 그대로
                return fh.read()
        except Exception:
            return ""
    return ""


def _remove_block_files(block_id: int, file_path: Optional[str], payload_text: Optional[str]) -> None:
    """블록에 딸린 파일(그림·엑셀 원본·화면용 캐시)을 지운다."""
    paths = [file_path] if file_path else []
    try:
        raw_file = (json.loads(payload_text) if payload_text else {}).get("raw_file")
        if raw_file:
            paths.append(raw_file)
    except Exception:
        pass
    paths += [str(x) for x in _FILES_DIR.glob(f"blk{block_id}_*")]
    for x in paths:
        try:
            Path(x).unlink(missing_ok=True)
        except Exception:
            pass


def add_block(memo_id: str, value: Dict[str, Any]) -> Optional[int]:
    """붙여넣기 컴포넌트가 돌려준 값을 블록으로 저장하고 id를 반환."""
    _ensure()
    kind = value.get("kind")
    if kind not in ("table", "image", "html", "text"):
        return None

    payload: Optional[str] = None
    file_path: Optional[str] = None

    if kind == "image":
        saved = _save_data_url(value.get("data") or "")
        if not saved:
            return None
        file_path, mime = saved
        payload = json.dumps(
            {"mime": mime, "w": value.get("w"), "h": value.get("h"), "bytes": value.get("bytes")},
            ensure_ascii=False,
        )
    elif kind == "table":
        data: Dict[str, Any] = {
            "grid": value.get("grid") or [],
            "widths": value.get("widths") or [],
            "rows": value.get("rows"),
            "cols": value.get("cols"),
            "plain": value.get("plain") or "",
        }
        # 엑셀 도형(화살표 등): 자리·잘라낸 그림 + 엑셀 원래 열 너비/행 높이
        if value.get("shapes"):
            data["shapes"] = value["shapes"]
        if value.get("xw"):
            data["xw"] = value.get("xw") or []
            data["xh"] = value.get("xh") or []
            if value.get("xwc"):
                data["xwc"] = value["xwc"]
        # 엑셀 도형 원본(o:gfxdata)의 표 안 위치 — .xlsx 내려받기에서 도형을 제자리에 놓는다
        if value.get("vml"):
            data["vml"] = value["vml"]
        # 엑셀 원본 HTML — 다시 복사할 때 도형까지 원래대로 되살리는 데 쓴다.
        # 공정표처럼 크면 수 MB라 DB가 아니라 파일로 둔다 (화면을 그릴 때마다 읽지 않게)
        if value.get("raw"):
            data["raw_file"] = _save_text(value["raw"], "_raw.html")
        # 엑셀이 함께 넣어준 '범위 전체 그림'(원본 모습 그대로) → 파일로 보관
        if value.get("snap"):
            saved = _save_data_url(value["snap"])
            if saved:
                file_path = saved[0]
                data["snap"] = {"w": value.get("snapW"), "h": value.get("snapH")}
        payload = json.dumps(data, ensure_ascii=False)
    elif kind == "html":
        payload = json.dumps({"html": value.get("html") or "", "plain": value.get("plain") or ""}, ensure_ascii=False)
    else:  # text
        payload = json.dumps({"text": value.get("text") or ""}, ensure_ascii=False)

    with _connect() as conn:
        ordv = _next_ord(conn, memo_id)
        cur = conn.execute(
            "INSERT INTO blocks (memo_id, ord, kind, caption, payload, file_path, created_at)"
            " VALUES (?, ?, ?, '', ?, ?, ?)",
            (memo_id, ordv, kind, payload, file_path, datetime.now().isoformat(timespec="seconds")),
        )
        return int(cur.lastrowid)


def _row_to_block(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        payload = json.loads(row["payload"]) if row["payload"] else {}
    except Exception:
        payload = {}
    return {
        "id": int(row["id"]),
        # 내용이 바뀔 때만 달라지는 값 — 큰 표의 화면용 파일 캐시 이름에 쓴다
        "rev": hashlib.sha1(((row["payload"] or "") + (row["file_path"] or "")).encode("utf-8")).hexdigest()[:12],
        "memo_id": row["memo_id"],
        "ord": int(row["ord"]),
        "kind": row["kind"],
        "caption": row["caption"] or "",
        "payload": payload,
        "file_path": row["file_path"],
        "created_at": row["created_at"],
    }


def list_blocks(memo_id: str) -> List[Dict[str, Any]]:
    _ensure()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM blocks WHERE memo_id = ? ORDER BY ord ASC, id ASC", (memo_id,)
        ).fetchall()
    return [_row_to_block(r) for r in rows]


def count_blocks(memo_id: str) -> int:
    _ensure()
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM blocks WHERE memo_id = ?", (memo_id,)).fetchone()
    return int(row["c"])


def counts_by_memo() -> Dict[str, int]:
    """{메모ID: 첨부 개수} — 사이드바 배지 등에 쓰기 좋다."""
    _ensure()
    with _connect() as conn:
        rows = conn.execute("SELECT memo_id, COUNT(*) AS c FROM blocks GROUP BY memo_id").fetchall()
    return {r["memo_id"]: int(r["c"]) for r in rows}


def update_payload(block_id: int, payload: Dict[str, Any]) -> None:
    """표 내용을 편집했을 때 저장."""
    _ensure()
    with _connect() as conn:
        old = conn.execute("SELECT payload FROM blocks WHERE id = ?", (block_id,)).fetchone()
        conn.execute(
            "UPDATE blocks SET payload = ? WHERE id = ?",
            (json.dumps(payload, ensure_ascii=False), block_id),
        )
    # 편집으로 엑셀 원본이 빠졌으면 그 파일도 정리
    try:
        old_raw = json.loads(old["payload"]).get("raw_file") if old and old["payload"] else None
    except Exception:
        old_raw = None
    if old_raw and old_raw != payload.get("raw_file"):
        Path(old_raw).unlink(missing_ok=True)


def update_caption(block_id: int, caption: str) -> None:
    _ensure()
    with _connect() as conn:
        conn.execute("UPDATE blocks SET caption = ? WHERE id = ?", (caption, block_id))


def delete_block(block_id: int) -> None:
    _ensure()
    with _connect() as conn:
        row = conn.execute("SELECT file_path, payload FROM blocks WHERE id = ?", (block_id,)).fetchone()
        if row:
            _remove_block_files(block_id, row["file_path"], row["payload"])
        conn.execute("DELETE FROM blocks WHERE id = ?", (block_id,))


def move_block(memo_id: str, block_id: int, delta: int) -> None:
    """delta=-1 위로, +1 아래로."""
    _ensure()
    blocks = list_blocks(memo_id)
    ids = [b["id"] for b in blocks]
    if block_id not in ids:
        return
    i = ids.index(block_id)
    j = i + delta
    if j < 0 or j >= len(ids):
        return
    ids[i], ids[j] = ids[j], ids[i]
    with _connect() as conn:
        for new_ord, bid in enumerate(ids):
            conn.execute("UPDATE blocks SET ord = ? WHERE id = ?", (new_ord, bid))


def delete_memo(memo_id: str) -> None:
    """메모를 지울 때 함께 호출 — 첨부와 이미지 파일까지 정리한다."""
    _ensure()
    with _connect() as conn:
        rows = conn.execute("SELECT id, file_path, payload FROM blocks WHERE memo_id = ?", (memo_id,)).fetchall()
        for r in rows:
            _remove_block_files(int(r["id"]), r["file_path"], r["payload"])
        conn.execute("DELETE FROM blocks WHERE memo_id = ?", (memo_id,))


def rename_memo(old_id: str, new_id: str) -> None:
    """메모 제목(= memo_id)을 바꿀 때 첨부도 따라가게 한다."""
    _ensure()
    with _connect() as conn:
        conn.execute("UPDATE blocks SET memo_id = ? WHERE memo_id = ?", (new_id, old_id))


def clear_memo(memo_id: str) -> None:
    delete_memo(memo_id)
