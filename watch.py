#!/usr/bin/env python3
"""외부 업로드 감시 — GitHub Actions 가 매일 정해진 시각에 실행한다.

왜 필요한가
    업로드를 하는 컴퓨터가 꺼지면, 그 컴퓨터 안에서 도는 감시와 알림도 함께
    멈춘다. 감시자는 감시 대상 밖에 있어야 한다.

무엇을 보나
    채널의 공개 RSS 피드(API 키 불필요)에서 가장 최근 업로드 시각을 읽고,
    오늘(KST) 올라간 영상이 하나도 없으면 텔레그램 개인 알림을 보낸다.
    오전 늦게 보는 이유: 평소 업로드와 자동 재실행이 모두 끝난 뒤에 봐야
    헛알림이 없다.

조용히 실패하지 않기
    피드를 끝내 못 읽으면 "확인 실패"를 알린다. 텔레그램 전송마저 실패하면
    종료코드 1 → GitHub 가 워크플로 실패 메일을 보낸다.

환경변수
    TELEGRAM_ALERT_BOT_TOKEN, TELEGRAM_PERSONAL_CHAT_ID  (GitHub Secrets)
    YOUTUBE_CHANNEL_ID
    FORCE_TEST=1  → 정상이어도 시험 메시지를 보낸다 (전달 경로 확인용)

표준 라이브러리만 쓴다 — 러너에 아무것도 설치하지 않기 위해.
"""
from __future__ import annotations

import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ATOM = "{http://www.w3.org/2005/Atom}"
FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={}"


def fetch_published(channel_id: str) -> list[tuple[datetime, str]]:
    """피드의 (게시 시각 KST, 제목) 목록. 3번까지 다시 시도한다."""
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                FEED.format(channel_id), headers={"User-Agent": "upload-watch/1.0"}
            )
            with urllib.request.urlopen(req, timeout=20) as r:
                root = ET.fromstring(r.read())
            out = []
            for e in root.findall(f"{ATOM}entry"):
                pub = e.findtext(f"{ATOM}published")
                if pub:
                    out.append(
                        (datetime.fromisoformat(pub).astimezone(KST),
                         (e.findtext(f"{ATOM}title") or "").strip())
                    )
            if out:
                return sorted(out, reverse=True)
            last_err = RuntimeError("피드에 영상 항목이 없음")
        except Exception as exc:  # 네트워크·파싱 오류 모두 재시도
            last_err = exc
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"유튜브 피드 확인 실패: {last_err}")


def send(text: str) -> None:
    token = os.environ["TELEGRAM_ALERT_BOT_TOKEN"]
    chat = os.environ["TELEGRAM_PERSONAL_CHAT_ID"]
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20
        ) as r:
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status}")
    except Exception as exc:
        # 예외 메시지에 토큰이 든 URL 이 섞이지 않게 종류만 남긴다
        print(f"텔레그램 전송 실패: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)


def main() -> int:
    channel = os.environ["YOUTUBE_CHANNEL_ID"]
    now = datetime.now(KST)
    today = now.date()
    test = os.environ.get("FORCE_TEST") == "1"

    try:
        videos = fetch_published(channel)
    except RuntimeError as exc:
        print(exc)
        send(f"⚠️ [외부 감시] {today} 로파이 업로드를 확인하지 못했습니다.\n{exc}\n"
             "맥과 무관한 일시 오류일 수 있습니다. 채널을 직접 확인해 주세요.")
        return 0

    latest, title = videos[0]
    todays = [v for v in videos if v[0].date() == today]
    print(f"오늘({today}) 업로드 {len(todays)}건, 최근: {latest:%m-%d %H:%M} {title}")

    if todays and not test:
        return 0

    if todays:  # FORCE_TEST
        send(f"✅ [외부 감시 시험] 정상 — 오늘({today}) 업로드 {len(todays)}건 확인\n"
             f"최근: {latest:%m-%d %H:%M} {title}\n"
             "이 메시지가 보이면 맥이 꺼져도 알림이 옵니다.")
        return 0

    gap_days = (today - latest.date()).days
    send(f"🚨 [외부 감시] 오늘({today}) 로파이 영상이 올라오지 않았습니다.\n"
         f"마지막 업로드: {latest:%m-%d %H:%M} ({gap_days}일 전)\n"
         f"{title}\n\n"
         "맥 미니가 꺼졌거나 재시작 뒤 로그인 화면에서 멈췄을 수 있습니다. "
         "맥을 켜고 로그인하면 컨테이너가 다시 올라옵니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
