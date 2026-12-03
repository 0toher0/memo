"""종목 뉴스 — Google 뉴스 RSS 검색(키 불필요). 제목·언론사·링크만 쓴다."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List

import requests
import streamlit as st

KST = timezone(timedelta(hours=9))


def _fetch(q: str) -> List[Dict[str, str]]:
    try:
        r = requests.get("https://news.google.com/rss/search", params={"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        root = ET.fromstring(r.content)
    except Exception:
        return []
    out: List[Dict[str, str]] = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(f" - {src}"):
            title = title[: -len(src) - 3]
        try:
            at = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
        except Exception:
            continue
        out.append({"title": title, "source": src, "link": (it.findtext("link") or "").strip(),
                    "at": at.strftime("%Y-%m-%d %H:%M")})
    return out


def _in_title(name: str, title: str) -> bool:
    return name.replace(" ", "") in title.replace(" ", "")


@st.cache_data(ttl=1800, show_spinner=False)
def search(name: str, days: int = 7, limit: int = 10) -> List[Dict[str, str]]:
    """회사명 최근 뉴스 — 시황 기사처럼 이름만 스치는 글을 빼려고 제목에 회사명이 있는 것만."""
    out = [x for x in _fetch(f'"{name}" when:{days}d') if _in_title(name, x["title"])]
    out.sort(key=lambda x: x["at"], reverse=True)
    return out[:limit]


@st.cache_data(ttl=86400, show_spinner=False)
def around(name: str, start: str, end: str, limit: int = 5) -> List[Dict[str, str]]:
    """특정 기간(YYYY-MM-DD, end 미포함) 뉴스 — 급등락 원인 찾기용. 제목에 회사명이 있는 기사를 앞에."""
    out = [x for x in _fetch(f'"{name}" after:{start} before:{end}') if start <= x["at"][:10] < end]
    out.sort(key=lambda x: (not _in_title(name, x["title"]), x["at"]))
    return out[:limit]


def search_url(name: str, start: str, end: str) -> str:
    from urllib.parse import quote_plus
    return f"https://news.google.com/search?q={quote_plus(f'{name} after:{start} before:{end}')}&hl=ko&gl=KR&ceid=KR:ko"
