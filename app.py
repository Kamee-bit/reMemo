import json
import os
from datetime import datetime

import gspread
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

# 로컬 실행 시 .env 로드 (클라우드 배포 시에는 st.secrets 자동 사용)
load_dotenv()

st.set_page_config(
    page_title="Keep AI 아카이브",
    page_icon="🧠",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# 모바일 가독성을 높이는 커스텀 스타일
st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 3rem;
        max-width: 720px;
    }
    .badge {
        display: inline-block;
        padding: 0.2rem 0.6rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        margin-right: 0.4rem;
    }
    .badge-book { background-color: #FEF3C7; color: #92400E; }
    .badge-youtube { background-color: #FEE2E2; color: #991B1B; }
    .badge-ai { background-color: #DBEAFE; color: #1E40AF; }
    .badge-note { background-color: #F3F4F6; color: #374151; }
    .meta-date {
        color: #6B7280;
        font-size: 0.8rem;
    }
    .tag-chip {
        display: inline-block;
        background-color: #F3F4F6;
        color: #4B5563;
        padding: 0.15rem 0.5rem;
        border-radius: 6px;
        font-size: 0.75rem;
        margin-right: 0.3rem;
        margin-top: 0.3rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def get_secret(key: str, default: str | None = None) -> str | None:
    """Streamlit Cloud Secrets 또는 로컬 환경변수(.env)에서 설정값을 가져옵니다."""
    try:
        if key in st.secrets:
            return st.secrets[key]
    except Exception:
        pass
    return os.getenv(key, default)


@st.cache_resource
def get_gspread_client():
    """Google Sheets 연결 클라이언트를 초기화합니다."""
    creds_json_str = get_secret("GOOGLE_CREDS_JSON")
    if creds_json_str:
        creds_dict = json.loads(creds_json_str)
        return gspread.service_account_from_dict(creds_dict)

    creds_path = get_secret("GOOGLE_CREDS_PATH", "credentials.json")
    return gspread.service_account(filename=creds_path)


@st.cache_data(ttl=60)
def load_notes_df() -> pd.DataFrame:
    """Google Sheets에서 정리된 메모 데이터를 불러옵니다 (60초마다 자동 갱신)."""
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    if not spreadsheet_id:
        return pd.DataFrame()

    gc = get_gspread_client()
    sheet = gc.open_by_key(spreadsheet_id).sheet1
    records = sheet.get_all_records()

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    # 최신 메모가 가장 위에 오도록 역순 정렬
    return df.iloc[::-1].reset_index(drop=True)


def get_badge_html(category: str) -> str:
    mapping = {
        "독서 기록": ("📚 독서 기록", "badge-book"),
        "유튜브": ("🎬 유튜브", "badge-youtube"),
        "AI 리서치": ("🤖 AI 리서치", "badge-ai"),
        "일반 메모": ("📝 일반 메모", "badge-note"),
    }
    label, css_class = mapping.get(category, (f"📌 {category}", "badge-note"))
    return f'<span class="badge {css_class}">{label}</span>'


def trigger_manual_sync():
    """앱 내에서 즉시 Keep 동기화를 실행하고 싶을 때 호출합니다."""
    for key in ["GKEEP_EMAIL", "GKEEP_MASTER_TOKEN", "GEMINI_API_KEY", "SPREADSHEET_ID"]:
        val = get_secret(key)
        if val:
            os.environ[key] = val

    creds_json_str = get_secret("GOOGLE_CREDS_JSON")
    if creds_json_str and not os.path.exists("credentials.json"):
        with open("credentials.json", "w", encoding="utf-8") as f:
            f.write(creds_json_str)

    import keep_to_sheets

    keep_to_sheets.main()


# --- 상단 헤더 및 수동 업데이트 버튼 ---
col_title, col_btn = st.columns([3, 1.3])
with col_title:
    st.title("🧠 Keep AI 아카이브")
with col_btn:
    st.write("")
    if st.button("🔄 지금 동기화", use_container_width=True, help="Keep 새 메모를 즉시 가져와 정리합니다"):
        with st.spinner("Keep 메모 분석 및 시트 업데이트 중..."):
            try:
                trigger_manual_sync()
                st.cache_data.clear()
                st.toast("최신 Keep 메모 동기화가 완료되었습니다!", icon="✅")
                st.rerun()
            except Exception as e:
                st.error(f"동기화 중 오류가 발생했습니다: {e}")

df = load_notes_df()

if df.empty:
    st.info(
        "아직 정리된 메모가 없습니다. Google Keep에 메모를 남기면 설정된 주기마다 자동으로 분류되어 이곳에 나타납니다."
    )
    st.stop()

# --- 요약 통계 ---
last_updated = df.iloc[0].get("처리일시", "-")
st.caption(f"⏱️ 최근 자동 업데이트: **{last_updated}** · 총 **{len(df)}건**의 지식 기록")

m1, m2, m3 = st.columns(3)
m1.metric("📚 독서 기록", f"{len(df[df['카테고리'] == '독서 기록'])}건")
m2.metric("🎬 유튜브", f"{len(df[df['카테고리'] == '유튜브'])}건")
m3.metric("🤖 AI 리서치", f"{len(df[df['카테고리'] == 'AI 리서치'])}건")

st.divider()

# --- 검색 및 카테고리 필터 ---
search_query = st.text_input(
    "검색",
    placeholder="제목, 핵심 요약, 태그(#LLM, #투자 등)로 검색...",
    label_visibility="collapsed",
)

categories = ["전체", "독서 기록", "유튜브", "AI 리서치", "일반 메모"]
tabs = st.tabs(categories)

for tab, cat in zip(tabs, categories):
    with tab:
        filtered = df if cat == "전체" else df[df["카테고리"] == cat]

        if search_query.strip():
            q = search_query.strip().lower()
            mask = (
                filtered["제목"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["핵심 요약"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["태그"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["출처/메타정보"].astype(str).str.lower().str.contains(q, na=False)
            )
            filtered = filtered[mask]

        if filtered.empty:
            st.caption("해당 조건에 맞는 메모가 없습니다.")
            continue

        for _, row in filtered.iterrows():
            with st.container(border=True):
                badge_html = get_badge_html(str(row.get("카테고리", "")))
                date_str = str(row.get("처리일시", ""))
                st.markdown(
                    f'{badge_html} <span class="meta-date">{date_str}</span>',
                    unsafe_allow_html=True,
                )

                st.subheader(str(row.get("제목", "(제목 없음)")))
                st.write(str(row.get("핵심 요약", "")))

                # 태그 렌더링
                raw_tags = str(row.get("태그", ""))
                if raw_tags:
                    tags_html = "".join(
                        f'<span class="tag-chip">{t.strip()}</span>'
                        for t in raw_tags.split(",")
                        if t.strip()
                    )
                    st.markdown(tags_html, unsafe_allow_html=True)

                # 상세 인사이트 및 원문 접기/펼치기
                with st.expander("💡 핵심 인사이트 및 원문 보기"):
                    source_info = str(row.get("출처/메타정보", "")).strip()
                    if source_info:
                        st.markdown(f"**출처 / 키워드:** {source_info}")

                    insights = str(row.get("주요 인사이트", "")).strip()
                    if insights:
                        st.markdown("**핵심 인사이트:**")
                        st.text(insights)

                    original = str(row.get("원문 메모", "")).strip()
                    if original:
                        st.markdown("**Keep 원문 메모:**")
                        st.caption(original)