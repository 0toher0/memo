"""투자 노트 · 메모 — 비밀번호 → 페이지(📒 종목 노트 / 📝 메모)."""
import streamlit as st

import memo_attach
from views import memo_page, notes_page

st.set_page_config(page_title="투자 노트 · 메모", page_icon="📒", layout="wide")

# 첨부 저장 위치 (SQLite + 이미지 파일)
# 그림·엑셀 원본 등 큰 파일은 static/ 아래에 둔다 → 브라우저가 파일로 한 번만 내려받는다
# (.streamlit/config.toml 의 enableStaticServing = true 와 짝)
memo_attach.configure(db_path="memo_data/attachments.db", files_dir="static/memo_files")


# --- 접속 비밀번호 ---
# 값은 코드에 두지 않는다(공개 저장소). Streamlit Cloud: 앱 Settings → Secrets 에 APP_PASSWORD = "..."
# 로컬: .streamlit/secrets.toml (gitignore)
def require_password():
    if st.session_state.get("authed"):
        return
    try:
        expected = str(st.secrets["APP_PASSWORD"])
    except Exception:
        st.error("비밀번호가 설정되지 않았습니다. 앱 Settings → Secrets 에 APP_PASSWORD 를 넣어 주세요.")
        st.stop()
    st.title("🔒 투자 노트 · 메모")
    with st.form("login"):
        pw = st.text_input("비밀번호", type="password")
        ok = st.form_submit_button("들어가기")
    if ok:
        import hmac
        if hmac.compare_digest(pw.strip(), expected):
            st.session_state.authed = True
            st.rerun()
        st.error("비밀번호가 맞지 않습니다.")
    st.stop()


require_password()

pg = st.navigation([
    st.Page(notes_page.page, title="종목 노트", icon="📒", url_path="notes", default=True),
    st.Page(memo_page.page, title="메모", icon="📝", url_path="memo"),
])
pg.run()
