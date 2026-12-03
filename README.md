# 투자 노트 · 메모 — 가치투자 종목 노트 + 엑셀 표 / 캡쳐 붙여넣기 메모장

Streamlit 메모장에 **엑셀 표를 서식 그대로 붙여넣는 기능**과 **화면 캡쳐 이미지 붙여넣기**를 더한 버전입니다.

## 이 폴더에 들어있는 것

```
app.py                     비밀번호 + 페이지 나누기(📒 종목 노트 / 📝 메모)
invest/                    저장소(Supabase/SQLite)·DART·시세·지표·뉴스·급등락·캔들 차트
views/                     notes_page.py(종목 노트) · memo_page.py(메모)
memo_attach/               ⬅️ 붙이기만 하면 되는 모듈 (이 폴더 통째로 복사)
  __init__.py              공개 API
  _store.py                SQLite + 이미지 파일 저장
  _render.py               표 → HTML / DataFrame / CSV / XLSX 변환
  _ui.py                   Streamlit UI (붙여넣기 상자, 첨부 목록)
  _paste/index.html        브라우저에서 Ctrl+V 를 받아내는 커스텀 컴포넌트
requirements.txt           streamlit / pandas / openpyxl
```

## 무엇이 되나

| 복사한 것 | 결과 |
|---|---|
| 엑셀 셀 범위 (Ctrl+C) | **표 서식 그대로** 저장 — 배경색, 글자색, 굵기, 정렬, 테두리, 병합셀, 열 너비까지 |
| 엑셀 범위 + 도형(화살표·상자 등) | 표 위에 **도형을 원래 자리 그대로** 표시, `🖼️ 원본 그림으로 보기`로 엑셀 화면 그대로 확인 |
| 화면 캡쳐 (Win+Shift+S 등) | 이미지로 저장 (원본 파일 그대로 보관, 내려받기 가능) |
| PPT 텍스트 상자 / Word 문단 | 글꼴 색·굵기·형광펜까지 유지된 서식 텍스트 |
| PPT 도형·차트 복사 | 이미지로 저장 |
| 서식 없는 텍스트 | 그냥 텍스트 |

`📋 엑셀로 복사`는 엑셀에서 붙여넣은 **원본 HTML을 그대로** 클립보드에 넣습니다. 그래서 다른 엑셀에 Ctrl+V 하면
서식은 물론 **화살표·상자 같은 도형도 그림이 아닌 원래 엑셀 도형으로** 되살아납니다(엑셀이 HTML 안의 도형 데이터 `o:gfxdata`를 읽음).
셀 값을 편집한 뒤에는 원본이 맞지 않으므로 서식 표 + 도형 그림(원래 위치)으로 복사됩니다.

### 큰 공정표 (예: 600행 × ES열, 연결선 수백 개)

- 붙여넣기 상자 위 **☑ 📊 표(서식) ☑ 🖼️ 원본 그림** — 기본은 둘 다. 엑셀이 함께 복사해 주는 '범위 그림'까지
  저장해서, 표 아래 `📊 표 / 🖼️ 원본 그림 / 📊+🖼️ 둘 다`로 맞춰 볼 수 있습니다.
- **`엑셀` 내려받기(.xlsx)가 가장 원본에 가깝습니다.** 열 너비·행 높이·색·병합·테두리에 더해, 선·화살표를
  엑셀 HTML 안의 도형 원본(`o:gfxdata`)에서 꺼내 **원래 엑셀 도형**으로 원래 칸에 넣습니다.
  (클립보드로 엑셀에 붙여넣으면 엑셀이 열 너비를 가져오지 않아 좁은 날짜 칸 공정표는 모양이 무너집니다.)
- 엑셀은 도형이 걸린 칸의 서식을 HTML에서 빼고 보내므로, 그 칸들의 배경색은 원본 그림에서 읽어 채웁니다.
- 큰 표·원본 그림·엑셀 원본은 `static/memo_files/` 파일로 두고 브라우저가 처음 한 번만 내려받습니다
  (`.streamlit/config.toml` 의 `enableStaticServing = true`, 저장소의 `static/.gitkeep` 필요).
- 실측(로컬 Excel 16): 600행×149열·도형 298개 → 붙여넣기 약 5초, .xlsx 생성 약 4초,
  칸 색 5,353/5,353 일치, 도형 298개 모두 원래 엑셀 도형·위치 오차 1pt 이내.
- 엑셀이 화면에 `##`로 보여주던 칸(좁은 칸의 날짜 등)은 HTML에도 `##`로 오기 때문에 값도 `##`입니다.
- **`🤖 AI용 텍스트 (막대·선 포함)`** — AI 채팅·메모장·카톡처럼 글자만 받는 곳에 붙이면 칸 색과 도형이 사라지므로,
  막대는 `몇 행 / 작업명 | 색 막대 시작열(머리행 날짜) ~ 끝열 (N칸)`, 선·화살표는 `시작 칸 → 끝 칸`으로 풀어 쓴 뒤
  표 본문을 붙입니다. `📋 엑셀로 복사`의 '텍스트' 부분도 이 내용이라, 글자만 받는 곳에 Ctrl+V 하면 이게 들어갑니다
  (엑셀·워드는 서식 HTML을 우선 받으므로 영향 없음). 주말처럼 열 전체를 칠한 색과 행 전체를 칠한 구분 줄은 막대로 세지 않습니다.

붙여넣은 표는 다시 **엑셀(.xlsx)로 내려받기**, **CSV로 내려받기**, **데이터(표)로 보기**가 됩니다.
메모 전체(본문 + 첨부)는 **HTML 한 파일로 내보내기**가 되고, 이미지는 파일 안에 embed 되어
그 파일 하나만 있으면 어디서든 열립니다.

## 기존 앱에 붙이는 법 (5분)

1. `memo_attach/` 폴더를 `app.py` 와 같은 위치에 통째로 복사
2. `requirements.txt` 에 `pandas`, `openpyxl` 추가 (streamlit 은 이미 있음)
3. `app.py` 에 아래 3곳만 추가

```python
import memo_attach                                   # ① 맨 위

memo_attach.configure(db_path="memo_data/attachments.db",
                      files_dir="memo_data/files")   # ② set_page_config 바로 아래

# ... 기존 st.text_area(...) 아래에 ...
memo_attach.attachment_panel(st.session_state.current, key="main")   # ③
```

`attachment_panel()` 에 넘기는 값(여기서는 메모 제목)이 **첨부를 묶는 열쇠**입니다.
같은 값을 넘기면 같은 메모의 첨부가 나옵니다.

### 같이 넣으면 좋은 것 (선택)

```python
# 메모를 삭제할 때 첨부·이미지도 함께 정리
memo_attach.delete_memo(st.session_state.current)

# 메모 제목을 바꿀 때 첨부도 따라가게
memo_attach.rename_memo(old_title, new_title)

# 사이드바에 📎 개수 배지
counts = memo_attach.counts_by_memo()
st.radio("메모 선택", memo_names,
         format_func=lambda n: f"{n}  📎{counts[n]}" if counts.get(n) else n)

# 본문 + 첨부를 HTML 한 파일로 내보내기
st.download_button("⬇️ HTML로 내보내기",
                   memo_attach.export_html(title, memo_text, title),
                   file_name=f"{title}.html", mime="text/html")
```

## 전체 API

| 함수 | 설명 |
|---|---|
| `configure(db_path, files_dir)` | 저장 위치 지정 (앱 시작 시 1회) |
| `attachment_panel(memo_id, key=...)` | 붙여넣기 상자 + 첨부 목록 + 편집 UI 한 벌 |
| `render_attachments(memo_id)` | 읽기 전용 렌더링 (인쇄·공유용) |
| `paste_box(key)` | 붙여넣기 상자만 (직접 조립할 때). 새 값이 있을 때만 dict 반환 |
| `attachment_count(memo_id)` / `counts_by_memo()` | 첨부 개수 |
| `list_blocks(memo_id)` | 첨부 원본 데이터 |
| `delete_memo` / `rename_memo` / `delete_block` / `move_block` / `update_caption` | 관리 |
| `export_html(title, body, memo_id)` / `export_markdown(...)` | 내보내기 |
| `table_to_dataframe` / `table_to_csv_bytes` / `table_to_xlsx_bytes` | 표 변환 |

## 저장 방식

- 표·서식텍스트: SQLite (`memo_data/attachments.db`)
- 이미지: 원본 파일 그대로 (`memo_data/files/`), DB 에는 경로만

### ⚠️ Streamlit Community Cloud 사용 시 주의

Community Cloud 는 앱이 재배포되거나 잠자기에서 깨어나면 **디스크가 초기화**됩니다.
지금 쓰고 계신 `memos.json` 도 같은 조건이라 원래도 날아갈 수 있는 구조인데,
이미지까지 붙이면 잃었을 때 손실이 커집니다. 세 가지 중 하나를 권합니다.

1. **로컬 실행** — `streamlit run app.py` 로 회사 PC 에서만 사용 (가장 안전, 사내 자료라면 이 쪽 추천)
2. **중요한 메모는 그때그때 `⬇️ HTML로 내보내기`** 로 내려받아 보관
3. 영구 보관이 꼭 필요하면 Google Drive 나 외부 DB 연동으로 바꾸기 (원하시면 그 버전도 만들어 드립니다)

## 📒 종목 노트 (가치투자 노트)

앱 왼쪽 메뉴 **📒 종목 노트 / 📝 메모** 두 페이지.

- **🏠 한눈에 보기** (처음 화면): 관심·보유 종목 요약표(전일·1개월·3개월·1년 수익률, 1년 고점 대비, 3개월 추이, 🔔/⏰ 알림)
  + 종목별 캔들 차트(일봉/주봉/월봉, 이동평균, 거래량, 매수 검토가·내 적정가 점선)
  + 최근 30일 주요 공시(실적·증자·자사주·배당·공급계약 등 키워드) + 최근 7일 뉴스(Google 뉴스, 제목에 종목명 있는 기사, 종목당 5건)
- **종목 화면 맨 위 차트**: 캔들(일봉 1년/주봉 5년/월봉 10년) + **⚡ 급등·급락 표시** — 최근 1년 중 하루 등락이
  평소 변동폭의 2.5배(최소 ±5%)를 넘은 날(최대 8개)에 ▲▼, 누르면 관련 공시/뉴스가 열림. 아래 목록에 전 거래일~당일 공시,
  전 거래일~사흘 뒤 뉴스 링크
- **종목 추가**: 종목명·코드로 DART 상장사 검색 → 노트 만들기 (만든 날 주가 기록)
- **📊 지표**: 현재가 기준 PER·PBR·ROE·영업이익률·부채비율·시가총액 + DART 사업보고서 최대 6년 표·차트 (연결/별도)
- **🧭 투자 논리**: 상태(관심/보유/매도 완료/제외), 왜 이 회사인가, 무엇이 틀리면 파는가, 내 적정가, 매수 검토가, 다음 점검일, 태그
  — 현재가가 매수 검토가 이하이면 알림, 점검일이 지나면 ⏰ 표시
- **🗒️ 점검 기록**: 날짜·당시 주가와 함께 쌓이는 기록
- **📰 공시·뉴스**: DART 최근 90일(⭐ 주요 공시) + 최근 7일 뉴스 (원문 링크)
- **📎 첨부**: 메모와 같은 엑셀 표·캡쳐 붙여넣기
- 코드: `invest/`(store·dart·price·metrics·news·events·chart), `views/`(notes_page·memo_page). DART 계정 규칙은 stock-analyzer `src/lib/dart.ts` 이식

### 설정 (Streamlit Cloud 앱 Settings → Secrets)

```toml
APP_PASSWORD = "..."
DART_API_KEY = "..."          # https://opendart.fss.or.kr 인증키
SUPABASE_URL = "https://xxxx.supabase.co"
SUPABASE_KEY = "..."          # Supabase 의 secret 키(또는 예전 service_role 키) — 서버에서만 쓰임
```

Supabase 가 없으면 로컬 SQLite(`memo_data/store.db`)에 저장합니다 — Cloud 에서는 재배포 때 사라집니다.
Supabase 표는 SQL Editor 에서 한 번만 만듭니다:

```sql
create table if not exists kv (
  ns text not null, k text not null, v jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (ns, k)
);
alter table kv enable row level security;  -- 정책 없음: 공개 키로는 못 읽고, 서버의 secret 키로만 읽고 쓴다
```

메모 본문도 같은 저장소(`ns='memo'`)에 들어갑니다. 저장소가 비어 있으면 예전 `memos.json`을 한 번 옮겨 옵니다.
엑셀 표·캡쳐 **첨부 파일은 아직 앱 서버 디스크**(`memo_data/`, `static/memo_files/`)에 있습니다(2단계에서 옮길 예정).

## 접속 비밀번호

앱을 열면 먼저 비밀번호를 묻습니다(브라우저 탭을 닫거나 새로고침하면 다시 묻습니다).
저장소가 공개라서 값은 코드에 두지 않고 **Streamlit Secrets** 에서 읽습니다.

- Streamlit Community Cloud: 앱 ⋮ → **Settings → Secrets** 에 `APP_PASSWORD = "비밀번호"`
- 로컬: `.streamlit/secrets.toml` 에 같은 한 줄 (gitignore 되어 있음)
- 설정이 없으면 앱이 "비밀번호가 설정되지 않았습니다"를 띄우고 잠깁니다.
- 큰 표·그림 파일(`app/static/memo_files/...`)은 주소를 아는 사람이면 비밀번호 없이 열 수 있습니다
  (주소는 앱 안에서만 보이고 추측하기 어려운 이름이지만, 완전한 잠금은 아닙니다).

## 로컬에서 실행

```bash
pip install -r requirements.txt
streamlit run app.py
```

## 브라우저 관련 메모

- 붙여넣기는 **크롬 / 엣지** 에서 가장 잘 동작합니다.
- 붙여넣기 상자를 **클릭해서 커서를 둔 뒤** Ctrl+V 하세요.
- 표는 2,000행 × 200열, 이미지는 40MB, 엑셀 원본 HTML은 40MB 까지 받습니다 (`memo_attach/_paste/index.html` 상단에서 조절 가능).
- 메모 본문은 50만 자까지 씁니다 (`views/memo_page.py`의 `MAX_CHARS`).
- 도형은 엑셀이 복사할 때 함께 넣어주는 '범위 그림'에서 잘라 쓰므로, 표를 **이미지로** 모드가 아닌 기본 모드로 붙여넣으세요.
