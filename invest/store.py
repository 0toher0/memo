"""
문서 저장소 — (구역 ns, 열쇠 k) → JSON 값.

- Secrets 에 SUPABASE_URL·SUPABASE_KEY 가 있으면 Supabase(Postgres) 에 저장 → 재배포·잠자기에도 남는다.
- 없으면 로컬 SQLite(memo_data/store.db). Streamlit Cloud 에서는 재배포 때 사라진다.

Supabase 쪽 표는 README 의 SQL 한 번으로 만든다(kv: ns, k, v jsonb, updated_at).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import requests
import streamlit as st

from .config import secret


class StoreError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class _Sqlite:
    kind = "로컬 파일"
    durable = False

    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._c() as c:
            c.execute("create table if not exists kv (ns text, k text, v text, updated_at text, primary key (ns, k))")

    def _c(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def get(self, ns: str, k: str) -> Any:
        with self._c() as c:
            row = c.execute("select v from kv where ns=? and k=?", (ns, k)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, ns: str) -> Dict[str, Any]:
        with self._c() as c:
            rows = c.execute("select k, v from kv where ns=? order by k", (ns,)).fetchall()
        return {k: json.loads(v) for k, v in rows}

    def put(self, ns: str, k: str, v: Any) -> None:
        with self._c() as c:
            c.execute("insert or replace into kv (ns, k, v, updated_at) values (?, ?, ?, ?)",
                      (ns, k, json.dumps(v, ensure_ascii=False), _now()))

    def delete(self, ns: str, k: str) -> None:
        with self._c() as c:
            c.execute("delete from kv where ns=? and k=?", (ns, k))


class _Supabase:
    kind = "Supabase"
    durable = True

    def __init__(self, url: str, key: str):
        self.base = url.rstrip("/") + "/rest/v1/kv"
        self.h = {"apikey": key, "Content-Type": "application/json"}
        if key.startswith("eyJ"):  # 예전 service_role 키(JWT)만 Bearer 로도 보낸다. 새 sb_secret_ 키는 apikey 하나로 충분
            self.h["Authorization"] = f"Bearer {key}"

    def _req(self, method: str, **kw) -> requests.Response:
        try:
            r = requests.request(method, self.base, headers={**self.h, **kw.pop("headers", {})}, timeout=15, **kw)
        except requests.RequestException:
            raise StoreError("Supabase 에 연결하지 못했습니다.") from None
        if r.status_code >= 400:
            raise StoreError(f"Supabase 오류 {r.status_code}: {r.text[:200]}")
        return r

    def get(self, ns: str, k: str) -> Any:
        rows = self._req("GET", params={"ns": f"eq.{ns}", "k": f"eq.{k}", "select": "v"}).json()
        return rows[0]["v"] if rows else None

    def list(self, ns: str) -> Dict[str, Any]:
        rows = self._req("GET", params={"ns": f"eq.{ns}", "select": "k,v", "order": "k"}).json()
        return {r["k"]: r["v"] for r in rows}

    def put(self, ns: str, k: str, v: Any) -> None:
        self._req("POST", json=[{"ns": ns, "k": k, "v": v, "updated_at": _now()}],
                  headers={"Prefer": "resolution=merge-duplicates,return=minimal"})

    def delete(self, ns: str, k: str) -> None:
        self._req("DELETE", params={"ns": f"eq.{ns}", "k": f"eq.{k}"})


@st.cache_resource
def _backend():
    url, key = secret("SUPABASE_URL"), secret("SUPABASE_KEY")
    if url and key:
        return _Supabase(url, key)
    return _Sqlite("memo_data/store.db")


def kind() -> str:
    return _backend().kind


def durable() -> bool:
    return _backend().durable


def get(ns: str, k: str) -> Any:
    return _backend().get(ns, k)


def list_ns(ns: str) -> Dict[str, Any]:
    return _backend().list(ns)


def put(ns: str, k: str, v: Any) -> None:
    _backend().put(ns, k, v)


def delete(ns: str, k: str) -> None:
    _backend().delete(ns, k)


def get_or(ns: str, k: str, default: Any) -> Any:
    v = get(ns, k)
    return default if v is None else v


__all__ = ["StoreError", "kind", "durable", "get", "get_or", "list_ns", "put", "delete"]
