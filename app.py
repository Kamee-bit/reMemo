import html
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta

import gspread
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(
    page_title="Keep AI Archive",
    page_icon="▪",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# 범용 8대 기본 카테고리
DEFAULT_CATEGORIES = ["Book", "Invest", "Tech", "Think", "Write", "Work", "Life", "ETC"]

# 3가지 프리미엄 테마 팔레트
THEMES = {
    "Editorial Paper": {
        "bg": "#FAF9F6",
        "surface": "#FFFFFF",
        "surface_alt": "#F3F1EC",
        "border": "#E5E2DA",
        "text": "#18181B",
        "subtext": "#71717A",
        "accent": "#9A3412",
        "accent_soft": "#FEF2F2",
        "accent_border": "#F5D0C5",
        "btn_bg": "#18181B",
        "btn_text": "#FAF9F6",
        "title_font": "'Noto Serif KR', Georgia, serif",
    },
    "Pure Minimal": {
        "bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "border": "#E2E8F0",
        "text": "#0F172A",
        "subtext": "#64748B",
        "accent": "#1D4ED8",
        "accent_soft": "#EFF6FF",
        "accent_border": "#DBEAFE",
        "btn_bg": "#0F172A",
        "btn_text": "#FFFFFF",
        "title_font": "'Pretendard', -apple-system, sans-serif",
    },
    "Midnight Dark": {
        "bg": "#09090B",
        "surface": "#121215",
        "surface_alt": "#18181B",
        "border": "#27272A",
        "text": "#FAFAFA",
        "subtext": "#A1A1AA",
        "accent": "#E4E4E7",
        "accent_soft": "#1F1F23",
        "accent_border": "#3F3F46",
        "btn_bg": "#FAFAFA",
        "btn_text": "#09090B",
        "title_font": "'Pretendard', -apple-system, sans-serif",
    },
}


def get_secret(key: str, default: str | None = None) -> str | None:
    try:
        if key in st.secrets:
            return st.secrets[key]
    except Exception:
        pass
    return os.getenv(key, default)


def inject_env_for_backend():
    for key in ["GKEEP_EMAIL", "GKEEP_MASTER_TOKEN", "GEMINI_API_KEY", "SPREADSHEET_ID"]:
        val = get_secret(key)
        if val:
            os.environ[key] = val

    creds_json_str = get_secret("GOOGLE_CREDS_JSON")
    if creds_json_str:
        os.environ["GOOGLE_CREDS_JSON"] = creds_json_str


@st.cache_resource
def get_gspread_client():
    creds_json_str = get_secret("GOOGLE_CREDS_JSON")
    if creds_json_str:
        creds_dict = json.loads(creds_json_str)
        return gspread.service_account_from_dict(creds_dict)

    creds_path = get_secret("GOOGLE_CREDS_PATH", "credentials.json")
    return gspread.service_account(filename=creds_path)


@st.cache_data(ttl=60)
def load_notes_df() -> pd.DataFrame:
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    if not spreadsheet_id:
        return pd.DataFrame()

    gc = get_gspread_client()
    sheet = gc.open_by_key(spreadsheet_id).sheet1
    records = sheet.get_all_records()

    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    # Google Sheets 실제 행 번호 보존 (헤더가 1행이므로 데이터는 2행부터 시작)
    df["_sheet_row"] = range(2, len(df) + 2)
    return df.iloc[::-1].reset_index(drop=True)


@st.cache_data(ttl=60)
def load_user_settings() -> dict:
    default_settings = {
        "categories": DEFAULT_CATEGORIES.copy(),
        "keywords": [],
        "tag_count": 6,
        "theme": "Editorial Paper",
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
                "A1:B5",
                [
                    ["항목", "값"],
                    ["카테고리", ", ".join(DEFAULT_CATEGORIES)],
                    ["관심키워드", ""],
                    ["키워드개수", "6"],
                    ["테마", "Editorial Paper"],
                ],
            )
            return default_settings

        settings = default_settings.copy()
        for row in ws.get_all_records():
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
            elif item == "테마" and val in THEMES:
                settings["theme"] = val
        return settings
    except Exception:
        return default_settings


def save_user_settings(categories_text: str, keywords_text: str, tag_count: int, theme_name: str):
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    gc = get_gspread_client()
    spreadsheet = gc.open_by_key(spreadsheet_id)

    try:
        ws = spreadsheet.worksheet("설정")
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title="설정", rows=15, cols=3)

    cleaned_cats = [c.strip() for c in categories_text.split(",") if c.strip()]
    if not cleaned_cats:
        cleaned_cats = DEFAULT_CATEGORIES.copy()

    cleaned_keywords = [k.strip().lstrip("#") for k in keywords_text.split(",") if k.strip()]

    ws.clear()
    ws.update(
        "A1:B5",
        [
            ["항목", "값"],
            ["카테고리", ", ".join(cleaned_cats)],
            ["관심키워드", ", ".join(cleaned_keywords)],
            ["키워드개수", str(tag_count)],
            ["테마", theme_name],
        ],
    )


def update_single_note_meta(sheet_row: int, new_category: str, new_tags_str: str):
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    gc = get_gspread_client()
    sheet = gc.open_by_key(spreadsheet_id).sheet1

    cleaned_tags = []
    for t in new_tags_str.split(","):
        clean_t = t.strip().replace(" ", "")
        if clean_t:
            cleaned_tags.append(clean_t if clean_t.startswith("#") else f"#{clean_t}")

    sheet.update_cell(sheet_row, 2, new_category.strip())
    sheet.update_cell(sheet_row, 7, ", ".join(cleaned_tags))


def save_briefing_to_sheet(period_label: str, mode: str, focus_query: str, content: str):
    spreadsheet_id = get_secret("SPREADSHEET_ID")
    gc = get_gspread_client()
    spreadsheet = gc.open_by_key(spreadsheet_id)

    try:
        ws = spreadsheet.worksheet("브리핑")
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title="브리핑", rows=200, cols=5)
        ws.append_row(["생성일시", "분석기간", "브리핑유형", "요청질문", "브리핑내용"])

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    ws.append_row([now_str, period_label, mode, focus_query, content[:45000]])


def extract_original_text(row: pd.Series | dict) -> str:
    for col_name in ["원문 메모", "원문", "메모 원문", "본문"]:
        if col_name in row and pd.notna(row[col_name]):
            val = str(row[col_name]).strip()
            if val and val.lower() not in ("nan", "none"):
                return val
    return ""


def linkify_html(text: str) -> str:
    escaped = html.escape(text)
    return re.sub(
        r"(https?://[^\s<]+)",
        r'<a href="\1" target="_blank" rel="noopener noreferrer" style="text-decoration:underline; font-weight:500;">\1</a>',
        escaped,
    )


# --- 설정 및 테마 적용 ---
settings = load_user_settings()
active_theme_name = st.session_state.get("theme_override", settings["theme"])
T = THEMES.get(active_theme_name, THEMES["Editorial Paper"])

st.markdown(
    f"""
    <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
    @import url('https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@600;700&display=swap');

    /* Streamlit 기본 상단 툴바 및 불필요 여백 숨김 */
    #MainMenu, footer, header[data-testid="stHeader"] {{
        visibility: hidden;
        height: 0;
    }}

    html, body, [class*="css"] {{
        font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
        background-color: {T['bg']};
        color: {T['text']};
    }}

    .stApp {{
        background-color: {T['bg']};
    }}

    .block-container {{
        padding-top: 1.5rem;
        padding-bottom: 4rem;
        max-width: 740px;
    }}

    /* 마스트헤드 헤더 */
    .masthead {{
        border-bottom: 1px solid {T['border']};
        padding-bottom: 1rem;
        margin-bottom: 0.9rem;
    }}
    .masthead-kicker {{
        font-size: 0.68rem;
        font-weight: 700;
        letter-spacing: 0.14em;
        text-transform: uppercase;
        color: {T['accent']};
        margin-bottom: 0.25rem;
    }}
    .masthead-title {{
        font-family: {T['title_font']};
        font-size: 1.6rem;
        font-weight: 700;
        color: {T['text']};
        letter-spacing: -0.025em;
        line-height: 1.25;
        margin: 0;
    }}
    .masthead-sub {{
        font-size: 0.78rem;
        color: {T['subtext']};
        margin-top: 0.35rem;
    }}

    /* 범용 카테고리 인덱스 스트립 */
    .cat-strip {{
        display: flex;
        flex-wrap: wrap;
        gap: 0.45rem 1.05rem;
        padding: 0.65rem 0.9rem;
        background-color: {T['surface_alt']};
        border: 1px solid {T['border']};
        border-radius: 8px;
        margin-bottom: 1.1rem;
    }}
    .cat-strip-item {{
        font-size: 0.78rem;
        color: {T['subtext']};
        display: inline-flex;
        align-items: baseline;
        gap: 0.3rem;
    }}
    .cat-strip-num {{
        font-weight: 700;
        color: {T['text']};
        font-variant-numeric: tabular-nums;
    }}

    /* 버튼 스타일 */
    .stButton > button {{
        background-color: {T['btn_bg']} !important;
        color: {T['btn_text']} !important;
        border: 1px solid {T['btn_bg']} !important;
        border-radius: 8px !important;
        font-size: 0.8rem !important;
        font-weight: 600 !important;
        padding: 0.45rem 0.85rem !important;
        transition: opacity 0.15s ease;
    }}
    .stButton > button:hover {{
        opacity: 0.86;
    }}

    /* 탭 내비게이션 */
    .stTabs [data-baseweb="tab-list"] {{
        gap: 1rem;
        border-bottom: 1px solid {T['border']};
        overflow-x: auto;
    }}
    .stTabs [data-baseweb="tab"] {{
        font-size: 0.84rem;
        font-weight: 600;
        color: {T['subtext']};
        padding: 0.5rem 0.1rem;
        background: transparent !important;
    }}
    .stTabs [aria-selected="true"] {{
        color: {T['text']} !important;
        font-weight: 700 !important;
        border-bottom: 2px solid {T['text']} !important;
    }}

    /* 입력창 */
    .stTextInput input, .stTextArea textarea, [data-baseweb="select"] > div {{
        background-color: {T['surface']} !important;
        border: 1px solid {T['border']} !important;
        border-radius: 8px !important;
        font-size: 0.84rem !important;
        color: {T['text']} !important;
    }}

    /* 아티클 카드 */
    [data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {T['surface']} !important;
        border: 1px solid {T['border']} !important;
        border-radius: 12px !important;
        padding: 0.25rem 0.35rem !important;
        margin-bottom: 0.65rem !important;
    }}

    .card-header {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 0.4rem;
    }}
    .cat-badge {{
        font-size: 0.7rem;
        font-weight: 700;
        letter-spacing: 0.02em;
        padding: 0.16rem 0.52rem;
        border-radius: 5px;
        background-color: {T['surface_alt']};
        color: {T['text']};
        border: 1px solid {T['border']};
    }}
    .cat-badge-accent {{
        background-color: {T['accent_soft']};
        color: {T['accent']};
        border-color: {T['accent_border']};
    }}
    .card-time {{
        font-size: 0.73rem;
        color: {T['subtext']};
        font-variant-numeric: tabular-nums;
    }}
    .card-title {{
        font-family: {T['title_font']};
        font-size: 1.06rem;
        font-weight: 700;
        color: {T['text']};
        line-height: 1.4;
        margin: 0.2rem 0 0.4rem 0;
        letter-spacing: -0.02em;
    }}
    .card-summary {{
        font-size: 0.87rem;
        color: {T['subtext']};
        line-height: 1.62;
        margin-bottom: 0.65rem;
    }}
    .tag-wrap {{
        display: flex;
        flex-wrap: wrap;
        gap: 0.32rem;
        margin-bottom: 0.2rem;
    }}
    .tag-chip {{
        font-size: 0.72rem;
        font-weight: 500;
        color: {T['subtext']};
        background-color: {T['surface_alt']};
        border: 1px solid {T['border']};
        padding: 0.1rem 0.48rem;
        border-radius: 5px;
    }}

    /* 모달 & 브리핑 박스 */
    .reader-label {{
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: {T['subtext']};
        margin-top: 0.85rem;
        margin-bottom: 0.35rem;
    }}
    .original-reader-box {{
        background-color: {T['surface_alt']};
        border: 1px solid {T['border']};
        border-radius: 10px;
        padding: 1rem 1.05rem;
        font-size: 0.9rem;
        color: {T['text']};
        line-height: 1.78;
        white-space: pre-wrap;
        word-break: break-word;
    }}
    .insight-reader-box {{
        background-color: {T['surface']};
        border-left: 2px solid {T['text']};
        padding: 0.6rem 0.85rem;
        font-size: 0.85rem;
        color: {T['text']};
        line-height: 1.65;
        white-space: pre-wrap;
    }}
    .briefing-card {{
        background-color: {T['surface']};
        border: 1px solid {T['border']};
        border-radius: 12px;
        padding: 1.25rem 1.3rem;
        line-height: 1.75;
        font-size: 0.9rem;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)


# --- 원문 및 상세 리더 모달 팝업 ---
@st.dialog("Keep 원문 및 상세", width="large")
def open_note_reader_dialog(note_dict: dict, categories: list[str]):
    cat_val = str(note_dict.get("카테고리", ""))
    date_val = str(note_dict.get("처리일시", ""))
    title_val = str(note_dict.get("제목", "(제목 없음)"))
    source_val = str(note_dict.get("출처/메타정보", "")).strip()
    summary_val = str(note_dict.get("핵심 요약", "")).strip()
    insights_val = str(note_dict.get("주요 인사이트", "")).strip()
    tags_val = str(note_dict.get("태그", "")).strip()
    orig_val = extract_original_text(note_dict)

    st.markdown(
        f"""
        <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.4rem;">
            <span class="cat-badge">{html.escape(cat_val)}</span>
            <span class="card-time">{html.escape(date_val)}</span>
        </div>
        <h3 style="margin:0 0 0.3rem 0; font-size:1.2rem; line-height:1.35;">{html.escape(title_val)}</h3>
        """,
        unsafe_allow_html=True,
    )
    if source_val and source_val.lower() != "nan":
        st.caption(f"출처 · {source_val}")

    # 1) Keep 원문 전체를 가장 먼저 쾌적하게 열람
    st.markdown('<div class="reader-label">Original Keep Memo (원문 전체)</div>', unsafe_allow_html=True)
    if orig_val:
        st.markdown(
            f'<div class="original-reader-box">{linkify_html(orig_val)}</div>',
            unsafe_allow_html=True,
        )
    else:
        st.info("저장된 원문 본문이 없는 기록입니다.")

    # 2) AI 요약 및 핵심 인사이트
    if summary_val and summary_val.lower() != "nan":
        st.markdown('<div class="reader-label">Summary</div>', unsafe_allow_html=True)
        st.write(summary_val)

    if insights_val and insights_val.lower() != "nan":
        st.markdown('<div class="reader-label">Key Insights</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="insight-reader-box">{html.escape(insights_val)}</div>',
            unsafe_allow_html=True,
        )

    # 3) 카테고리 및 디테일 태그 직접 보정 기능
    with st.expander("카테고리 · 키워드 태그 수정"):
        cat_options = categories if cat_val in categories else [cat_val] + categories
        new_cat = st.selectbox(
            "카테고리",
            options=cat_options,
            index=cat_options.index(cat_val) if cat_val in cat_options else 0,
            key=f"dlg_cat_{note_dict.get('_sheet_row')}",
        )
        new_tags = st.text_input(
            "디테일 키워드 태그 (쉼표 구분)",
            value="" if tags_val.lower() == "nan" else tags_val,
            key=f"dlg_tags_{note_dict.get('_sheet_row')}",
        )
        if st.button("변경사항 저장", key=f"dlg_save_{note_dict.get('_sheet_row')}", use_container_width=True):
            try:
                update_single_note_meta(int(note_dict["_sheet_row"]), new_cat, new_tags)
                st.cache_data.clear()
                st.toast("카테고리와 태그가 수정되었습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"수정 중 오류가 발생했습니다: {e}")


# --- 데이터 로드 ---
df = load_notes_df()
user_categories = settings["categories"]

last_updated = str(df.iloc[0].get("처리일시", "-")) if not df.empty else "-"
total_count = len(df)

# --- 상단 마스트헤드 ---
col_head, col_sync = st.columns([4, 1.15])
with col_head:
    st.markdown(
        f"""
        <div class="masthead">
            <div class="masthead-kicker">Personal Knowledge Archive</div>
            <h1 class="masthead-title">Keep AI 아카이브</h1>
            <div class="masthead-sub">최근 업데이트 {html.escape(last_updated)} &nbsp;·&nbsp; 전체 {total_count}건</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with col_sync:
    st.write("")
    if st.button("동기화", use_container_width=True, help="Keep 새 메모를 가져와 자동 분류합니다"):
        with st.spinner("새 메모 수집 및 자동 분류 중..."):
            try:
                inject_env_for_backend()
                import keep_to_sheets

                keep_to_sheets.main()
                st.cache_data.clear()
                st.toast("최신 Keep 메모 동기화 및 자동 분류가 완료되었습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"동기화 오류: {e}")

# --- 범용 카테고리 인덱스 스트립 ---
if not df.empty and "카테고리" in df.columns:
    cat_counts = df["카테고리"].value_counts().to_dict()
    strip_html = []
    for c_name in user_categories:
        cnt = cat_counts.get(c_name, 0)
        strip_html.append(
            f'<span class="cat-strip-item">{html.escape(c_name)} '
            f'<span class="cat-strip-num">{cnt}</span></span>'
        )
    for other_cat, cnt in cat_counts.items():
        if other_cat not in user_categories and str(other_cat).strip():
            strip_html.append(
                f'<span class="cat-strip-item">{html.escape(str(other_cat))} '
                f'<span class="cat-strip-num">{cnt}</span></span>'
            )
    if strip_html:
        st.markdown(f'<div class="cat-strip">{"".join(strip_html)}</div>', unsafe_allow_html=True)

# --- 메인 탭 구성 ---
tab_names = ["전체"] + user_categories + ["트렌드 브리핑", "설정"]
tabs = st.tabs(tab_names)

# 1) 전체 및 카테고리별 원문 아카이브 탭
for tab, cat in zip(tabs[:-2], tab_names[:-2]):
    with tab:
        if df.empty:
            st.info("아직 저장된 메모가 없습니다. Google Keep에 메모를 작성하면 자동으로 분류됩니다.")
            continue

        filtered = df if cat == "전체" else df[df["카테고리"] == cat]

        c_search, c_tags = st.columns([1.25, 1])
        with c_search:
            search_query = st.text_input(
                "검색",
                key=f"search_{cat}",
                placeholder="제목, 요약, 원문 내용, 출처 검색",
                label_visibility="collapsed",
            )

        tag_counter: Counter = Counter()
        for raw in filtered["태그"].dropna():
            for t in str(raw).split(","):
                clean_t = t.strip()
                if clean_t:
                    tag_counter[clean_t] += 1
        popular_tags = [tag for tag, _ in tag_counter.most_common(60)]

        with c_tags:
            selected_tags = st.multiselect(
                "디테일 키워드",
                options=popular_tags,
                key=f"tags_{cat}",
                placeholder="디테일 태그 (#카뮈, #반도체...)",
                label_visibility="collapsed",
            )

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
            def has_all_tags(raw_tags: str) -> bool:
                note_tags = {t.strip() for t in str(raw_tags).split(",") if t.strip()}
                return all(sel in note_tags for sel in selected_tags)

            filtered = filtered[filtered["태그"].apply(has_all_tags)]

        st.caption(f"Archive · {len(filtered)}건")

        if filtered.empty:
            st.info("선택한 조건에 해당하는 기록이 없습니다.")
            continue

        for idx, row in filtered.iterrows():
            with st.container(border=True):
                cat_label = html.escape(str(row.get("카테고리", "")))
                date_str = html.escape(str(row.get("처리일시", "")))
                title_str = html.escape(str(row.get("제목", "(제목 없음)")))
                summary_str = html.escape(str(row.get("핵심 요약", "")))

                accent_cls = "cat-badge cat-badge-accent" if cat_label in ("Invest", "Tech") else "cat-badge"

                st.markdown(
                    f"""
                    <div class="card-header">
                        <span class="{accent_cls}">{cat_label}</span>
                        <span class="card-time">{date_str}</span>
                    </div>
                    <div class="card-title">{title_str}</div>
                    <div class="card-summary">{summary_str}</div>
                    """,
                    unsafe_allow_html=True,
                )

                raw_tags = str(row.get("태그", ""))
                if raw_tags and raw_tags.lower() != "nan":
                    chips = "".join(
                        f'<span class="tag-chip">{html.escape(t.strip())}</span>'
                        for t in raw_tags.split(",")
                        if t.strip()
                    )
                    st.markdown(f'<div class="tag-wrap">{chips}</div>', unsafe_allow_html=True)

                c_src, c_open = st.columns([3.2, 1.1])
                with c_src:
                    src_txt = str(row.get("출처/메타정보", "")).strip()
                    if src_txt and src_txt.lower() != "nan":
                        st.caption(src_txt)
                with c_open:
                    if st.button(
                        "원문 보기",
                        key=f"open_{cat}_{row.get('_sheet_row', idx)}",
                        use_container_width=True,
                    ):
                        open_note_reader_dialog(row.to_dict(), user_categories)

# 2) 요청 시에만 실행되는 시계열 · 관심사 · 트렌드 AI 브리핑 탭
with tabs[-2]:
    st.markdown("#### 시계열 관심사 · 트렌드 AI 브리핑")
    st.caption(
        "평소에는 토큰을 쓰지 않고 시계열 기록 흐름과 키워드 분포만 보여주며, "
        "원하실 때 버튼을 누르면 AI가 관심사 변화와 핵심 인사이트를 종합 브리핑합니다."
    )

    if df.empty:
        st.info("분석할 메모 데이터가 아직 없습니다.")
    else:
        b_col1, b_col2 = st.columns(2)
        with b_col1:
            period_choice = st.selectbox(
                "분석 기간",
                options=["최근 7일", "최근 30일", "최근 90일", "전체 기간"],
                index=1,
            )
        with b_col2:
            scope_cat = st.selectbox(
                "대상 카테고리",
                options=["전체 분야"] + user_categories,
                index=0,
            )

        focus_kw = st.text_input(
            "특정 키워드 필터 (선택사항)",
            placeholder="예: 반도체, 글쓰기, 카뮈 (비워두면 기간 내 전체 분석)",
        )

        # 날짜 파싱 및 기간 필터링
        work_df = df.copy()
        work_df["_dt"] = pd.to_datetime(work_df["처리일시"], errors="coerce")

        now_dt = datetime.now()
        if period_choice == "최근 7일":
            work_df = work_df[work_df["_dt"] >= (now_dt - timedelta(days=7))]
        elif period_choice == "최근 30일":
            work_df = work_df[work_df["_dt"] >= (now_dt - timedelta(days=30))]
        elif period_choice == "최근 90일":
            work_df = work_df[work_df["_dt"] >= (now_dt - timedelta(days=90))]

        if scope_cat != "전체 분야":
            work_df = work_df[work_df["카테고리"] == scope_cat]

        if focus_kw.strip():
            fk = focus_kw.strip().lower().lstrip("#")
            orig_s = (
                work_df["원문 메모"].astype(str).str.lower()
                if "원문 메모" in work_df.columns
                else pd.Series("", index=work_df.index)
            )
            work_df = work_df[
                work_df["제목"].astype(str).str.lower().str.contains(fk, na=False)
                | work_df["핵심 요약"].astype(str).str.lower().str.contains(fk, na=False)
                | work_df["태그"].astype(str).str.lower().str.contains(fk, na=False)
                | orig_s.str.contains(fk, na=False)
            ]

        st.caption(f"선택 조건에 해당하는 기록: 총 {len(work_df)}건")

        # 시계열 차트 및 키워드 분포 (AI 호출 없이 즉시 시각화)
        if not work_df.empty:
            valid_dates = work_df.dropna(subset=["_dt"]).copy()
            if not valid_dates.empty:
                valid_dates["날짜"] = valid_dates["_dt"].dt.strftime("%Y-%m-%d")
                ts_counts = valid_dates.groupby("날짜").size().rename("기록 수")
                st.bar_chart(ts_counts, height=170, use_container_width=True)

            kw_counter: Counter = Counter()
            for raw in work_df["태그"].dropna():
                for t in str(raw).split(","):
                    clean_t = t.strip()
                    if clean_t:
                        kw_counter[clean_t] += 1

            if kw_counter:
                top_chips = "".join(
                    f'<span class="tag-chip">{html.escape(k)} · {v}</span>'
                    for k, v in kw_counter.most_common(15)
                )
                st.markdown(f'<div class="tag-wrap" style="margin-bottom:1rem;">{top_chips}</div>', unsafe_allow_html=True)

        st.divider()

        briefing_mode = st.selectbox(
            "AI 브리핑 유형 선택",
            options=[
                "시계열 관심사 흐름 & 현재 TREND",
                "관련 메모 통합 인사이트 브리핑",
                "분야 간 연결점 & 아이디어 도출",
            ],
        )
        custom_prompt = st.text_input(
            "추가 질문 또는 정리 방향 (선택사항)",
            placeholder="예: 최근 내 생각과 관심사가 어떻게 변했는지 핵심만 브리핑해줘",
        )

        if st.button("AI 브리핑 생성", use_container_width=True, disabled=work_df.empty):
            with st.spinner("시계열 기록을 분석하여 브리핑을 작성하는 중..."):
                try:
                    inject_env_for_backend()
                    import keep_to_sheets

                    records_list = work_df.drop(columns=["_dt"], errors="ignore").to_dict(orient="records")
                    label_desc = f"{period_choice} / {scope_cat}" + (
                        f" / 키워드:{focus_kw}" if focus_kw.strip() else ""
                    )
                    briefing_md = keep_to_sheets.generate_ai_briefing(
                        records=records_list,
                        briefing_mode=briefing_mode,
                        custom_request=custom_prompt,
                        period_label=label_desc,
                    )
                    st.session_state["last_briefing"] = {
                        "period": label_desc,
                        "mode": briefing_mode,
                        "query": custom_prompt,
                        "content": briefing_md,
                    }
                except Exception as e:
                    st.error(f"브리핑 생성 중 오류가 발생했습니다: {e}")

        if "last_briefing" in st.session_state:
            b_data = st.session_state["last_briefing"]
            st.markdown(
                f'<div class="reader-label">AI Briefing · {html.escape(b_data["period"])}</div>',
                unsafe_allow_html=True,
            )
            with st.container(border=True):
                st.markdown(b_data["content"])

            if st.button("이 브리핑을 Google Sheets '브리핑' 탭에 보관", use_container_width=True):
                try:
                    save_briefing_to_sheet(
                        b_data["period"],
                        b_data["mode"],
                        b_data["query"],
                        b_data["content"],
                    )
                    st.toast("Google Sheets '브리핑' 시트에 저장되었습니다.")
                except Exception as e:
                    st.error(f"저장 오류: {e}")

# 3) 설정 탭 (테마, 범용 카테고리, 우선 키워드, 기존 기록 일괄 재분류)
with tabs[-1]:
    st.markdown("#### 아카이브 환경 및 분류 설정")

    with st.form("archive_settings_form"):
        theme_choice = st.selectbox(
            "화면 디자인 테마",
            options=list(THEMES.keys()),
            index=list(THEMES.keys()).index(active_theme_name),
        )

        categories_input = st.text_input(
            "범용 카테고리 목록 (쉼표로 구분)",
            value=", ".join(user_categories),
            help="기본 추천: Book, Invest, Tech, Think, Write, Work, Life, ETC",
        )

        keywords_input = st.text_area(
            "우선 추출 관심 키워드 (쉼표로 구분)",
            value=", ".join(settings["keywords"]),
            placeholder="예: 카뮈, 반도체, 글쓰기, 엔비디아, 자산배분, 액체냉각",
            help="메모 내용과 연관될 때 우선적으로 추출할 디테일 태그 목록입니다.",
            height=95,
        )

        tag_count_input = st.slider(
            "메모당 디테일 태그 추출 개수",
            min_value=3,
            max_value=10,
            value=settings["tag_count"],
        )

        if st.form_submit_button("설정 저장", use_container_width=True):
            try:
                save_user_settings(
                    categories_input,
                    keywords_input,
                    tag_count_input,
                    theme_choice,
                )
                st.session_state["theme_override"] = theme_choice
                st.cache_data.clear()
                st.success("설정이 저장되었습니다.")
                st.rerun()
            except Exception as e:
                st.error(f"설정 저장 오류: {e}")

    st.divider()
    st.markdown("#### 기존 기록 새 기준으로 일괄 재분류")
    st.caption(
        "이미 저장된 기존 메모들을 현재 설정된 범용 카테고리(Book, Invest, Tech, Think, Write, Work, Life, ETC)와 "
        "디테일 태그 기준으로 한 번에 다시 정리합니다. (작성일시와 원문 메모는 그대로 유지됩니다.)"
    )
    if st.button("기존 기록 전체 재분류 실행", use_container_width=True):
        progress_bar = st.progress(0, text="기존 기록 재분류 준비 중...")
        try:
            inject_env_for_backend()
            import keep_to_sheets

            def on_progress(done, total):
                progress_bar.progress(done / total, text=f"재분류 진행 중... ({done}/{total}건)")

            count = keep_to_sheets.reclassify_existing_rows(progress_callback=on_progress)
            st.cache_data.clear()
            st.success(f"총 {count}건의 기존 기록이 새 카테고리와 디테일 태그로 재분류되었습니다!")
            st.rerun()
        except Exception as e:
            st.error(f"재분류 중 오류가 발생했습니다: {e}")
