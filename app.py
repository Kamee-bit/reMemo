import html
import json
import os
from collections import Counter

import gspread
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

# 로컬 실행 시 .env 로드 (클라우드 배포 시 st.secrets 자동 사용)
load_dotenv()

st.set_page_config(
    page_title="Keep AI Archive",
    page_icon="▪",
    layout="centered",
    initial_sidebar_state="collapsed",
)

DEFAULT_CATEGORIES = ["독서 기록", "유튜브", "AI 리서치", "일반 메모"]

# 4번 시안: Swiss 에디토리얼 (하이엔드 매거진 & 미니멀 타이포그래피) 스타일
st.markdown(
    """
    <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
    @import url('https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@600;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
        background-color: #FAF9F6;
        color: #18181B;
    }

    .stApp {
        background-color: #FAF9F6;
    }

    .block-container {
        padding-top: 2rem;
        padding-bottom: 4rem;
        max-width: 720px;
    }

    /* 상단 에디토리얼 마스트헤드 */
    .editorial-header {
        border-top: 2px solid #18181B;
        border-bottom: 1px solid #E4E2DD;
        padding: 1.25rem 0 1.15rem 0;
        margin-bottom: 1.1rem;
    }
    .editorial-kicker {
        font-size: 0.7rem;
        font-weight: 700;
        letter-spacing: 0.14em;
        text-transform: uppercase;
        color: #9A3412;
        margin-bottom: 0.35rem;
    }
    .editorial-title {
        font-family: 'Noto Serif KR', Georgia, serif;
        font-size: 1.75rem;
        font-weight: 700;
        color: #18181B;
        letter-spacing: -0.025em;
        line-height: 1.25;
        margin: 0;
    }
    .editorial-meta {
        font-size: 0.8rem;
        color: #71717A;
        margin-top: 0.45rem;
        letter-spacing: -0.01em;
    }

    /* 카테고리 인덱스 스트립 */
    .index-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 0.5rem 1.25rem;
        padding: 0.75rem 1rem;
        background-color: #F3F1EC;
        border: 1px solid #E6E3DC;
        border-radius: 6px;
        margin-bottom: 1.25rem;
    }
    .index-item {
        font-size: 0.8rem;
        color: #52525B;
        display: flex;
        align-items: baseline;
        gap: 0.35rem;
    }
    .index-count {
        font-family: 'Noto Serif KR', serif;
        font-size: 0.98rem;
        font-weight: 700;
        color: #18181B;
    }

    /* 버튼 미니멀화 */
    .stButton > button {
        background-color: #18181B !important;
        color: #FAF9F6 !important;
        border: 1px solid #18181B !important;
        border-radius: 6px !important;
        font-size: 0.8rem !important;
        font-weight: 600 !important;
        padding: 0.48rem 0.9rem !important;
        letter-spacing: -0.01em;
        transition: all 0.15s ease;
    }
    .stButton > button:hover {
        background-color: #3F3F46 !important;
        border-color: #3F3F46 !important;
    }

    /* 탭 스타일 (이모지 없는 매거진 인덱스 탭) */
    .stTabs [data-baseweb="tab-list"] {
        gap: 1.2rem;
        border-bottom: 1px solid #E4E2DD;
        padding-bottom: 0;
    }
    .stTabs [data-baseweb="tab"] {
        font-size: 0.85rem;
        font-weight: 600;
        color: #71717A;
        padding: 0.55rem 0.1rem;
        background: transparent !important;
    }
    .stTabs [aria-selected="true"] {
        color: #18181B !important;
        font-weight: 700 !important;
        border-bottom: 2px solid #18181B !important;
    }

    /* 입력창 미니멀화 */
    .stTextInput input, .stTextArea textarea, [data-baseweb="select"] > div {
        background-color: #FFFFFF !important;
        border: 1px solid #DCD9D0 !important;
        border-radius: 6px !important;
        font-size: 0.85rem !important;
        color: #18181B !important;
    }

    /* 아티클 카드 스타일 */
    [data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #FFFFFF !important;
        border: 1px solid #E5E2DA !important;
        border-radius: 8px !important;
        padding: 0.25rem 0.35rem !important;
        box-shadow: 0 1px 3px rgba(24, 24, 27, 0.03) !important;
        margin-bottom: 0.65rem !important;
    }

    .card-top-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 0.45rem;
    }
    .cat-pill {
        display: inline-block;
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.02em;
        padding: 0.16rem 0.55rem;
        border-radius: 4px;
        background-color: #F4F2ED;
        color: #18181B;
        border: 1px solid #E2DFD7;
    }
    .cat-pill-accent {
        background-color: #FEF2F2;
        color: #9A3412;
        border-color: #F5D0C5;
    }
    .card-date {
        font-size: 0.75rem;
        color: #A1A1AA;
        font-variant-numeric: tabular-nums;
    }
    .article-title {
        font-family: 'Noto Serif KR', Georgia, serif;
        font-size: 1.12rem;
        font-weight: 700;
        color: #18181B;
        line-height: 1.42;
        margin: 0.25rem 0 0.45rem 0;
        letter-spacing: -0.02em;
    }
    .article-summary {
        font-size: 0.9rem;
        color: #3F3F46;
        line-height: 1.68;
        margin-bottom: 0.7rem;
    }
    .tag-row {
        display: flex;
        flex-wrap: wrap;
        gap: 0.35rem;
        margin-bottom: 0.35rem;
    }
    .tag-item {
        font-size: 0.74rem;
        font-weight: 500;
        color: #52525B;
        background-color: #F7F6F2;
        border: 1px solid #E7E5DF;
        padding: 0.12rem 0.5rem;
        border-radius: 4px;
    }

    /* 상세 및 원문 읽기 박스 */
    .detail-section-label {
        font-size: 0.74rem;
        font-weight: 700;
        letter-spacing: 0.04em;
        color: #71717A;
        text-transform: uppercase;
        margin-top: 0.65rem;
        margin-bottom: 0.3rem;
    }
    .insight-box {
        background-color: #FAF9F6;
        border-left: 2px solid #18181B;
        padding: 0.65rem 0.85rem;
        font-size: 0.86rem;
        color: #27272A;
        line-height: 1.65;
        white-space: pre-wrap;
    }
    .original-memo-box {
        background-color: #F5F3EE;
        border: 1px solid #E4E0D6;
        border-radius: 6px;
        padding: 0.85rem 0.95rem;
        font-size: 0.88rem;
        color: #18181B;
        line-height: 1.75;
        white-space: pre-wrap;
        word-break: break-word;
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


def extract_original_text(row: pd.Series) -> str:
    """시트 컬럼명 변형이나 결측치에 관계없이 원문 메모를 안전하게 추출합니다."""
    for col_name in ["원문 메모", "원문", "메모 원문", "본문"]:
        if col_name in row.index and pd.notna(row[col_name]):
            val = str(row[col_name]).strip()
            if val and val.lower() not in ("nan", "none"):
                return val
    return ""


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


# --- 데이터 로드 ---
df = load_notes_df()
settings = load_user_settings()

last_updated = str(df.iloc[0].get("처리일시", "-")) if not df.empty else "-"
total_count = len(df)

# --- 상단 에디토리얼 마스트헤드 ---
col_head, col_action = st.columns([4, 1.1])
with col_head:
    st.markdown(
        f"""
        <div class="editorial-header">
            <div class="editorial-kicker">Personal Knowledge Archive</div>
            <h1 class="editorial-title">Keep AI 아카이브</h1>
            <div class="editorial-meta">최근 동기화 {html.escape(last_updated)} &nbsp;·&nbsp; 전체 기록 {total_count}건</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with col_action:
    st.write("")
    st.write("")
    if st.button("동기화", use_container_width=True, help="Keep 새 메모를 즉시 가져와 정리합니다"):
        with st.spinner("메모 분석 및 동기화 중..."):
            try:
                trigger_manual_sync()
                st.cache_data.clear()
                st.toast("최신 Keep 메모 동기화가 완료되었습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"동기화 오류: {e}")

# --- 카테고리 인덱스 스트립 ---
user_categories = settings["categories"]
if not df.empty:
    cat_counts = df["카테고리"].value_counts().to_dict()
    strip_items = []
    for c_name in user_categories:
        cnt = cat_counts.get(c_name, 0)
        strip_items.append(
            f'<div class="index-item"><span>{html.escape(c_name)}</span>'
            f'<span class="index-count">{cnt}</span></div>'
        )
    for existing_cat, cnt in cat_counts.items():
        if existing_cat not in user_categories and str(existing_cat).strip():
            strip_items.append(
                f'<div class="index-item"><span>{html.escape(str(existing_cat))}</span>'
                f'<span class="index-count">{cnt}</span></div>'
            )

    if strip_items:
        st.markdown(
            f'<div class="index-strip">{"".join(strip_items)}</div>',
            unsafe_allow_html=True,
        )

# --- 탭 구성 ---
tab_names = ["전체"] + user_categories + ["설정"]
tabs = st.tabs(tab_names)

# 1) 아카이브 열람 탭
for tab, cat in zip(tabs[:-1], tab_names[:-1]):
    with tab:
        if df.empty:
            st.info("아직 정리된 메모가 없습니다. Google Keep에 메모를 남기면 자동으로 분류됩니다.")
            continue

        filtered = df if cat == "전체" else df[df["카테고리"] == cat]

        c_search, c_tags = st.columns([1.25, 1])
        with c_search:
            search_query = st.text_input(
                "검색",
                key=f"search_{cat}",
                placeholder="제목, 요약, 원문, 출처 검색",
                label_visibility="collapsed",
            )

        tag_counter: Counter = Counter()
        for raw in filtered["태그"].dropna():
            for t in str(raw).split(","):
                clean_t = t.strip()
                if clean_t:
                    tag_counter[clean_t] += 1
        popular_tags = [tag for tag, _ in tag_counter.most_common(50)]

        with c_tags:
            selected_tags = st.multiselect(
                "키워드 필터",
                options=popular_tags,
                key=f"tags_{cat}",
                placeholder="키워드 태그 필터",
                label_visibility="collapsed",
            )

        # 제목, 요약, 태그, 출처뿐 아니라 Keep 원문 내용까지 통합 검색
        if search_query.strip():
            q = search_query.strip().lower()
            orig_series = (
                filtered["원문 메모"].astype(str).str.lower()
                if "원문 메모" in filtered.columns
                else pd.Series("", index=filtered.index)
            )
            mask = (
                filtered["제목"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["핵심 요약"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["태그"].astype(str).str.lower().str.contains(q, na=False)
                | filtered["출처/메타정보"].astype(str).str.lower().str.contains(q, na=False)
                | orig_series.str.contains(q, na=False)
            )
            filtered = filtered[mask]

        if selected_tags:
            def has_selected_tags(raw_tags: str) -> bool:
                note_tags = {t.strip() for t in str(raw_tags).split(",") if t.strip()}
                return all(sel in note_tags for sel in selected_tags)

            filtered = filtered[filtered["태그"].apply(has_selected_tags)]

        st.caption(f"Archive Index · {len(filtered)}건")

        if filtered.empty:
            st.info("선택한 조건에 일치하는 기록이 없습니다.")
            continue

        for _, row in filtered.iterrows():
            with st.container(border=True):
                cat_label = html.escape(str(row.get("카테고리", "")))
                date_str = html.escape(str(row.get("처리일시", "")))
                title_str = html.escape(str(row.get("제목", "(제목 없음)")))
                summary_str = html.escape(str(row.get("핵심 요약", "")))

                pill_cls = "cat-pill cat-pill-accent" if cat_label in ("Invest", "AI 리서치") else "cat-pill"

                st.markdown(
                    f"""
                    <div class="card-top-row">
                        <span class="{pill_cls}">{cat_label}</span>
                        <span class="card-date">{date_str}</span>
                    </div>
                    <div class="article-title">{title_str}</div>
                    <div class="article-summary">{summary_str}</div>
                    """,
                    unsafe_allow_html=True,
                )

                raw_tags = str(row.get("태그", ""))
                if raw_tags and raw_tags.lower() != "nan":
                    tags_html = "".join(
                        f'<span class="tag-item">{html.escape(t.strip())}</span>'
                        for t in raw_tags.split(",")
                        if t.strip()
                    )
                    st.markdown(f'<div class="tag-row">{tags_html}</div>', unsafe_allow_html=True)

                with st.expander("인사이트 및 Keep 원문 전체 보기"):
                    source_info = str(row.get("출처/메타정보", "")).strip()
                    if source_info and source_info.lower() != "nan":
                        st.markdown(
                            f'<div class="detail-section-label">Source / Reference</div>'
                            f'<div style="font-size:0.86rem; color:#27272A;">{html.escape(source_info)}</div>',
                            unsafe_allow_html=True,
                        )

                    insights = str(row.get("주요 인사이트", "")).strip()
                    if insights and insights.lower() != "nan":
                        st.markdown(
                            f'<div class="detail-section-label">Key Insights</div>'
                            f'<div class="insight-box">{html.escape(insights)}</div>',
                            unsafe_allow_html=True,
                        )

                    original_text = extract_original_text(row)
                    st.markdown(
                        '<div class="detail-section-label">Original Keep Memo (원문 전체)</div>',
                        unsafe_allow_html=True,
                    )
                    if original_text:
                        st.markdown(
                            f'<div class="original-memo-box">{html.escape(original_text)}</div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        st.caption("이 항목에는 저장된 원문 텍스트가 없습니다.")

# 2) 사용자 맞춤 키워드 및 카테고리 설정 탭
with tabs[-1]:
    st.markdown("#### 키워드 및 분류 기준 설정")
    st.caption(
        "저장된 설정은 Google Sheets '설정' 시트에 즉시 기록되며, 이후 새로 정리되는 Keep 메모부터 반영됩니다."
    )

    with st.form("custom_settings_form"):
        categories_input = st.text_input(
            "1. 분류 카테고리 목록 (쉼표로 구분)",
            value=", ".join(settings["categories"]),
            help="예: Book, Invest, Mind, Write, Think, Trend",
        )

        keywords_input = st.text_area(
            "2. 우선 추출 키워드 (쉼표로 구분)",
            value=", ".join(settings["keywords"]),
            placeholder="예: 반도체, 원자력, 엔비디아, 자산배분, AI에이전트, 독서노트",
            help="메모 내용이 여기에 등록한 키워드와 연관될 경우 AI가 해당 키워드를 우선적으로 태그에 포함시킵니다.",
            height=110,
        )

        tag_count_input = st.slider(
            "3. 메모당 추출할 키워드 개수",
            min_value=3,
            max_value=10,
            value=settings["tag_count"],
        )

        submitted = st.form_submit_button("설정 저장", use_container_width=True)
        if submitted:
            try:
                save_user_settings(categories_input, keywords_input, tag_count_input)
                st.cache_data.clear()
                st.success("맞춤 키워드와 카테고리 설정이 저장되었습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"설정 저장 중 오류가 발생했습니다: {e}")
