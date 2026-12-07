import os
import re
import time
from datetime import datetime
from typing import Literal

import gkeepapi
import gspread
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from youtube_transcript_api import YouTubeTranscriptApi

# 1. 환경변수 로드
load_dotenv()

GKEEP_EMAIL = os.environ["GKEEP_EMAIL"]
GKEEP_MASTER_TOKEN = os.environ["GKEEP_MASTER_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
SPREADSHEET_ID = os.environ["SPREADSHEET_ID"]
GOOGLE_CREDS_PATH = os.getenv("GOOGLE_CREDS_PATH", "credentials.json")

# 무료 등급 권장 모델
MODEL_NAME = "gemini-3.5-flash-lite"
DONE_LABEL_NAME = "정리완료"


# 2. Gemini 구조화 출력용 JSON 스키마 정의
class NoteClassification(BaseModel):
    category: Literal["독서 기록", "유튜브", "AI 리서치", "일반 메모"] = Field(
        description="메모 내용에 가장 적합한 카테고리"
    )
    title: str = Field(
        description="내용을 한눈에 파악할 수 있는 간결한 제목 (30자 이내)"
    )
    summary: str = Field(
        description="핵심 내용을 2~3문장으로 압축한 요약"
    )
    key_takeaways: list[str] = Field(
        description="기억해둘 핵심 인사이트, 인용구, 또는 액션 아이템 2~4개"
    )
    source_info: str = Field(
        description="독서 기록이면 '책 제목 / 저자', 유튜브면 '영상 주제 또는 URL', 리서치면 '핵심 키워드/출처'"
    )
    tags: list[str] = Field(
        description="검색 및 필터링용 핵심 태그 3~5개 (예: #투자, #철학, #LLM)"
    )


# 3. 유튜브 URL 감지 및 자막 추출 함수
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
        return full_text[:12000]
    except Exception as e:
        print(f"  [알림] 유튜브 자막 추출 실패 (메모 본문만으로 분석 진행): {e}")
        return None


# 4. Gemini API로 메모 분류 및 요약
def analyze_note_with_gemini(
    client: genai.Client, title: str, body: str, transcript: str | None
) -> NoteClassification:
    prompt_parts = [
        "다음은 사용자의 개인 메모입니다. 내용을 분석해 지정된 JSON 스키마에 맞춰 한국어로 분류 및 정리하세요.",
        f"- 메모 제목: {title or '(제목 없음)'}",
        f"- 메모 본문:\n{body}",
    ]
    if transcript:
        prompt_parts.append(f"- 첨부된 유튜브 영상 자막 내용:\n{transcript}")

    prompt = "\n\n".join(prompt_parts)

    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=NoteClassification,
            temperature=0.2,
        ),
    )
    return NoteClassification.model_validate_json(response.text)


# 5. Google Sheets 연결 및 헤더 초기화
def init_google_sheet():
    gc = gspread.service_account(filename=GOOGLE_CREDS_PATH)
    sheet = gc.open_by_key(SPREADSHEET_ID).sheet1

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
    return sheet


# 6. 메인 실행 파이프라인
def main():
    print("1. Google Keep 로그인 및 동기화 중...")
    keep = gkeepapi.Keep()
    keep.authenticate(GKEEP_EMAIL, GKEEP_MASTER_TOKEN)

    done_label = keep.findLabel(DONE_LABEL_NAME)
    if not done_label:
        done_label = keep.createLabel(DONE_LABEL_NAME)

    # 휴지통에 없고, 아직 '#정리완료' 라벨이 없는 메모만 필터링
    target_notes = [
        note
        for note in keep.all()
        if not note.trashed and note.labels.get(done_label.id) is None
    ]

    if not target_notes:
        print("새로 정리할 Keep 메모가 없습니다.")
        return

    print(f"총 {len(target_notes)}개의 미분류 메모를 발견했습니다.")

    gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    sheet = init_google_sheet()
    processed_count = 0

    for idx, note in enumerate(target_notes, start=1):
        raw_text = f"{note.title}\n{note.text}".strip()
        if not raw_text:
            continue

        print(f"[{idx}/{len(target_notes)}] 분석 중: {note.title or note.text[:25]}...")

        try:
            transcript = extract_youtube_transcript(raw_text)
            result = analyze_note_with_gemini(
                gemini_client, note.title, note.text, transcript
            )

            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            insights_str = "\n".join(f"• {item}" for item in result.key_takeaways)
            tags_str = ", ".join(result.tags)

            sheet.append_row([
                now_str,
                result.category,
                result.title,
                result.summary,
                insights_str,
                result.source_info,
                tags_str,
                raw_text[:2000],
            ])

            note.labels.add(done_label)
            processed_count += 1
            print(f"  -> 완료 [{result.category}] {result.title}")

            time.sleep(3)

        except Exception as e:
            print(f"  [오류] 메모 처리 실패 (다음 실행 시 재시도): {e}")

    if processed_count > 0:
        print("Google Keep 라벨 상태 동기화 중...")
        keep.sync()

    print(f"작업 완료! 총 {processed_count}건이 Google Sheets에 정리되었습니다.")


if __name__ == "__main__":
    main()