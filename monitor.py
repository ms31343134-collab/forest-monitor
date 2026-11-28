import os
import json
import time
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta

# 한국 시간(KST) 설정
KST = timezone(timedelta(hours=9))

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
STATE_FILE = "state.json"

# ==========================================
# 1. 사용자 설정 영역 (원하는 날짜와 관심 휴양림 키워드)
# ==========================================
TARGET_DATES = ["2026-12-12", "2026-12-09"]  # 테스트용 평일(12/09) 포함
TARGET_REGIONS = ["27", "47"]  # 27=대구, 47=경북

# 관심 휴양림 이름 키워드 (비워두면 대구/경북 전체 빈방 출력)
WATCH_KEYWORDS = [
    "운문산",
    "청옥산",
    "검마산",
    "칠보산",
    "비슬산",
    "팔공산",
    "토함산",
    "주왕산",
    "대야산",
    "문경새재"
]

# ==========================================
# 2. 상태 저장 및 불러오기
# ==========================================
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"pinned_message_id": None, "last_rooms": [], "last_update_id": 0}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

# ==========================================
# 3. 텔레그램 API 유틸리티
# ==========================================
def tg_request(method, payload):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    try:
        res = requests.post(url, json=payload, timeout=15)
        return res.json()
    except Exception as e:
        print(f"[텔레그램 오류] {method}: {e}")
        return {"ok": False}

def send_message(text):
    return tg_request("sendMessage", {
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    })

def update_pinned_board(state, board_text):
    msg_id = state.get("pinned_message_id")
    if msg_id:
        res = tg_request("editMessageText", {
            "chat_id": CHAT_ID,
            "message_id": msg_id,
            "text": board_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        })
        if res.get("ok") or "message is not modified" in str(res.get("description", "")):
            print("[텔레그램] 상단 고정 현황판 업데이트 완료")
            return state

    res = send_message(board_text)
    if res.get("ok"):
        new_msg_id = res["result"]["message_id"]
        tg_request("pinChatMessage", {
            "chat_id": CHAT_ID,
            "message_id": new_msg_id,
            "disable_notification": True
        })
        state["pinned_message_id"] = new_msg_id
        print("[텔레그램] 새 현황판 생성 및 상단 고정 완료")
    return state

# ==========================================
# 4. 숲나들e 대구/경북 빈방 조회 함수 (진행 로그 출력 포함)
# ==========================================
def fetch_forest_rooms(target_date, regions=None):
    if regions is None:
        regions = TARGET_REGIONS

    session = requests.Session()
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 14; SM-S921N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
        "Referer": "https://www.foresttrip.go.kr/rep/or/sssn/fcfsRsvtMain.do",
        "Origin": "https://www.foresttrip.go.kr",
        "X-Requested-With": "XMLHttpRequest"
    }

    dt_in = datetime.strptime(target_date, "%Y-%m-%d")
    dt_out = dt_in + timedelta(days=1)
    srch_bgnde = dt_in.strftime("%Y%m%d")
    srch_endde = dt_out.strftime("%Y%m%d")

    available_rooms = []

    try:
        main_res = session.get("https://www.foresttrip.go.kr/rep/or/sssn/fcfsRsvtMain.do", headers=headers, timeout=15)
        print(f"[접속 확인] 메인 페이지 응답코드: {main_res.status_code}")
        time.sleep(1.0)

        for region_cd in regions:
            search_url = "https://www.foresttrip.go.kr/rep/or/sssn/selectRsvtSttusList.do"
            payload = {
                "srchBgnde": srch_bgnde,
                "srchEndde": srch_endde,
                "srchRegionCd": region_cd,
                "srchFcltClCd": "",
                "srchRsvtPsblYn": "Y"
            }

            res = session.post(search_url, data=payload, headers=headers, timeout=15)
            content_type = res.headers.get("Content-Type", "")
            print(f"[조회 결과] 날짜:{target_date} | 지역:{region_cd} | 상태:{res.status_code} | 형식:{content_type} | 길이:{len(res.text)}")

            # 응답 앞부분 150자 미리보기 (구조 확인용)
            preview = res.text[:150].replace("\n", " ").strip()
            print(f"   └ 응답 미리보기: {preview}")

            if "application/json" in content_type:
                data = res.json()
                items = data.get("resultList") or data.get("list") or []
                for item in items:
                    rmn_cnt = int(item.get("rmnCnt", 1))
                    if rmn_cnt > 0 and item.get("rsvtPsblYn", "Y") == "Y":
                        instt_id = item.get("insttId", "")
                        forest_nm = item.get("insttNm", "휴양림")
                        room_nm = item.get("fcltNm") or item.get("rmNm") or f"잔여 {rmn_cnt}실"
                        available_rooms.append({
                            "forest": forest_nm,
                            "date": target_date,
                            "room": room_nm,
                            "url": f"https://www.foresttrip.go.kr/rep/or/sssn/fcfsRsvtMain.do?insttId={instt_id}&srchBgnde={srch_bgnde}"
                        })
            else:
                soup = BeautifulSoup(res.text, "html.parser")
                for row in soup.select("tr, .rsvt-item, .list-item"):
                    text_block = row.get_text(" ", strip=True)
                    if "예약가능" in text_block or "잔여" in text_block:
                        cols = [c.get_text(strip=True) for c in row.find_all(["td", "span", "strong"]) if c.get_text(strip=True)]
                        if len(cols) >= 2:
                            available_rooms.append({
                                "forest": cols[0],
                                "date": target_date,
                                "room": " / ".join(cols[1:3]),
                                "url": f"https://www.foresttrip.go.kr/rep/or/sssn/fcfsRsvtMain.do?srchBgnde={srch_bgnde}"
                            })
            time.sleep(1.0)

    except Exception as e:
        print(f"[조회 오류] {target_date}: {e}")

    print(f"[최종 집계] {target_date} 전체 빈방 {len(available_rooms)}건 발견")
    return available_rooms

# ==========================================
# 5. 관심 휴양림 필터링 & 텔레그램 명령어 처리
# ==========================================
def filter_watch_rooms(all_rooms):
    if not WATCH_KEYWORDS:
        return all_rooms
    return [r for r in all_rooms if any(kw in r["forest"] for kw in WATCH_KEYWORDS)]

def handle_commands(state):
    res = tg_request("getUpdates", {"offset": state.get("last_update_id", 0) + 1, "timeout": 3})
    if not res.get("ok"):
        return state

    for update in res.get("result", []):
        state["last_update_id"] = update["update_id"]
        msg = update.get("message", {})
        if str(msg.get("chat", {}).get("id")) != str(CHAT_ID):
            continue

        text = msg.get("text", "").strip()
        if text.startswith("/status"):
            rooms = run_watchlist_check()
            send_message(format_board_message(rooms, is_manual=True))
        elif text.startswith("/check"):
            parts = text.split()
            if len(parts) == 2:
                target_date = parts[1]
                send_message(f"🔍 <b>{target_date}</b> 대구/경북 휴양림 빈방을 조회 중입니다...")
                all_rooms = fetch_forest_rooms(target_date)
                if not all_rooms:
                    send_message(f"❌ <b>{target_date}</b> 대구/경북 권역에 조회된 빈방이 없습니다.")
                else:
                    lines = [f"✅ <b>{target_date} 대구/경북 빈방 ({len(all_rooms)}건)</b>\n"]
                    for r in all_rooms[:25]:
                        lines.append(f"• <b>{r['forest']}</b> | {r['room']} (<a href='{r['url']}'>예약</a>)")
                    send_message("\n".join(lines))
            else:
                send_message("사용법: <code>/check 2026-12-12</code>")
    return state

def run_watchlist_check():
    found = []
    for d in TARGET_DATES:
        all_rooms = fetch_forest_rooms(d)
        found.extend(filter_watch_rooms(all_rooms))
    return found

def format_board_message(rooms, is_manual=False):
    now_str = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    dates_str = ", ".join(TARGET_DATES)
    title = "🌲 <b>[대구/경북 휴양림 빈방 현황판]</b>" if not is_manual else "📋 <b>[수동 즉시 조회 결과]</b>"

    lines = [
        title,
        f"📅 감시 날짜: <b>{dates_str}</b>",
        f"🕒 최근 확인: {now_str}\n"
    ]
    if not rooms:
        lines.append("현재 조건에 맞는 빈방이 없습니다. (10분마다 자동 감시 중...)")
    else:
        for r in rooms:
            lines.append(f"✅ <b>{r['forest']}</b> ({r['date']})\n   └ {r['room']} 👉 <a href='{r['url']}'>예약 바로가기</a>")

    lines.append("\n💡 명령어: <code>/status</code> | <code>/check 2026-12-12</code>")
    return "\n".join(lines)

def main():
    print("=== 휴양림 모니터링 시작 ===")
    state = load_state()
    state = handle_commands(state)

    current_rooms = run_watchlist_check()
    current_keys = [f"{r['forest']}_{r['date']}_{r['room']}" for r in current_rooms]
    last_keys = state.get("last_rooms", [])

    new_rooms = [r for r in current_rooms if f"{r['forest']}_{r['date']}_{r['room']}" not in last_keys]
    if new_rooms:
        alert_lines = ["🔔 <b>대구/경북 휴양림 새 빈방 감지!</b>\n"]
        for r in new_rooms:
            alert_lines.append(f"• <b>{r['forest']}</b> ({r['date']}) - {r['room']}\n  👉 <a href='{r['url']}'>지금 바로 예약하기</a>")
        send_message("\n".join(alert_lines))

    board_text = format_board_message(current_rooms)
    state = update_pinned_board(state, board_text)

    state["last_rooms"] = current_keys
    save_state(state)
    print("=== 휴양림 모니터링 종료 ===")

if __name__ == "__main__":
    main()
