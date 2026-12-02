"""비밀값 읽기 — Streamlit Secrets 우선, 없으면 환경변수. 값은 코드·문서에 두지 않는다."""
from __future__ import annotations

import os
from typing import Optional

import streamlit as st


def secret(name: str) -> Optional[str]:
    try:
        v = st.secrets.get(name)
        if v:
            return str(v)
    except Exception:
        pass
    v = os.environ.get(name)
    return v or None
