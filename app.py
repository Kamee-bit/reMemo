import json
import os
from collections import Counter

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

DEFAULT_CATEGORIES = ["독서 기록", "유튜브", "AI 리서치", "일반 메모"]

# 모던 카드 UI 및 모바일 가독성 향상 스타일
st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 3.5rem;
        max-width: 740px;
    }
    .hero-banner {
        background: linear-gradient(135deg, #1E293B 0%, #0F172A 100%);
        color: #F8FAFC;
        padding: 1.3rem 1.5rem;
        border-radius: 16px;
        margin-bottom: 1rem;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
    }
    .hero-title {
        font-size: 1.55rem;
        font-weight: 800;
        margin: 0;
        letter-spacing: -0.02em;
    }
    .hero-sub {
        font-size: 0.85rem;
        color: #94A3B8;
        margin-top: 0.35rem;
        margin-bottom: 0;
    }
    .stat-card {
        background-color: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-radius: 12px;
        padding: 0.75rem 0.9rem;
        text-align: center;
    }
    .stat-label {
        font-size: 0.78rem;
        color: #64748B;
        font-weight: 600;
        margin-bottom: 0.2rem;
    }
    .stat-value {
        font-size: 1.25rem;
        color: #0F172A;
        font-weight: 800;
    }
    .badge {
        display: inline-block;
        padding: 0.22rem 0.65rem;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 700;
        margin-right: 0.45rem;
    }
    .meta-date {
        color: #94A3B8;
        font-size: 0.78rem;
    }
    .note-title {
        font-size: 1.12rem;
        font-weight: 700;
        color: #0F172A;
        margin: 0.45rem 0 0.35rem 0;
        line-height: 1.4;
    }
    .note-summary {
        font-size: 0.92rem;
        color: #334155;
        line-height: 1.6;
        margin-bottom: 0.6rem;
    }
    .tag-chip {
        display: inline-block;
        background-color: #EFF6FF;
        color: #1D4ED8;
        border: 1px solid #DBEAFE;
        padding: 0.16rem 0.55rem;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 600;
        margin-right: 0.32rem;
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
    """Google Sheets 첫 번째 시트에서 정리된 메모 데이터를 불러옵니다."""
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    if not spreadsheet_id:
        return pd.DataFrame()

    gc = get_gspread_client()
    sheet = gc.open_by_key(spreadsheet_id).sheet1
    records = sheet.get_all_records()

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    return df.iloc[::-1].reset_index(drop=True)


@st.cache_data(ttl=60)
def load_user_settings() -> dict:
    """Google Sheets의 '설정' 탭에서 사용자 맞춤 카테고리 및 관심 키워드를 불러옵니다."""
    default_settings = {
        "categories": DEFAULT_CATEGORIES,
        "keywords": [],
        "tag_count": 6,
    }
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    if not spreadsheet_id:
        return default_settings

    try:
        gc = get_gspread_client()
        spreadsheet = gc.open_by_key(spreadsheet_id)
        try:
            ws = spreadsheet.worksheet("설정")
        except gspread.WorksheetNotFound:
            ws = spreadsheet.add_worksheet(title="설정", rows=15, cols=3)
            ws.update(
                "A1:B4",
                [
                    ["항목", "값"],
                    ["카테고리", ", ".join(DEFAULT_CATEGORIES)],
                    ["관심키워드", ""],
                    ["키워드개수", "6"],
                ],
            )
            return default_settings

        rows = ws.get_all_records()
        settings = default_settings.copy()
        for row in rows:
            item = str(row.get("항목", "")).strip()
            val = str(row.get("값", "")).strip()
            if item == "카테고리" and val:
                cats = [c.strip() for c in val.split(",") if c.strip()]
                if cats:
                    settings["categories"] = cats
            elif item == "관심키워드":
                settings["keywords"] = [k.strip() for k in val.split(",") if k.strip()]
            elif item == "키워드개수" and val.isdigit():
                settings["tag_count"] = max(3, min(10, int(val)))
        return settings
    except Exception:
        return default_settings


def save_user_settings(categories_text: str, keywords_text: str, tag_count: int):
    """사용자가 입력한 맞춤 카테고리·키워드를 Google Sheets '설정' 탭에 저장합니다."""
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    gc = get_gspread_client()
    spreadsheet = gc.open_by_key(spreadsheet_id)

    try:
        ws = spreadsheet.worksheet("설정")
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title="설정", rows=15, cols=3)

    cleaned_cats = [c.strip() for c in categories_text.split(",") if c.strip()]
    if not cleaned_cats:
        cleaned_cats = DEFAULT_CATEGORIES

    cleaned_keywords = [k.strip().lstrip("#") for k in keywords_text.split(",") if k.strip()]

    ws.clear()
    ws.update(
        "A1:B4",
        [
            ["항목", "값"],
            ["카테고리", ", ".join(cleaned_cats)],
            ["관심키워드", ", ".join(cleaned_keywords)],
            ["키워드개수", str(tag_count)],
        ],
    )


def get_badge_html(category: str) -> str:
    """카테고리별 배지 색상을 자동으로 지정합니다 (사용자 추가 카테고리 포함)."""
    preset = {
        "독서 기록": ("📚 독서 기록", "#FEF3C7", "#92400E"),
        "유튜브": ("🎬 유튜브", "#FEE2E2", "#991B1B"),
        "AI 리서치": ("🤖 AI 리서치", "#DBEAFE", "#1E40AF"),
        "일반 메모": ("📝 일반 메모", "#F1F5F9", "#334155"),
    }
    if category in preset:
        label, bg, fg = preset[category]
    else:
        palette = [
            ("#DCFCE7", "#166534"),
            ("#F3E8FF", "#6B21A8"),
            ("#FFEDD5", "#9A3412"),
            ("#CCFBF1", "#115E59"),
            ("#FCE7F3", "#9D174D"),
        ]
        bg, fg = palette[abs(hash(category)) % len(palette)]
        label = f"🏷️ {category}"

    return (
        f'<span class="badge" style="background-color:{bg}; color:{fg};">'
        f"{label}</span>"
    )


def trigger_manual_sync():
    """앱 내에서 즉시 Keep 동기화를 실행합니다."""
    for key in ["GKEEP_EMAIL", "GKEEP_MASTER_TOKEN", "GEMINI_API_KEY", "SPREADSHEET_ID"]:
        val = get_secret(key)
        if val:
            os.environ[key] = val

    creds_json_str = get_secret("GOOGLE_CREDS_JSON")
    if creds_json_str:
        with open("credentials.json", "w", encoding="utf-8") as f:
            f.write(creds_json_str)

    import keep_to_sheets

    keep_to_sheets.main()


# --- 상단 히어로 배너 및 동기화 버튼 ---
df = load_notes_df()
settings = load_user_settings()

last_updated = df.iloc[0].get("처리일시", "-") if not df.empty else "-"
total_count = len(df)

col_banner, col_btn = st.columns([3.4, 1.2])
with col_banner:
    st.markdown(
        f"""
        <div class="hero-banner">
            <p class="hero-title">🧠 Keep AI 아카이브</p>
            <p class="hero-sub">⏱️ 최근 업데이트: {last_updated} · 총 {total_count}건의 지식 기록</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
with col_btn:
    st.write("")
    st.write("")
    if st.button("🔄 지금 동기화", use_container_width=True, help="Keep 새 메모를 즉시 가져와 정리합니다"):
        with st.spinner("Keep 메모 분석 중..."):
            try:
                trigger_manual_sync()
                st.cache_data.clear()
                st.toast("최신 Keep 메모 동기화가 완료되었습니다!", icon="✅")
                st.rerun()
            except Exception as e:
                st.error(f"동기화 오류: {e}")

# --- 주요 카테고리 요약 카드 ---
user_categories = settings["categories"]
display_cats = user_categories[:4]
if not df.empty and display_cats:
    cols = st.columns(len(display_cats))
    for col, cat_name in zip(cols, display_cats):
        cnt = len(df[df["카테고리"] == cat_name])
        with col:
            st.markdown(
                f"""
                <div class="stat-card">
                    <div class="stat-label">{cat_name}</div>
                    <div class="stat-value">{cnt}건</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

st.write("")

# --- 탭 구성 (전체 + 사용자 맞춤 카테고리 + 설정 탭) ---
tab_names = ["전체"] + user_categories + ["⚙️ 키워드·분류 설정"]
tabs = st.tabs(tab_names)

# 1) 아카이브 조회 탭들
for tab, cat in zip(tabs[:-1], tab_names[:-1]):
    with tab:
        if df.empty:
            st.info("아직 정리된 메모가 없습니다. Google Keep에 메모를 남기면 자동으로 분류됩니다.")
            continue

        filtered = df if cat == "전체" else df[df["카테고리"] == cat]

        # 검색창 & 인기 키워드(태그) 다중 선택 필터
        c_search, c_tags = st.columns([1.2, 1])
        with c_search:
            search_query = st.text_input(
                "검색",
                key=f"search_{cat}",
                placeholder="🔍 제목, 요약, 출처 검색...",
                label_visibility="collapsed",
            )

        # 현재 탭의 전체 태그 빈도순 추출
        tag_counter: Counter = Counter()
        for raw in filtered["태그"].dropna():
            for t in str(raw).split(","):
                clean_t = t.strip()
                if clean_t:
                    tag_counter[clean_t] += 1
        popular_tags = [tag for tag, _ in tag_counter.most_common(40)]

        with c_tags:
            selected_tags = st.multiselect(
                "태그 필터",
                options=popular_tags,
                key=f"tags_{cat}",
                placeholder="🏷️ 키워드 태그 선택...",
                label_visibility="collapsed",
            )

        if search_query.strip():
            q = search_query.strip().lower()
            mask = (
                filtered["제목"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["핵심 요약"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["태그"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["출처/메타정보"].astype(str).str.lower().str.contains(q, na=False)
            )
            filtered = filtered[mask]

        if selected_tags:
            def has_selected_tags(raw_tags: str) -> bool:
                note_tags = {t.strip() for t in str(raw_tags).split(",") if t.strip()}
                return all(sel in note_tags for sel in selected_tags)

            filtered = filtered[filtered["태그"].apply(has_selected_tags)]

        st.caption(f"검색 결과 **{len(filtered)}건**")

        if filtered.empty:
            st.info("선택한 조건에 맞는 메모가 없습니다.")
            continue

        for _, row in filtered.iterrows():
            with st.container(border=True):
                badge_html = get_badge_html(str(row.get("카테고리", "")))
                date_str = str(row.get("처리일시", ""))
                title_str = str(row.get("제목", "(제목 없음)"))
                summary_str = str(row.get("핵심 요약", ""))

                st.markdown(
                    f"""
                    <div>{badge_html} <span class="meta-date">{date_str}</span></div>
                    <div class="note-title">{title_str}</div>
                    <div class="note-summary">{summary_str}</div>
                    """,
                    unsafe_allow_html=True,
                )

                raw_tags = str(row.get("태그", ""))
                if raw_tags:
                    tags_html = "".join(
                        f'<span class="tag-chip">{t.strip()}</span>'
                        for t in raw_tags.split(",")
                        if t.strip()
                    )
                    st.markdown(tags_html, unsafe_allow_html=True)

                with st.expander("💡 핵심 인사이트 및 원문 보기"):
                    source_info = str(row.get("출처/메타정보", "")).strip()
                    if source_info:
                        st.markdown(f"**📌 출처 / 키워드:** {source_info}")

                    insights = str(row.get("주요 인사이트", "")).strip()
                    if insights:
                        st.markdown("**✨ 핵심 인사이트:**")
                        st.text(insights)

                    original = str(row.get("원문 메모", "")).strip()
                    if original:
                        st.markdown("**📝 Keep 원문 메모:**")
                        st.caption(original)

# 2) 사용자 맞춤 키워드 및 카테고리 설정 탭
with tabs[-1]:
    st.subheader("⚙️ 나만의 키워드 및 분류 설정")
    st.caption(
        "여기서 저장한 설정은 Google Sheets '설정' 탭에 자동 반영되며, 이후 새로 정리되는 Keep 메모부터 즉시 적용됩니다."
    )

    with st.form("custom_settings_form"):
        categories_input = st.text_input(
            "1. 분류 카테고리 목록 (쉼표로 구분)",
            value=", ".join(settings["categories"]),
            help="예: 독서 기록, 유튜브, AI 리서치, 투자/경제, 아이디어, 일반 메모",
        )

        keywords_input = st.text_area(
            "2. 나만의 우선 추출 키워드 (쉼표로 구분)",
            value=", ".join(settings["keywords"]),
            placeholder="예: 반도체, 원자력, 엔비디아, 자산배분, AI에이전트, 부동산, 심리학",
            help="여기에 적은 키워드와 관련된 메모가 들어오면 AI가 해당 키워드를 빠뜨리지 않고 우선적으로 태그에 달아줍니다.",
            height=100,
        )

        tag_count_input = st.slider(
            "3. 메모당 추출할 키워드(태그) 개수",
            min_value=3,
            max_value=10,
            value=settings["tag_count"],
            help="기존 3~5개에서 최대 10개까지 늘릴 수 있습니다.",
        )

        submitted = st.form_submit_button("💾 설정 저장하기", type="primary", use_container_width=True)
        if submitted:
            try:
                save_user_settings(categories_input, keywords_input, tag_count_input)
                st.cache_data.clear()
                st.success("✅ 맞춤 키워드와 카테고리 설정이 저장되었습니다!")
                st.rerun()
            except Exception as e:
                st.error(f"설정 저장 중 오류가 발생했습니다: {e}")
