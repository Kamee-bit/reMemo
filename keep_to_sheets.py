import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import gkeepapi
import gspread
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from youtube_transcript_api import YouTubeTranscriptApi

# 1. 환경변수 로드
load_dotenv()

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
DONE_LABEL_NAME = "정리완료"
BATCH_SIZE = 10

# 보편적·범용적 8대 기본 카테고리
DEFAULT_CATEGORIES = [
    "Book",    # 독서 기록, 책 발췌, 저자·인문·문학
    "Invest",  # 주식, 산업·기업 분석, 경제, 자산배분
    "Tech",    # AI, 반도체, 소프트웨어, IT 인프라·기술 트렌드
    "Think",   # 사색, 철학, 마인드셋, 의사결정 원칙
    "Write",   # 글쓰기 소재, 문장 수집, 카피라이팅, 에세이 초안
    "Work",    # 업무 인사이트, 기획, 프로젝트, 생산성·커리어
    "Life",    # 일상 기록, 건강, 여행, 취향, 생활
    "ETC",     # 기타 미분류 메모
]

CATEGORY_GUIDE = """
- Book: 독서 기록, 책 밑줄/발췌, 저자·문학·인문 교양 메모
- Invest: 주식, 기업/산업 분석, 거시경제, 부동산, 자산배분, 투자 원칙
- Tech: AI, 반도체, 소프트웨어, IT 인프라, 기술 동향 및 테크 리서치
- Think: 개인적 단상, 철학, 마인드셋, 의사결정 기준, 삶의 태도
- Write: 글쓰기 소재, 좋은 문장·표현 수집, 카피라이팅, 에세이·콘텐츠 초안
- Work: 업무 인사이트, 기획, 프로젝트, 협업, 생산성·커리어
- Life: 일상 메모, 건강, 운동, 여행, 취향, 생활 팁
- ETC: 위 7개 범주에 명확히 속하지 않는 기타 메모
""".strip()


# 2. Gemini 구조화 출력용 JSON 스키마 (일괄 배치 분류용)
class BatchNoteItem(BaseModel):
    index: int = Field(description="입력된 메모의 고유 번호(index)")
    category: str = Field(
        description="제시된 범용 카테고리 목록 중 가장 적합한 카테고리 1개"
    )
    title: str = Field(
        description="내용을 한눈에 파악할 수 있는 간결하고 정제된 제목 (30자 이내)"
    )
    summary: str = Field(
        description="핵심 내용을 1~2문장으로 담백하게 요약"
    )
    key_takeaways: list[str] = Field(
        description="기억해둘 핵심 포인트 또는 인용구 1~3개"
    )
    source_info: str = Field(
        description="책 제목/저자, 영상 주제, 또는 핵심 출처 (없으면 빈 문자열)"
    )
    tags: list[str] = Field(
        description="구체적이고 디테일한 키워드 태그 목록 (반드시 '#'으로 시작, 예: #카뮈, #반도체, #글쓰기)"
    )


class BatchClassificationResponse(BaseModel):
    items: list[BatchNoteItem]


# 3. 유튜브 URL 감지 및 자막 추출
def extract_youtube_transcript(text: str) -> str | None:
    pattern = r"(?:youtube\.com\/(?:watch\?v=|shorts\/|embed\/)|youtu\.be\/)([a-zA-Z0-9_-]{11})"
    match = re.search(pattern, text)
    if not match:
        return None

    video_id = match.group(1)
    try:
        ytt_api = YouTubeTranscriptApi()
        fetched = ytt_api.fetch(video_id, languages=["ko", "en"])
        full_text = " ".join(snippet.text for snippet in fetched)
        return full_text[:8000]
    except Exception:
        return None


# 4. Google Sheets 연결 및 설정 로드
def get_spreadsheet():
    creds_json_str = os.getenv("GOOGLE_CREDS_JSON")
    if creds_json_str:
        gc = gspread.service_account_from_dict(json.loads(creds_json_str))
    else:
        creds_path = os.getenv("GOOGLE_CREDS_PATH", "credentials.json")
        gc = gspread.service_account(filename=creds_path)

    return gc.open_by_key(os.environ["SPREADSHEET_ID"])


def init_google_sheets():
    spreadsheet = get_spreadsheet()
    sheet = spreadsheet.sheet1

    if not sheet.row_values(1):
        sheet.append_row([
            "처리일시",
            "카테고리",
            "제목",
            "핵심 요약",
            "주요 인사이트",
            "출처/메타정보",
            "태그",
            "원문 메모",
        ])

    settings = {
        "categories": DEFAULT_CATEGORIES.copy(),
        "keywords": [],
        "tag_count": 6,
    }
    try:
        ws_settings = spreadsheet.worksheet("설정")
        for row in ws_settings.get_all_records():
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
    except gspread.WorksheetNotFound:
        pass

    return sheet, settings


# 5. 여러 메모를 한 번의 호출로 일괄 분류 + 디테일 태깅 (토큰 및 속도 최적화)
def classify_notes_batch(
    client: genai.Client,
    items_payload: list[dict],
    settings: dict,
) -> dict[int, BatchNoteItem]:
    categories = settings["categories"]
    categories_str = ", ".join(categories)
    tag_count = settings["tag_count"]
    custom_keywords = settings["keywords"]

    rules = [
        f"1. category는 반드시 다음 범용 카테고리 목록 중 하나만 정확히 선택하세요: [{categories_str}]",
        f"   [카테고리 기준 참고]\n{CATEGORY_GUIDE}",
        f"2. tags는 각 메모의 구체적인 대상·인물·책·기업·세부 개념을 담은 디테일 키워드를 {tag_count}개 내외로 추출하고, 모든 태그 앞에 '#'을 붙이세요. (예: #카뮈, #반도체, #글쓰기, #액체냉각)",
        "   ※ '#메모', '#생각', '#정리', '#정보' 같은 너무 뻔하고 포괄적인 태그는 피하세요.",
        "3. summary는 원문을 대체하는 긴 글이 아니라, 목록에서 내용을 빠르게 식별할 수 있도록 1~2문장으로 담백하게 작성하세요.",
    ]
    if custom_keywords:
        kw_str = ", ".join(custom_keywords)
        rules.append(
            f"4. [우선 관심 키워드]: [{kw_str}]. 메모 맥락이 이 키워드들과 연관된다면 해당 키워드를 '#키워드' 형태로 tags에 우선 포함하세요."
        )

    notes_blocks = []
    for item in items_payload:
        block = (
            f"--- [메모 index: {item['index']}] ---\n"
            f"제목: {item['title'] or '(제목 없음)'}\n"
            f"본문:\n{item['text'][:4000]}"
        )
        if item.get("transcript"):
            block += f"\n유튜브 자막 일부:\n{item['transcript'][:3000]}"
        notes_blocks.append(block)

    prompt = (
        "다음 개인 메모 목록을 분석하여 각 메모의 index에 맞춰 JSON 스키마대로 분류 및 태깅하세요.\n\n"
        + "\n".join(rules)
        + "\n\n"
        + "\n\n".join(notes_blocks)
    )

    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=BatchClassificationResponse,
            temperature=0.2,
        ),
    )
    parsed = BatchClassificationResponse.model_validate_json(response.text)

    result_map: dict[int, BatchNoteItem] = {}
    fallback_cat = "ETC" if "ETC" in categories else categories[-1]

    for res in parsed.items:
        # 카테고리 유효성 보정
        if res.category not in categories:
            matched = next(
                (c for c in categories if c.lower() == res.category.strip().lower()),
                fallback_cat,
            )
            res.category = matched

        # 태그 '#' 접두사 및 공백 정제
        cleaned_tags = []
        for t in res.tags:
            clean_t = t.strip().replace(" ", "")
            if clean_t:
                cleaned_tags.append(clean_t if clean_t.startswith("#") else f"#{clean_t}")
        res.tags = cleaned_tags
        result_map[res.index] = res

    return result_map


def format_note_timestamp(note) -> str:
    """Keep 메모의 실제 작성/수정 시각을 KST 문자열로 변환합니다."""
    kst = timezone(timedelta(hours=9))
    try:
        dt = getattr(note.timestamps, "updated", None) or getattr(note.timestamps, "created", None)
        if dt:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(kst).strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass
    return datetime.now(kst).strftime("%Y-%m-%d %H:%M")


# 6. 기존 시트 기록 일괄 재분류 기능 (설정 탭에서 호출 가능)
def reclassify_existing_rows(progress_callback=None) -> int:
    gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    sheet, settings = init_google_sheets()

    all_values = sheet.get_all_values()
    if len(all_values) <= 1:
        return 0

    headers = all_values[0]
    rows = all_values[1:]

    idx_cat = headers.index("카테고리") if "카테고리" in headers else 1
    idx_title = headers.index("제목") if "제목" in headers else 2
    idx_orig = headers.index("원문 메모") if "원문 메모" in headers else 7

    total = len(rows)
    updated_count = 0

    for start in range(0, total, 15):
        chunk = rows[start : start + 15]
        payload = []
        for offset, r in enumerate(chunk):
            orig_text = r[idx_orig] if len(r) > idx_orig and r[idx_orig].strip() else (
                r[idx_title] if len(r) > idx_title else ""
            )
            title_hint = r[idx_title] if len(r) > idx_title else ""
            payload.append({
                "index": start + offset,
                "title": title_hint,
                "text": orig_text,
                "transcript": None,
            })

        classified_map = classify_notes_batch(gemini_client, payload, settings)

        batch_cells = []
        for offset, r in enumerate(chunk):
            row_idx = start + offset
            sheet_row_num = row_idx + 2
            item = classified_map.get(row_idx)
            if not item:
                continue

            insights_str = "\n".join(f"• {x}" for x in item.key_takeaways)
            tags_str = ", ".join(item.tags)

            # B열(카테고리)~G열(태그)만 갱신하고, A열(작성일시)과 H열(원문 메모)은 원형 보존
            batch_cells.append({
                "range": f"B{sheet_row_num}:G{sheet_row_num}",
                "values": [[
                    item.category,
                    item.title,
                    item.summary,
                    insights_str,
                    item.source_info,
                    tags_str,
                ]],
            })
            updated_count += 1

        if batch_cells:
            sheet.batch_update(batch_cells)

        if progress_callback:
            progress_callback(min(start + 15, total), total)

        time.sleep(1.5)

    return updated_count


# 7. 요청 시 실행되는 시계열 · 관심사 · 트렌드 AI 브리핑 생성기
def generate_ai_briefing(
    records: list[dict],
    briefing_mode: str,
    custom_request: str = "",
    period_label: str = "전체 기간",
) -> str:
    if not records:
        return "분석할 기록이 없습니다. 기간이나 필터 조건을 넓혀 다시 시도해 주세요."

    gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    # 시간순(오래된 기록 -> 최신 기록)으로 정렬해 시계열 흐름을 명확히 전달
    sorted_records = sorted(records, key=lambda x: str(x.get("처리일시", "")))

    # 최근 기록 위주로 최대 120건까지 컨텍스트 구성
    target_records = sorted_records[-120:]
    lines = []
    for r in target_records:
        dt = str(r.get("처리일시", ""))
        cat = str(r.get("카테고리", ""))
        title = str(r.get("제목", ""))
        summary = str(r.get("핵심 요약", ""))
        tags = str(r.get("태그", ""))
        orig = str(r.get("원문 메모", ""))[:260].replace("\n", " ")
        lines.append(
            f"[{dt}] ({cat}) {title} | 태그: {tags} | 요약: {summary} | 원문일부: {orig}"
        )

    corpus = "\n".join(lines)

    mode_instructions = {
        "시계열 관심사 흐름 & 현재 TREND": (
            "1. **시계열 관심사 변화 (초기 → 중기 → 최근):** 시간 순서대로 사용자의 생각과 관심 주제가 어떻게 이동·확장되었는지 흐름을 짚어주세요.\n"
            "2. **현재 집중 TREND & 핵심 키워드 클러스터:** 최근 가장 밀도 높게 반복되는 주제 3~4가지를 묶어 핵심 논지를 정리하세요.\n"
            "3. **사고 패턴 및 다음 탐색 제안:** 기록에서 드러나는 사용자의 관점 특징과 앞으로 연결해 볼 만한 질문/액션을 제안하세요."
        ),
        "관련 메모 통합 인사이트 브리핑": (
            "1. **핵심 주제별 통합 요약:** 파편화된 개별 메모들을 주제별로 묶어 하나의 완성된 리포트처럼 구조화해 정리하세요.\n"
            "2. **가장 중요한 핵심 원칙·인사이트:** 전체 메모를 관통하는 핵심 통찰 4~6가지를 근거와 함께 정리하세요.\n"
            "3. **실행 및 글쓰기·투자 활용 포인트:** 정리된 지식을 실제 의사결정이나 콘텐츠로 활용할 수 있는 구체적 포인트를 제시하세요."
        ),
        "분야 간 연결점 & 아이디어 도출": (
            "1. **이종 분야 간 연결 고리:** 서로 다른 카테고리(예: Book, Invest, Tech, Think, Write)의 메모들이 만나는 흥미로운 접점을 찾아주세요.\n"
            "2. **잠재적 인사이트 가설:** 여러 메모를 결합했을 때 도출되는 새로운 관점이나 아이디어를 3가지 제시하세요.\n"
            "3. **추천 후속 리서치 키워드:** 현재 아카이브를 한 단계 깊게 확장할 수 있는 다음 탐색 키워드를 추천하세요."
        ),
    }

    selected_guide = mode_instructions.get(
        briefing_mode,
        mode_instructions["시계열 관심사 흐름 & 현재 TREND"],
    )

    user_focus_block = (
        f"\n[사용자 특별 요청사항]\n{custom_request.strip()}\n"
        if custom_request.strip()
        else ""
    )

    prompt = f"""당신은 사용자의 개인 지식 아카이브를 분석하는 수석 리서치 애널리스트입니다.
아래는 [{period_label}] 동안 시간순으로 축적된 사용자의 메모 데이터(총 {len(target_records)}건)입니다.
단순 나열을 피하고, 통찰력 있고 읽기 편한 한국어 마크다운 브리핑 보고서를 작성하세요.

[브리핑 유형: {briefing_mode}]
{selected_guide}
{user_focus_block}
[시계열 메모 데이터 (오래된 순 → 최신 순)]
{corpus}
"""

    response = gemini_client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.35),
    )
    return response.text or "브리핑 생성 결과를 불러오지 못했습니다."


# 8. 메인 자동 동기화 & 분류 파이프라인
def main():
    print("1. Google Keep 동기화 중...")
    keep = gkeepapi.Keep()
    keep.authenticate(os.environ["GKEEP_EMAIL"], os.environ["GKEEP_MASTER_TOKEN"])

    done_label = keep.findLabel(DONE_LABEL_NAME)
    if not done_label:
        done_label = keep.createLabel(DONE_LABEL_NAME)

    target_notes = [
        note
        for note in keep.all()
        if not note.trashed and note.labels.get(done_label.id) is None
    ]

    if not target_notes:
        print("새로 수집·분류할 Keep 메모가 없습니다.")
        return

    print(f"총 {len(target_notes)}개의 새 메모를 발견했습니다.")

    gemini_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    sheet, settings = init_google_sheets()

    # 빈 메모 제외 후 전처리
    valid_entries = []
    for note in target_notes:
        raw_text = f"{note.title}\n{note.text}".strip()
        if not raw_text:
            continue
        transcript = extract_youtube_transcript(raw_text)
        valid_entries.append({
            "note": note,
            "raw_text": raw_text,
            "title": note.title or "",
            "text": note.text or "",
            "transcript": transcript,
            "timestamp_str": format_note_timestamp(note),
        })

    processed_count = 0

    # 10건씩 배치 단위로 자동 분류 및 시트 저장
    for start in range(0, len(valid_entries), BATCH_SIZE):
        chunk = valid_entries[start : start + BATCH_SIZE]
        payload = [
            {
                "index": idx,
                "title": entry["title"],
                "text": entry["text"],
                "transcript": entry["transcript"],
            }
            for idx, entry in enumerate(chunk)
        ]

        try:
            result_map = classify_notes_batch(gemini_client, payload, settings)
            rows_to_append = []

            for idx, entry in enumerate(chunk):
                res = result_map.get(idx)
                if not res:
                    fallback_cat = "ETC" if "ETC" in settings["categories"] else settings["categories"][-1]
                    res = BatchNoteItem(
                        index=idx,
                        category=fallback_cat,
                        title=entry["title"] or entry["raw_text"][:25],
                        summary=entry["raw_text"][:100],
                        key_takeaways=[],
                        source_info="",
                        tags=[],
                    )

                insights_str = "\n".join(f"• {item}" for item in res.key_takeaways)
                tags_str = ", ".join(res.tags)

                rows_to_append.append([
                    entry["timestamp_str"],
                    res.category,
                    res.title,
                    res.summary,
                    insights_str,
                    res.source_info,
                    tags_str,
                    entry["raw_text"][:45000],
                ])

            if rows_to_append:
                sheet.append_rows(rows_to_append, value_input_option="USER_ENTERED")
                for entry in chunk:
                    entry["note"].labels.add(done_label)
                processed_count += len(rows_to_append)

            time.sleep(1.5)

        except Exception as e:
            print(f"[오류] 배치 처리 실패 (다음 실행 시 재시도): {e}")

    if processed_count > 0:
        keep.sync()

    print(f"완료! 총 {processed_count}건이 자동 분류되어 저장되었습니다.")


if __name__ == "__main__":
    main()
