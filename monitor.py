import os
import json
import time
import requests
from datetime import datetime, timezone, timedelta

# 한국 시간(KST) 설정
KST = timezone(timedelta(hours=9))

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
STATE_FILE = "state.json"

# ==========================================
# 1. 사용자 설정 영역 (원하는 휴양림과 날짜 추가)
# ==========================================
WATCH_LIST = [
    {"name": "국립유명산자연휴양림", "instt_id": "0001", "date": "2026-12-25"},
    {"name": "국립산음자연휴양림", "instt_id": "0002", "date": "2026-12-25"},
    {"name": "국립대관령자연휴양림", "instt_id": "0005", "date": "2026-12-26"},
]

# ==========================================
# 2. 상태 저장 및 불러오기 (고정 메시지 ID, 이전 빈방 목록)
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
# 3. 텔레그램 API 유틸리티 함수
# ==========================================
def tg_request(method, payload):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    res = requests.post(url, json=payload, timeout=10)
    return res.json()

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
        if res.get("ok"):
            return state

    # 고정된 메시지가 없거나 삭제된 경우 새로 생성 후 상단 고정(Pin)
    res = send_message(board_text)
    if res.get("ok"):
        new_msg_id = res["result"]["message_id"]
        tg_request("pinChatMessage", {
            "chat_id": CHAT_ID,
            "message_id": new_msg_id,
            "disable_notification": True
        })
        state["pinned_message_id"] = new_msg_id
    return state

# ==========================================
# 4. 숲나들e 빈방 조회 함수 (실제 엔드포인트 연동 영역)
# ==========================================
def fetch_forest_rooms(target_date, instt_id=None):
    """
    숲나들e 통합검색/객실조회 API를 호출해 빈방 리스트를 반환합니다.
    반환 형식: [{"forest": "휴양림명", "date": "2026-12-25", "room": "숲속의집 101호", "url": "예약링크"}, ...]
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.foresttrip.go.kr/"
    }
    
    # [연동 포인트] 숲나들e 웹사이트에서 F12 -> Network 탭으로 확인한 실제 조회 URL 및 파라미터 적용
    # 예시 엔드포인트 (실제 환경에 맞게 파라미터 조정 필요)
    search_url = "https://www.foresttrip.go.kr/rep/or/sssn/selectRsvtSttusList.do"
    params = {
        "srchBgnde": target_date.replace("-", ""),
        "srchEndde": target_date.replace("-", ""),
        "insttId": instt_id or ""
    }

    available_rooms = []
    try:
        # 실제 요청 시 봇 탐지 회피를 위해 짧은 딜레이 추가
        time.sleep(1.5)
        response = requests.get(search_url, params=params, headers=headers, timeout=15)
        
        # 응답이 JSON인 경우 파싱 (HTML 응답일 경우 BeautifulSoup으로 파싱)
        if "application/json" in response.headers.get("Content-Type", ""):
            data = response.json()
            for item in data.get("resultList", []):
                if item.get("rsvtPsblYn") == "Y":  # 예약 가능 여부 플래그
                    available_rooms.append({
                        "forest": item.get("insttNm"),
                        "date": target_date,
                        "room": item.get("fcltNm"),
                        "url": f"https://www.foresttrip.go.kr/rep/or/sssn/fcfsRsvtMain.do?insttId={item.get('insttId')}"
                    })
    except Exception as e:
        print(f"[조회 오류] {target_date} / {instt_id}: {e}")

    return available_rooms

# ==========================================
# 5. 텔레그램 명령어 처리 (/status, /check YYYY-MM-DD)
# ==========================================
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
                send_message(f"🔍 <b>{target_date}</b> 전국 휴양림 빈방을 조회 중입니다...")
                all_rooms = fetch_forest_rooms(target_date)
                if not all_rooms:
                    send_message(f"❌ <b>{target_date}</b> 기준 조회된 빈방이 없습니다.")
                else:
                    lines = [f"✅ <b>{target_date} 빈방 목록 ({len(all_rooms)}건)</b>\n"]
                    for r in all_rooms[:20]:  # 메시지 길이 제한 방지
                        lines.append(f"• {r['forest']} | {r['room']} (<a href='{r['url']}'>예약</a>)")
                    send_message("\n".join(lines))
            else:
                send_message("사용법: <code>/check 2026-12-25</code>")
    return state

# ==========================================
# 6. 관심 목록 조회 및 현황판 텍스트 생성
# ==========================================
def run_watchlist_check():
    found = []
    for target in WATCH_LIST:
        rooms = fetch_forest_rooms(target["date"], target["instt_id"])
        for r in rooms:
            r["forest"] = r["forest"] or target["name"]
            found.append(r)
    return found

def format_board_message(rooms, is_manual=False):
    now_str = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    title = "🌲 <b>[실시간 관심 휴양림 빈방 현황판]</b>" if not is_manual else "📋 <b>[수동 즉시 조회 결과]</b>"
    
    lines = [title, f"🕒 최근 확인: {now_str}\n"]
    if not rooms:
        lines.append("현재 조건에 맞는 빈방이 없습니다. (계속 감시 중...)")
    else:
        for r in rooms:
            lines.append(f"✅ <b>{r['forest']}</b> ({r['date']})\n   └ {r['room']} 👉 <a href='{r['url']}'>예약 바로가기</a>")
    
    lines.append("\n💡 명령어: <code>/status</code> | <code>/check YYYY-MM-DD</code>")
    return "\n".join(lines)

def main():
    state = load_state()
    
    # 1. 사용자가 보낸 명령어 먼저 처리
    state = handle_commands(state)

    # 2. 관심 휴양림 빈방 체크
    current_rooms = run_watchlist_check()
    current_keys = [f"{r['forest']}_{r['date']}_{r['room']}" for r in current_rooms]
    last_keys = state.get("last_rooms", [])

    # 3. 기존에 없던 '새로운 빈방'이 생겼을 때만 소리 알림 1회 발송
    new_rooms = [r for r in current_rooms if f"{r['forest']}_{r['date']}_{r['room']}" not in last_keys]
    if new_rooms:
        alert_lines = ["🔔 <b>새로운 빈방이 감지되었습니다!</b>\n"]
        for r in new_rooms:
            alert_lines.append(f"• <b>{r['forest']}</b> ({r['date']}) - {r['room']}\n  👉 <a href='{r['url']}'>지금 바로 예약하기</a>")
        send_message("\n".join(alert_lines))

    # 4. 상단 고정 현황판 메시지 최신 상태로 덮어쓰기 (알림 무음)
    board_text = format_board_message(current_rooms)
    state = update_pinned_board(state, board_text)

    state["last_rooms"] = current_keys
    save_state(state)

if __name__ == "__main__":
    main()
