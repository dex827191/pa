import html
import json
import logging
import os
import random
import re
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Optional, Set, Tuple

import requests
import telebot

# Senyapkan log internal TeleBot (biar Railway log bersih)
logging.getLogger("TeleBot").setLevel(logging.WARNING)

# =====================================================================
# ENV & KONFIGURASI
# =====================================================================
VERSION = "v20.188"

PR_COOKIE = os.environ.get("PR_COOKIE", "").strip()
IG_COOKIE = os.environ.get("IG_COOKIE", "").strip()
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

# MAX_SESSION_TASKS = 0 atau negatif -> UNLIMITED (tanpa batas, tanpa break)
_raw_max = os.environ.get("MAX_SESSION_TASKS", "0")
try:
    MAX_SESSION_TASKS = int(_raw_max)
except ValueError:
    MAX_SESSION_TASKS = 0
UNLIMITED = MAX_SESSION_TASKS <= 0

MIN_REWARD = float(os.environ.get("MIN_REWARD", "0") or 0)
DELAY_MIN = int(os.environ.get("DELAY_MIN", "20") or 20)
DELAY_MAX = int(os.environ.get("DELAY_MAX", "30") or 30)
IDLE_REFRESH = int(os.environ.get("IDLE_REFRESH", "20") or 20)
BREAK_SECONDS = int(os.environ.get("BREAK_SECONDS", "180") or 180)

PORT = int(os.environ.get("PORT", "8080") or 8080)
DATA_DIR = os.environ.get("DATA_DIR", "/data" if os.path.isdir("/data") else ".")
HISTORY_FILE = os.path.join(DATA_DIR, "history.log")
DEBUG_LOG_FILE = os.path.join(DATA_DIR, "debug_ig.log")
DAILY_STATS_FILE = os.path.join(DATA_DIR, "ig_daily_stats.json")
IG_STATE_FILE = os.path.join(DATA_DIR, "ig_session_state.json")

ALLOWED_ACTIONS = [
    a.strip().lower()
    for a in (os.environ.get("ALLOWED_ACTIONS", "follow,like,comment") or "").split(",")
    if a.strip()
]

_PAUSE_EVENT = threading.Event()
_PAUSE_REASON = ""
_RESET_SESSION_FLAG = threading.Event()


def log_line(tag: str, msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] [{tag}] {msg}", flush=True)


def _trim_log_file(filepath: str, max_lines: int = 500) -> None:
    if not os.path.isfile(filepath):
        return
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > max_lines:
            with open(filepath, "w", encoding="utf-8") as f:
                f.writelines(lines[-max_lines:])
    except Exception:
        pass


# =====================================================================
# INLINE USER-AGENT GENERATOR
# =====================================================================
_CHROME_VERSIONS = ["131", "133", "135", "137", "139", "141"]
_ANDROID_VERSIONS = ["12", "13", "14", "15"]

_MODELS = [
    "SM-S928B", "SM-S926B", "SM-S921B", "SM-S918B", "SM-S916B", "SM-S911B",
    "SM-S908E", "SM-S906E", "SM-S901E", "SM-G998B", "SM-G996B", "SM-G991B",
    "SM-G988B", "SM-N986B", "SM-N981B", "SM-F946B", "SM-F731B", "SM-F936B",
    "SM-A556E", "SM-A546E", "SM-A536E", "SM-A528B", "SM-A525F", "SM-A356E",
    "SM-A346E", "SM-A336E", "SM-A256E", "SM-A245F", "SM-A155F", "SM-A145F",
    "SM-A057F", "SM-A736B", "SM-M546B", "SM-M346B", "SM-M236B", "SM-M146B",
    "24030PN60G", "23127PN0CG", "2304FPN6DG", "2210132G", "2311DRK48G",
    "23122PCD1G", "23049PCD8G", "2201116SG", "2201117TY", "23021RAA2Y",
    "23129RAA4G", "23053RN02Y", "22101316G", "22101316UG", "23078PND5G",
    "23090RA98G", "23116PN5BC", "M2102J20SG", "M2012K11AG", "M2101K6G",
    "2109119DG", "22041216G", "22021211RG", "2107113SG",
    "V2307", "V2309", "V2250", "V2244", "V2230", "V2227A", "V2219",
    "V2203", "V2145", "V2140", "V2111", "V2109", "V2055", "V2043",
    "I2212", "I2213", "I2201", "I2012", "V2324A", "V2337A",
    "CPH2581", "CPH2573", "CPH2551", "CPH2525", "CPH2515", "CPH2493",
    "CPH2481", "CPH2477", "CPH2451", "CPH2449", "CPH2415", "CPH2385",
    "CPH2371", "CPH2363", "CPH2359", "CPH2339", "CPH2269", "CPH2219",
    "RMX3890", "RMX3840", "RMX3834", "RMX3830", "RMX3785", "RMX3771",
    "RMX3760", "RMX3741", "RMX3710", "RMX3686", "RMX3630", "RMX3612",
    "RMX3561", "RMX3472", "RMX3393", "RMX3363", "RMX3311", "RMX3085",
    "Pixel 9 Pro XL", "Pixel 9 Pro", "Pixel 9", "Pixel 8 Pro", "Pixel 8a",
    "Pixel 8", "Pixel 7 Pro", "Pixel 7a", "Pixel 7", "Pixel 6 Pro",
    "Pixel 6a", "Pixel 6",
    "CPH2609", "CPH2585", "CPH2447", "NE2213", "LE2123", "KB2003",
    "A065", "A063", "A142", "ASUS_AI2401", "ASUS_AI2205", "ASUS_AI2202",
    "Infinix X6833B", "Infinix X6831", "Infinix X6711", "Infinix X6826C",
    "TECNO LH8n", "TECNO KL7", "TECNO AD8", "XQ-DQ54", "XQ-CT54",
]


class GenerateUseragent:
    def __init__(self) -> None:
        self._chrome_versions = list(_CHROME_VERSIONS)
        self._android_versions = list(_ANDROID_VERSIONS)
        self._models = list(_MODELS)

    def chromeuseragent(self) -> str:
        major = random.choice(self._chrome_versions)
        minor = random.randint(0, 9)
        build = random.randint(100, 9999)
        patch = random.randint(10, 200)
        android = random.choice(self._android_versions)
        model = random.choice(self._models)
        return (
            f"Mozilla/5.0 (Linux; Android {android}; {model}) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{major}.{minor}.{build}.{patch} Mobile Safari/537.36"
        )

    def random(self) -> str:
        return self.chromeuseragent()


bayu = GenerateUseragent()


# =====================================================================
# TELEGRAM BOT (pyTelegramBotAPI — polling, tombol berwarna)
# =====================================================================
bot: Optional[telebot.TeleBot] = None

if TG_BOT_TOKEN:
    try:
        bot = telebot.TeleBot(TG_BOT_TOKEN, threaded=True, num_threads=4)
        try:
            bot.remove_webhook()
            log_line("TG", "Webhook removed (polling mode active)")
        except Exception as e:
            log_line("TG", f"remove_webhook error: {e}")
    except Exception as e:
        log_line("TG", f"TeleBot init error: {e}")
        bot = None


def tg_send(text: str, chat_id: Optional[str] = None) -> bool:
    if not bot:
        return False
    cid = str(chat_id or TG_CHAT_ID or "").strip()
    if not cid:
        return False
    try:
        bot.send_message(cid, text, disable_web_page_preview=True)
        return True
    except Exception as e:
        log_line("TG", f"send_message error: {e}")
        return False


def tg_notify_success(action: str, target: str, reward: float, session_done: int, total_done: int, balance: float) -> None:
    if UNLIMITED:
        progress_line = f"Progress : {total_done} (unlimited)"
    else:
        progress_line = f"Progress : {session_done}/{MAX_SESSION_TASKS} (Total sesi: {total_done})"
    msg = (
        f"[PR.SOCIAL AUTO {VERSION}] ✅ Tugas Berhasil\n"
        f"Platform : INSTAGRAM ({action.upper()})\n"
        f"Akun     : {target}\n"
        f"Reward   : +${reward:.4f} USD\n"
        f"{progress_line}\n"
        f"Saldo    : ${balance:.4f} USD"
    )
    tg_send(msg)


def tg_notify_target() -> None:
    msg = (
        f"[PR.SOCIAL AUTO {VERSION}] Target Tugas Tercapai\n"
        f"Selesai {MAX_SESSION_TASKS}/{MAX_SESSION_TASKS} tugas (Total: {MAX_SESSION_TASKS})."
    )
    tg_send(msg)


def _set_paused(v: bool, reason: str = "") -> None:
    global _PAUSE_REASON
    if v:
        _PAUSE_REASON = reason
        _PAUSE_EVENT.set()
        log_line("WORKER", f"PAUSED ({reason})")
    else:
        _PAUSE_REASON = ""
        _PAUSE_EVENT.clear()
        log_line("WORKER", "RESUMED")


def _chat_allowed(chat_id) -> bool:
    if not TG_CHAT_ID:
        return True
    return str(chat_id) == str(TG_CHAT_ID)


def _status_text() -> str:
    state = "⏸ PAUSED" if _PAUSE_EVENT.is_set() else "▶️ RUNNING"
    mode = "UNLIMITED ♾" if UNLIMITED else f"MAX {MAX_SESSION_TASKS}/sesi"
    return (
        f"[{VERSION}] Status: {state}\n"
        f"Mode: {mode}\n"
        f"Min reward: {MIN_REWARD}\n"
        f"Delay: {DELAY_MIN}-{DELAY_MAX}s\n"
        f"Actions: {','.join(ALLOWED_ACTIONS)}"
    )


def _menu_markup() -> Dict[str, Any]:
    """Inline keyboard dengan tombol berwarna (Bot API 9.4)."""
    return {
        "inline_keyboard": [
            [
                {"text": "▶️ Resume", "callback_data": "resume", "style": "success"},
                {"text": "⏸ Pause",  "callback_data": "pause",  "style": "danger"},
            ],
            [
                {"text": "📊 Status", "callback_data": "status", "style": "primary"},
                {"text": "🔄 Reset",  "callback_data": "reset"},
            ],
            [
                {"text": "❓ Help", "callback_data": "help", "style": "primary"},
            ],
        ]
    }


def _send_menu(chat_id: str) -> None:
    if not bot:
        return
    try:
        bot.send_message(
            int(chat_id),
            "🎛 *Kontrol Worker*",
            parse_mode="Markdown",
            reply_markup=_menu_markup(),
        )
    except Exception as e:
        log_line("TG", f"send_menu error: {e}")


# ---------- HANDLERS ----------
if bot:
    @bot.message_handler(commands=["start", "help"])
    def _cmd_start(message):
        if not _chat_allowed(message.chat.id):
            return
        _send_menu(str(message.chat.id))
        bot.send_message(
            message.chat.id,
            f"PR.SOCIAL AUTO {VERSION}\n"
            f"Perintah: /menu /status /pause /resume /setreward /setdelay /reset",
        )

    @bot.message_handler(commands=["menu"])
    def _cmd_menu(message):
        if not _chat_allowed(message.chat.id):
            return
        _send_menu(str(message.chat.id))

    @bot.message_handler(commands=["status"])
    def _cmd_status(message):
        if not _chat_allowed(message.chat.id):
            return
        bot.send_message(message.chat.id, _status_text())

    @bot.message_handler(commands=["pause"])
    def _cmd_pause(message):
        if not _chat_allowed(message.chat.id):
            return
        _set_paused(True, "manual via telegram")
        bot.send_message(message.chat.id, "⏸ Worker di-pause.")

    @bot.message_handler(commands=["resume"])
    def _cmd_resume(message):
        if not _chat_allowed(message.chat.id):
            return
        _set_paused(False)
        bot.send_message(message.chat.id, "▶️ Worker dilanjutkan.")

    @bot.message_handler(commands=["setreward"])
    def _cmd_setreward(message):
        if not _chat_allowed(message.chat.id):
            return
        global MIN_REWARD
        parts = message.text.split()
        if len(parts) >= 2:
            try:
                MIN_REWARD = float(parts[1])
                bot.send_message(message.chat.id, f"✅ Min reward = {MIN_REWARD}")
            except ValueError:
                bot.send_message(message.chat.id, "❌ Format reward salah.")

    @bot.message_handler(commands=["setdelay"])
    def _cmd_setdelay(message):
        if not _chat_allowed(message.chat.id):
            return
        global DELAY_MIN, DELAY_MAX
        parts = message.text.split()
        if len(parts) >= 3:
            try:
                DELAY_MIN = int(parts[1])
                DELAY_MAX = int(parts[2])
                bot.send_message(message.chat.id, f"✅ Delay = {DELAY_MIN}-{DELAY_MAX}s")
            except ValueError:
                bot.send_message(message.chat.id, "❌ Format delay salah.")

    @bot.message_handler(commands=["reset"])
    def _cmd_reset(message):
        if not _chat_allowed(message.chat.id):
            return
        _RESET_SESSION_FLAG.set()
        bot.send_message(message.chat.id, "🔄 Reset sesi diminta.")

    @bot.message_handler(func=lambda m: True)
    def _cmd_unknown(message):
        if not _chat_allowed(message.chat.id):
            return
        bot.send_message(message.chat.id, "❓ Perintah tidak dikenal. Kirim /help atau /menu.")

    @bot.callback_query_handler(func=lambda call: True)
    def _handle_callback(call):
        cid = call.message.chat.id
        if not _chat_allowed(cid):
            try:
                bot.answer_callback_query(call.id, "Unauthorized")
            except Exception:
                pass
            return
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        data = call.data or ""
        if data == "resume":
            _set_paused(False)
            bot.send_message(cid, "▶️ Worker dilanjutkan.")
        elif data == "pause":
            _set_paused(True, "button")
            bot.send_message(cid, "⏸ Worker di-pause.")
        elif data == "status":
            bot.send_message(cid, _status_text())
        elif data == "reset":
            _RESET_SESSION_FLAG.set()
            bot.send_message(cid, "🔄 Reset sesi diminta.")
        elif data == "help":
            bot.send_message(cid, "Gunakan /menu untuk tombol kontrol.")


# ---------- HEALTH SERVER (Railway butuh port listen) ----------
class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/health"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            body = json.dumps({
                "ok": True,
                "version": VERSION,
                "unlimited": UNLIMITED,
                "max_session_tasks": MAX_SESSION_TASKS,
                "paused": _PAUSE_EVENT.is_set(),
                "bot": "telebot" if bot else "disabled",
            }).encode()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt, *args):
        pass


def start_health_server() -> None:
    server = HTTPServer(("0.0.0.0", PORT), _HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True, name="http-health").start()
    log_line("HEALTH", f"HTTP health on 0.0.0.0:{PORT}")


def start_polling_bot() -> None:
    if not bot:
        log_line("POLL", "Bot nonaktif (TG_BOT_TOKEN kosong)")
        return

    def _run():
        try:
            log_line("POLL", "Telebot polling started")
            bot.infinity_polling(
                timeout=25,
                long_polling_timeout=25,
                skip_pending=True,
            )
        except Exception as e:
            log_line("POLL", f"polling error: {e}")

    threading.Thread(target=_run, daemon=True, name="tg-poll").start()


# =====================================================================
# RATE LIMITER / BACKOFF
# =====================================================================
class _RateLimiter:
    def __init__(self, min_interval: float = 1.2) -> None:
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last_ts = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self.min_interval - (now - self._last_ts)
            if wait > 0:
                time.sleep(wait)
            self._last_ts = time.monotonic()


class _Backoff:
    def __init__(self, base: float = 5.0, cap: float = 120.0) -> None:
        self.base = base
        self.cap = cap
        self.level = 0

    def sleep(self) -> float:
        delay = min(self.base * (2 ** self.level), self.cap)
        self.level += 1
        time.sleep(delay)
        return delay

    def reset(self) -> None:
        self.level = 0


PR_RATE_LIMITER = _RateLimiter(min_interval=4.0)
PR_BACKOFF = _Backoff(base=15.0, cap=180.0)


# =====================================================================
# UA SYNC / SEC-CH-UA
# =====================================================================
def parse_chrome_ua(ua: str) -> Dict[str, str]:
    m_ver = re.search(r"Chrome/(\d+)\.([\d.]+)", ua)
    major = m_ver.group(1) if m_ver else "131"
    full_ver = f"{major}.{m_ver.group(2)}" if m_ver else "131.0.0.0"
    m_and = re.search(r"Android\s+(\d+(?:\.\d+)?)", ua)
    if m_and:
        and_raw = m_and.group(1)
        and_ver = and_raw if "." in and_raw else f"{and_raw}.0.0"
    else:
        and_ver = "14.0.0"
    model = ""
    m_paren = re.search(r"\(([^)]+)\)", ua)
    if m_paren:
        parts = [p.strip() for p in m_paren.group(1).split(";")]
        for i, part in enumerate(parts):
            if part.lower().startswith("android"):
                if i + 1 < len(parts):
                    cand = re.sub(r"\s+Build/.*$", "", parts[i + 1]).strip()
                    if cand and cand.upper() not in ("K", "U", "I", "N", "MOBILE"):
                        model = cand
                break
    if not model:
        model = random.choice(_MODELS)
    return {
        "ua": ua,
        "sec_ch_ua": f'"Chromium";v="{major}", "Not_A Brand";v="24", "Google Chrome";v="{major}"',
        "sec_ch_ua_full": f'"Chromium";v="{full_ver}", "Not_A Brand";v="24.0.0.0", "Google Chrome";v="{full_ver}"',
        "sec_ch_ua_platform_ver": f'"{and_ver}"',
        "sec_ch_ua_model": f'"{model}"',
    }


def build_synced_identity() -> Dict[str, str]:
    raw_ua = str(bayu.chromeuseragent() or "").strip()
    if "Chrome/" not in raw_ua:
        rnd_major = random.choice(["131", "133", "135", "137", "139"])
        rnd_and = random.choice(["12", "13", "14", "15"])
        rnd_mod = random.choice(_MODELS)
        raw_ua = (
            f"Mozilla/5.0 (Linux; Android {rnd_and}; {rnd_mod}) "
            f"AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{rnd_major}.0.0.0 Mobile Safari/537.36"
        )
    return parse_chrome_ua(raw_ua)


# =====================================================================
# COOKIE HEADER MERGE (PR SESSION)
# =====================================================================
def _merge_cookie_header(base_cookies: List[str], session: requests.Session) -> str:
    jar_dict: Dict[str, str] = {}
    for raw in base_cookies:
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k:
                    jar_dict[k] = v
    for c in session.cookies:
        if c.value:
            jar_dict[c.name] = c.value
    return "; ".join(f"{k}={v}" for k, v in jar_dict.items())


_PR_IDENT = build_synced_identity()
PR_SESSION = requests.Session()
PR_SESSION.headers.update({
    "sec-ch-ua": _PR_IDENT["sec_ch_ua"],
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"',
    "sec-ch-ua-platform-version": _PR_IDENT["sec_ch_ua_platform_ver"],
    "sec-ch-ua-model": _PR_IDENT["sec_ch_ua_model"],
    "sec-ch-ua-full-version-list": _PR_IDENT["sec_ch_ua_full"],
    "accept-language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "User-Agent": _PR_IDENT["ua"],
})

_SESSION_PENDING: Dict[int, float] = {}
_429_STREAK = 0


def _compute_429_wait(resp: Optional[requests.Response] = None) -> int:
    global _429_STREAK
    _429_STREAK = min(_429_STREAK + 1, 5)
    if resp is not None:
        ra = resp.headers.get("Retry-After", "").strip()
        if ra.isdigit():
            return max(int(ra), 15) + random.randint(2, 6)
    base = 20 * (2 ** (_429_STREAK - 1))
    return min(base, 180) + random.randint(3, 9)


def _reset_429_streak() -> None:
    global _429_STREAK
    _429_STREAK = 0


def _load_history_task_ids() -> Set[int]:
    done_ids: Set[int] = set()
    if not os.path.exists(HISTORY_FILE):
        return done_ids
    _trim_log_file(HISTORY_FILE, 1000)
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            for line in f:
                m = re.search(r"\bid=(\d+)", line)
                if m:
                    done_ids.add(int(m.group(1)))
    except Exception:
        pass
    return done_ids


def log_history(task_id: int, target: str, action: str, reward: float, code: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    row = f"[{ts}] [INSTAGRAM] id={task_id} action={action} target={target} reward={reward:.5f} code={code}\n"
    try:
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(row)
        _trim_log_file(HISTORY_FILE, 1000)
    except Exception:
        pass


# =====================================================================
# INSTAGRAM EXECUTOR
# =====================================================================
class InstagramExecutor:
    def __init__(self, raw_cookie: str) -> None:
        self.raw_cookie = (raw_cookie or "").strip()
        self.csrf = self._grab("csrftoken")
        self.sid = self._grab("sessionid")
        self.uid_self = self._grab("ds_user_id")
        self.ready = bool(self.csrf and self.sid)
        self.ident = build_synced_identity()
        self.mobile_ua = self.ident["ua"]
        self.http = requests.Session()
        self.www_claim = "0"
        self.ig_app_id = "1217981644879628"
        self.asbd_id = "359341"
        self.dpr = "2.3687500953674316"
        self.ig_crn = ""
        self._action_count = 0
        self._next_break_at = random.randint(10, 15)
        self._blocked_until = 0.0
        self._load_session_state()
        self.http.headers.update({
            "User-Agent": self.mobile_ua,
            "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
            "Cookie": self.raw_cookie,
        })

    def _grab(self, name: str) -> str:
        m = re.search(rf"(?:^|;\s*){re.escape(name)}=([^;]+)", self.raw_cookie)
        return m.group(1).strip() if m else ""

    @staticmethod
    def _write_debug(tag: str, detail: str) -> None:
        try:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{ts}] [{tag}] {detail}\n")
            _trim_log_file(DEBUG_LOG_FILE, 500)
        except Exception:
            pass

    def _load_session_state(self) -> None:
        if not os.path.exists(IG_STATE_FILE):
            return
        try:
            with open(IG_STATE_FILE, "r", encoding="utf-8") as f:
                st = json.load(f)
            if st.get("www_claim"):
                self.www_claim = str(st["www_claim"])
            if st.get("csrf"):
                self.csrf = str(st["csrf"])
            if st.get("ig_app_id"):
                self.ig_app_id = str(st["ig_app_id"])
            if st.get("asbd_id"):
                self.asbd_id = str(st["asbd_id"])
        except Exception:
            pass

    def _save_session_state(self) -> None:
        try:
            with open(IG_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "www_claim": getattr(self, "www_claim", "0"),
                        "csrf": getattr(self, "csrf", ""),
                        "ig_app_id": getattr(self, "ig_app_id", "1217981644879628"),
                        "asbd_id": getattr(self, "asbd_id", "359341"),
                    },
                    f,
                    indent=2,
                )
        except Exception:
            pass

    def _sync_resp_headers(self, resp: Optional[requests.Response]) -> None:
        if resp is None:
            return
        changed = False
        h = resp.headers
        new_claim = h.get("x-ig-set-www-claim") or h.get("X-IG-Set-WWW-Claim")
        if new_claim and new_claim.strip() != getattr(self, "www_claim", ""):
            self.www_claim = new_claim.strip()
            changed = True
        new_csrf = resp.cookies.get("csrftoken")
        if new_csrf and new_csrf.strip() != getattr(self, "csrf", ""):
            self.csrf = new_csrf.strip()
            changed = True
        if changed:
            self._save_session_state()

    def _check_action_block(self, resp: Optional[requests.Response]) -> Optional[str]:
        if resp is None:
            return None
        txt = (resp.text or "").lower()
        for key in ("feedback_required", "checkpoint_required", "challenge_required"):
            if key in txt:
                self._blocked_until = time.time() + random.randint(1800, 3600)
                tg_send(f"[PR.SOCIAL AUTO {VERSION}] ⚠️ Akun kena {key}! Auto-pause 30-60 menit.")
                return key
        return None

    def _maybe_warmup(self) -> None:
        self._action_count = getattr(self, "_action_count", 0) + 1
        if self._action_count >= getattr(self, "_next_break_at", 12):
            self._action_count = 0
            self._next_break_at = random.randint(10, 15)
            pause_s = random.randint(120, 240)
            time.sleep(pause_s)
            try:
                self.http.get("https://www.instagram.com/", headers=self._mobile_html_headers(), timeout=15)
            except Exception:
                pass

    def _mobile_html_headers(self) -> Dict[str, str]:
        return {
            "host": "www.instagram.com",
            "dpr": getattr(self, "dpr", "2.3687500953674316"),
            "sec-ch-ua": self.ident["sec_ch_ua"],
            "sec-ch-ua-mobile": "?1",
            "sec-ch-ua-platform": '"Android"',
            "sec-ch-ua-platform-version": self.ident["sec_ch_ua_platform_ver"],
            "sec-ch-ua-model": self.ident["sec_ch_ua_model"],
            "sec-ch-ua-full-version-list": self.ident["sec_ch_ua_full"],
            "sec-ch-prefers-color-scheme": "dark",
            "upgrade-insecure-requests": "1",
            "user-agent": self.mobile_ua,
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "sec-fetch-site": "same-origin",
            "sec-fetch-mode": "navigate",
            "sec-fetch-user": "?1",
            "sec-fetch-dest": "document",
            "accept-language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
            "cookie": self.raw_cookie,
        }

    def _mobile_api_headers(self, referer: str, csrf_tok: str, lsd_tok: str = "", friendly_name: str = "") -> Dict[str, str]:
        hdr = {
            "host": "www.instagram.com",
            "sec-ch-ua-full-version-list": self.ident["sec_ch_ua_full"],
            "sec-ch-ua-platform": '"Android"',
            "x-csrftoken": csrf_tok or self.csrf,
            "sec-ch-ua": self.ident["sec_ch_ua"],
            "x-ig-max-touch-points": "5",
            "sec-ch-ua-mobile": "?1",
            "x-ig-app-id": getattr(self, "ig_app_id", "1217981644879628"),
            "sec-ch-ua-model": self.ident["sec_ch_ua_model"],
            "x-asbd-id": getattr(self, "asbd_id", "359341"),
            "sec-ch-prefers-color-scheme": "dark",
            "user-agent": self.mobile_ua,
            "content-type": "application/x-www-form-urlencoded",
            "sec-ch-ua-platform-version": self.ident["sec_ch_ua_platform_ver"],
            "accept": "*/*",
            "origin": "https://www.instagram.com",
            "sec-fetch-site": "same-origin",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
            "referer": referer,
            "accept-language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
            "cookie": self.raw_cookie,
        }
        if lsd_tok:
            hdr["x-fb-lsd"] = lsd_tok
        if getattr(self, "www_claim", ""):
            hdr["x-ig-www-claim"] = self.www_claim
        if friendly_name:
            hdr["x-fb-friendly-name"] = friendly_name
        return hdr

    @staticmethod
    def _rx(pattern: str, text: str, default: str = "") -> str:
        m = re.search(pattern, text)
        return m.group(1) if m else default

    @staticmethod
    def _rx_has_error(text: str) -> bool:
        return bool(re.search(r'"errors"\s*:\s*\[\s*\{', text or ""))

    @staticmethod
    def _rx_follow_ok(text: str) -> Optional[str]:
        t = text or ""
        if InstagramExecutor._rx_has_error(t):
            return None
        if re.search(r'"following"\s*:\s*true', t, re.I):
            return "following"
        if re.search(r'"outgoing_request"\s*:\s*true', t, re.I):
            return "requested"
        if re.search(r'"xdt_create_friendship"\s*:\s*\{', t, re.I):
            return "ok"
        return None

    @staticmethod
    def _rx_like_ok(text: str) -> bool:
        t = text or ""
        if InstagramExecutor._rx_has_error(t):
            return False
        return bool(
            re.search(r'"xdt_like_media"\s*:\s*\{', t, re.I)
            or re.search(r'"has_liked"\s*:\s*true', t, re.I)
            or re.search(r'"status"\s*:\s*"ok"', t, re.I)
        )

    @staticmethod
    def _rx_comment_ok(text: str) -> bool:
        t = text or ""
        if InstagramExecutor._rx_has_error(t):
            return False
        return bool(
            re.search(r'"xdt_api__v1__media__comment__create"\s*:\s*\{', t, re.I)
            or re.search(r'"comment"\s*:\s*\{[^}]*"pk"\s*:', t, re.I)
            or re.search(r'"comment_id"\s*:\s*"?\d+', t, re.I)
            or re.search(r'"status"\s*:\s*"ok"', t, re.I)
        )

    @staticmethod
    def _is_page_unavailable(status_code: int, html_txt: str) -> bool:
        if status_code == 404:
            return True
        low = (html_txt or "").lower()
        return (
            "sorry, this page isn't available" in low
            or "the link you followed may be broken" in low
            or "page not found • instagram" in low
        )

    def _extract_page_tokens(self, html_txt: str) -> Dict[str, str]:
        tok = {
            "av": self._rx(r'"actorID":"(\d+)"', html_txt, self.uid_self or "0"),
            "__hs": self._rx(r'"haste_session":"([^"]+)"', html_txt),
            "__ccg": self._rx(r'"connectionClass":"([^"]+)"', html_txt, "EXCELLENT"),
            "__rev": self._rx(r'"(?:rev|client_revision)":(\d+)', html_txt),
            "__hsi": self._rx(r'"hsi":"(\d+)"', html_txt),
            "__comet_req": self._rx(r"__comet_req=(\d+)", html_txt, "7"),
            "fb_dtsg": (
                self._rx(r'"DTSGInitData",\[\],\{"token":"([^"]+)"', html_txt)
                or self._rx(r'"DTSGInitialData"[^}]*?"token":"([^"]+)"', html_txt)
                or self._rx(r'name="fb_dtsg"\s+value="([^"]+)"', html_txt)
            ),
            "jazoest": self._rx(r"jazoest=(\d+)", html_txt) or self._rx(r'name="jazoest"\s+value="(\d+)"', html_txt),
            "lsd": (
                self._rx(r'"LSD",\[\],\{"token":"([^"]+)"', html_txt)
                or self._rx(r'"LSD"[^}]*?"token":"([^"]+)"', html_txt)
                or self._rx(r'name="lsd"\s+value="([^"]+)"', html_txt)
            ),
            "__spin_r": self._rx(r'"__spin_r":(\d+)', html_txt),
            "__spin_b": self._rx(r'"__spin_b":"([^"]+)"', html_txt, "trunk"),
            "__spin_t": self._rx(r'"__spin_t":(\d+)', html_txt),
            "dpr": self._rx(r'"dpr"\s*:\s*([0-9.]+)', html_txt, "3"),
            "csrf": self._rx(r'"csrf_token":"([^"]+)"', html_txt) or self.csrf,
        }
        if not tok["jazoest"] and tok["fb_dtsg"]:
            tok["jazoest"] = "2" + str(sum(ord(c) for c in tok["fb_dtsg"]))
        m_app = self._rx(r'"(?:X-IG-App-ID|appId|igAppId)"\s*:\s*"(\d{10,20})"', html_txt)
        if m_app:
            self.ig_app_id = m_app
        m_asbd = self._rx(r'"(?:X-ASBD-ID|asbd_id|asbdId)"\s*:\s*"(\d{4,10})"', html_txt)
        if m_asbd:
            self.asbd_id = m_asbd
        m_claim = self._rx(r'"(?:x-ig-www-claim|claim)"\s*:\s*"(hmac\.[^"]+)"', html_txt)
        if m_claim:
            self.www_claim = m_claim
        return tok

    def _build_gql_payload(self, tok: Dict[str, str], crn: str, friendly_name: str, variables: Dict[str, Any], doc_id: str) -> Dict[str, str]:
        req_n = getattr(self, "_gql_req_seq", 0) + 1
        self._gql_req_seq = req_n
        chars = "0123456789abcdefghijklmnopqrstuvwxyz"
        req_b36 = chars[req_n % len(chars)]
        rnd_s = ":".join("".join(random.choice(chars) for _ in range(6)) for _ in range(3))
        return {
            "av": tok.get("av") or self.uid_self or "0",
            "__d": "www",
            "__user": "0",
            "__a": "1",
            "__req": req_b36,
            "__hs": tok.get("__hs", ""),
            "dpr": str(tok.get("dpr") or "3"),
            "__ccg": tok.get("__ccg") or "EXCELLENT",
            "__rev": tok.get("__rev", ""),
            "__s": rnd_s,
            "__hsdp": "",
            "__hblp": "",
            "__sjsp": "",
            "__comet_req": tok.get("__comet_req") or "7",
            "fb_dtsg": tok.get("fb_dtsg", ""),
            "jazoest": tok.get("jazoest", ""),
            "lsd": tok.get("lsd", ""),
            "__spin_r": tok.get("__spin_r", ""),
            "__spin_b": tok.get("__spin_b") or "trunk",
            "__spin_t": tok.get("__spin_t", ""),
            "__crn": crn,
            "fb_api_caller_class": "RelayModern",
            "fb_api_req_friendly_name": friendly_name,
            "server_timestamps": "true",
            "variables": json.dumps(variables, separators=(",", ":")),
            "doc_id": doc_id,
        }

    def _resolve_gql_doc_id(self, html_txt: str, candidate_names: List[str], fallback_id: str = "", force_refresh: bool = False) -> Tuple[str, str]:
        unesc = (html_txt or "").replace("\\/", "/").replace('\\"', '"')
        for name in candidate_names:
            m = (
                re.search(rf'__d\("{re.escape(name)}_instagramRelayOperation",\[\],\(function\([^)]*\)\{{\w+\.exports="(\d{{15,20}})"', unesc)
                or re.search(rf'"{re.escape(name)}"[^}}]{{0,300}}?"id":"(\d{{15,20}})"', unesc)
                or re.search(rf'"id":"(\d{{15,20}})"[^}}]{{0,300}}?"{re.escape(name)}"', unesc)
            )
            if m:
                return name, m.group(1)
        return candidate_names[0], fallback_id

    def verify_session(self) -> Tuple[bool, str]:
        if not self.ready:
            return False, "Cookie IG tidak lengkap"
        try:
            r = self.http.get(
                "https://www.instagram.com/",
                headers=self._mobile_html_headers(),
                timeout=15,
                allow_redirects=False,
            )
            loc = r.headers.get("Location", "").lower()
            if r.status_code in (301, 302) and "login" in loc:
                return False, "Cookie expired / redirect login"
            body = r.text
            if "loginform" in body.lower() and not self.uid_self:
                return False, "Halaman login terdeteksi"
            if r.status_code == 200:
                if self.uid_self and (f'"viewerId":"{self.uid_self}"' in body or f'"actorID":"{self.uid_self}"' in body or self.uid_self in body):
                    return True, f"UID:{self.uid_self}"
                if "logout" in body.lower() or '"viewer"' in body:
                    return True, f"UID:{self.uid_self or 'OK'}"
            return False, f"HTTP {r.status_code}"
        except Exception as e:
            return False, str(e)[:40]

    def _is_truly_logged_out(self) -> bool:
        ok, _ = self.verify_session()
        return not ok

    def _fetch_profile_html(self, username: str) -> Tuple[str, Dict[str, str]]:
        user = str(username or "").lstrip("@").strip()
        if not user:
            return "", {}
        try:
            r = self.http.get(
                f"https://www.instagram.com/{user}/",
                headers=self._mobile_html_headers(),
                timeout=20,
                allow_redirects=True,
            )
            self._sync_resp_headers(r)
            if r.status_code == 200 and r.text:
                tok = self._extract_page_tokens(r.text)
                return r.text, tok
        except Exception:
            pass
        return "", {}

    def follow(self, username: str) -> Tuple[bool, str, bool]:
        user = username.lstrip("@").strip().rstrip("/")
        if not user or user == "-":
            return False, "Username target kosong", False
        try:
            prof_url = f"https://www.instagram.com/{user}/"
            resp1 = None
            for _try in range(2):
                try:
                    resp1 = self.http.get(prof_url, headers=self._mobile_html_headers(), timeout=15, allow_redirects=True)
                    break
                except (requests.ConnectionError, requests.Timeout):
                    if _try == 1:
                        raise
                    time.sleep(2.5)
            html_txt = resp1.text
            if self._is_page_unavailable(resp1.status_code, html_txt):
                return False, f"Akun @{user} tidak ditemukan (404)", False
            unesc = html_txt.replace('\\"', '"')
            target_id = (
                self._rx(r'"target_id":"(\d+)"', unesc)
                or self._rx(r'"profilePage_(\d+)"', unesc)
                or self._rx(r'"userID":"(\d+)"', unesc)
            )
            tok = self._extract_page_tokens(html_txt)
            if not target_id or not tok["fb_dtsg"] or not tok["lsd"]:
                if self._is_truly_logged_out():
                    return False, "Cookie IG expired", True
                return False, f"Gagal ekstrak token profil @{user}", False
            time.sleep(random.uniform(1.8, 3.6))
            for attempt_refresh in (False, True):
                fname, doc_id = self._resolve_gql_doc_id(
                    html_txt,
                    ["usePolarisFollowMutation"],
                    fallback_id="26508036048874888",
                    force_refresh=attempt_refresh,
                )
                data = self._build_gql_payload(
                    tok=tok,
                    crn="comet.igweb.PolarisProfilePostsTabRoute",
                    friendly_name=fname,
                    variables={
                        "target_user_id": target_id,
                        "container_module": "profile",
                        "nav_chain": "PolarisProfilePostsTabRoot:profilePage:1:via_cold_start",
                    },
                    doc_id=doc_id,
                )
                headers1 = self._mobile_api_headers(
                    referer=prof_url,
                    csrf_tok=tok["csrf"],
                    lsd_tok=tok["lsd"],
                    friendly_name=fname,
                )
                response = self.http.post(
                    "https://www.instagram.com/api/graphql",
                    data=data,
                    headers=headers1,
                    timeout=15,
                    allow_redirects=False,
                )
                if response.status_code == 429:
                    time.sleep(random.uniform(25.0, 40.0))
                    return False, f"IG rate limit saat follow @{user}", False
                if response.status_code == 200:
                    f_state = self._rx_follow_ok(response.text)
                    if f_state == "requested":
                        return True, f"Follow @{user} (requested) sukses", False
                    if f_state in ("following", "ok"):
                        return True, f"Follow @{user} sukses", False
                if attempt_refresh:
                    fresh_html, fresh_tok = self._fetch_profile_html(user)
                    if fresh_html:
                        html_txt = fresh_html
                        if fresh_tok:
                            tok = fresh_tok
                self._write_debug("FOLLOW_GQL_FAIL", f"retry={attempt_refresh} doc_id={doc_id} @{user} status={response.status_code} body={response.text[:250]}")
                if response.status_code in (401, 403) and self._is_truly_logged_out():
                    return False, f"Cookie IG expired (HTTP {response.status_code})", True
            try:
                r_rest = self.http.post(
                    f"https://www.instagram.com/api/v1/friendships/create/{target_id}/",
                    headers=self._mobile_api_headers(referer=prof_url, csrf_tok=tok.get("csrf") or self.csrf),
                    timeout=20,
                )
                if r_rest.status_code == 200 and self._rx_follow_ok(r_rest.text):
                    return True, f"Follow @{user} (REST) sukses", False
            except Exception:
                pass
            return False, f"Gagal follow @{user}", False
        except Exception as e:
            self._write_debug("FOLLOW_EXC", f"@{user}: {e}")
            return False, f"Error follow: {str(e)[:40]}", False

    def _fetch_media_context(self, url: str) -> Tuple[str, Dict[str, str], str, str, bool]:
        raw_url = str(url or "").strip()
        m_code = re.search(r"/(p|reel|reels|tv)/([A-Za-z0-9_-]+)", raw_url)
        orig_kind = (m_code.group(1) if m_code else "p").lower()
        shortcode = m_code.group(2) if m_code else ""
        candidates: List[str] = []
        if raw_url:
            candidates.append(raw_url)
        if shortcode:
            if orig_kind in ("reel", "reels"):
                candidates.extend([
                    f"https://www.instagram.com/reel/{shortcode}/",
                    f"https://www.instagram.com/p/{shortcode}/",
                ])
            else:
                candidates.extend([
                    f"https://www.instagram.com/p/{shortcode}/",
                    f"https://www.instagram.com/reel/{shortcode}/",
                ])
        seen = set()
        uniq_urls = []
        for u in candidates:
            if u not in seen:
                seen.add(u)
                uniq_urls.append(u)
        mid = ""
        tok: Dict[str, str] = {}
        referer = raw_url
        html_txt = ""
        saw_404 = False
        for cand in uniq_urls:
            try:
                r = self.http.get(cand, headers=self._mobile_html_headers(), timeout=20, allow_redirects=True)
                self._sync_resp_headers(r)
                if r.status_code == 404:
                    saw_404 = True
                    continue
                if r.status_code != 200 or not r.text:
                    continue
                html_txt = r.text
                referer = str(r.url or cand)
                tok = self._extract_page_tokens(html_txt)
                mid = (
                    self._rx(r'"media_id"\s*:\s*"(\d+)"', html_txt)
                    or self._rx(r'"mediaId"\s*:\s*"(\d+)"', html_txt)
                    or self._rx(r'instagram://media\?id=(\d+)', html_txt)
                    or self._rx(r'"pk"\s*:\s*"?(\d{10,25})"?', html_txt)
                )
                if mid:
                    break
            except Exception:
                continue
        not_found = (not mid and saw_404 and not html_txt)
        return mid, tok, referer, html_txt, not_found

    def like(self, url: str) -> Tuple[bool, str, bool]:
        mid, tok, referer, html_txt, not_found = self._fetch_media_context(url)
        if not_found:
            return False, "Postingan IG tidak ditemukan (404)", False
        if not mid:
            return False, "Media ID post tidak ditemukan", False
        if not tok.get("fb_dtsg") or not tok.get("lsd"):
            if self._is_truly_logged_out():
                return False, "Cookie IG expired", True
            return False, "Gagal ekstrak token halaman post IG", False
        time.sleep(random.uniform(1.8, 3.6))
        for attempt_refresh in (False, True):
            fname, doc_id = self._resolve_gql_doc_id(
                html_txt,
                ["PolarisAPILikePostMutation"],
                fallback_id="28051398997871885",
                force_refresh=attempt_refresh,
            )
            data = self._build_gql_payload(
                tok=tok,
                crn="comet.igweb.PolarisPostRoute",
                friendly_name=fname,
                variables={"input": {"media_id": str(mid)}},
                doc_id=doc_id,
            )
            r = self.http.post(
                "https://www.instagram.com/api/graphql",
                data=data,
                headers=self._mobile_api_headers(referer=referer, csrf_tok=tok["csrf"], lsd_tok=tok["lsd"], friendly_name=fname),
                timeout=15,
                allow_redirects=False,
            )
            if r.status_code == 429:
                time.sleep(random.uniform(25.0, 40.0))
                return False, f"IG rate limit saat like {mid}", False
            if r.status_code == 200 and self._rx_like_ok(r.text):
                return True, f"Like media {mid} sukses", False
            if attempt_refresh:
                _mid2, _tok2, _ref2, _html2, _nf2 = self._fetch_media_context(url)
                if _html2:
                    html_txt = _html2
                if _tok2:
                    tok = _tok2
                if _ref2:
                    referer = _ref2
                if _mid2:
                    mid = _mid2
            if r.status_code in (401, 403) and self._is_truly_logged_out():
                return False, f"Cookie IG expired (HTTP {r.status_code})", True
        r_rest = self.http.post(
            f"https://www.instagram.com/api/v1/web/likes/{mid}/like/",
            headers=self._mobile_api_headers(referer=referer, csrf_tok=tok.get("csrf") or self.csrf),
            timeout=15,
            allow_redirects=False,
        )
        if r_rest.status_code == 200 and re.search(r'"status"\s*:\s*"ok"', r_rest.text, re.I):
            return True, f"Like media {mid} sukses", False
        return False, f"Gagal like media {mid}", False

    @staticmethod
    def _extract_comment_text(start_data: Dict[str, Any], row_obj: Dict[str, Any]) -> str:
        target_keys = ("comment_text", "comment_body", "comment", "reply_text", "text", "message", "content")
        found: Dict[str, str] = {}

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    kl = str(k).lower().strip()
                    if kl in target_keys and isinstance(v, str):
                        vs = v.strip()
                        if vs and vs != "-" and kl not in found:
                            found[kl] = vs
                    elif isinstance(v, (dict, list)):
                        walk(v)
            elif isinstance(node, list):
                for it in node:
                    walk(it)

        walk(start_data)
        walk(row_obj)
        for k in target_keys:
            if k in found:
                return found[k]
        return ""

    def comment(self, url: str, text: str) -> Tuple[bool, str, bool]:
        if not text:
            return False, "Teks komentar kosong dari pr.social", False
        mid, tok, referer, html_txt, not_found = self._fetch_media_context(url)
        if not_found:
            return False, "Postingan IG tidak ditemukan (404)", False
        if not mid:
            return False, "Media ID post tidak ditemukan", False
        time.sleep(random.uniform(2.0, 4.0))
        if tok.get("fb_dtsg") and tok.get("lsd"):
            comment_mutations = [
                "PolarisCommentCreateMutation",
                "usePolarisCreateCommentMutation",
                "PolarisPostCommentsCreateMutation",
                "PolarisCreateCommentMutation",
            ]
            for attempt_refresh in (False, True):
                fname, doc_id = self._resolve_gql_doc_id(
                    html_txt,
                    comment_mutations,
                    fallback_id="",
                    force_refresh=attempt_refresh,
                )
                if not doc_id:
                    continue
                data = self._build_gql_payload(
                    tok=tok,
                    crn="comet.igweb.PolarisPostRoute",
                    friendly_name=fname,
                    variables={"input": {"media_id": str(mid), "comment_text": text}},
                    doc_id=doc_id,
                )
                r_gql = self.http.post(
                    "https://www.instagram.com/api/graphql",
                    data=data,
                    headers=self._mobile_api_headers(referer=referer, csrf_tok=tok["csrf"], lsd_tok=tok["lsd"], friendly_name=fname),
                    timeout=15,
                    allow_redirects=False,
                )
                if r_gql.status_code == 429:
                    time.sleep(random.uniform(25.0, 40.0))
                    return False, f"IG rate limit saat komentar {mid}", False
                if r_gql.status_code == 200 and self._rx_comment_ok(r_gql.text):
                    return True, f"Komentar media {mid} sukses", False
                if r_gql.status_code in (401, 403) and self._is_truly_logged_out():
                    return False, f"Cookie IG expired (HTTP {r_gql.status_code})", True
        rest_hdr = self._mobile_api_headers(referer=referer, csrf_tok=tok.get("csrf") or self.csrf)
        rest_hdr["x-requested-with"] = "XMLHttpRequest"
        r = self.http.post(
            f"https://www.instagram.com/api/v1/web/comments/{mid}/add/",
            headers=rest_hdr,
            data={"comment_text": text},
            timeout=15,
            allow_redirects=False,
        )
        if r.status_code == 200 and self._rx_comment_ok(r.text):
            return True, f"Komentar media {mid} sukses", False
        if r.status_code in (401, 403) and self._is_truly_logged_out():
            return False, f"Cookie IG expired / challenge (HTTP {r.status_code})", True
        return False, f"Gagal komentar HTTP {r.status_code}", False

    @staticmethod
    def _extract_ig_target(start_data: Dict[str, Any], row_obj: Dict[str, Any]) -> Tuple[str, str, str]:
        found_urls: List[str] = []
        found_users: List[str] = []
        found_acts: List[str] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    kl = str(k).lower()
                    if isinstance(v, str) and v.strip():
                        vs = v.strip()
                        if "instagram.com/" in vs:
                            found_urls.append(vs)
                        elif kl in ("target_username", "username", "target", "login", "handle", "screen_name") and vs != "-":
                            found_users.append(vs.lstrip("@"))
                        elif kl in ("type", "action", "task_type", "kind"):
                            found_acts.append(vs.lower())
                    else:
                        walk(v)
            elif isinstance(node, list):
                for it in node:
                    walk(it)

        walk(start_data)
        walk(row_obj)
        known_acts = ("comment", "like", "follow", "sub")
        act = next((a for a in found_acts if any(kw in a for kw in known_acts)), found_acts[0] if found_acts else "follow")
        url = found_urls[0] if found_urls else ""
        uname = found_users[0] if found_users else ""
        if url:
            m_sc = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url)
            if m_sc:
                uname = m_sc.group(1)
            else:
                m_u = re.search(r"instagram\.com/([A-Za-z0-9._]+)", url)
                if m_u and m_u.group(1).lower() not in ("p", "reel", "reels", "tv", "explore", "stories"):
                    uname = m_u.group(1)
        return act, url, uname

    def run_task(self, start_data: Dict[str, Any], row_obj: Dict[str, Any]) -> Tuple[bool, str, bool]:
        if not self.ready:
            return False, "Cookie IG belum terpasang", True
        act, url, uname = self._extract_ig_target(start_data, row_obj)
        try:
            if "comment" in act:
                ctext = self._extract_comment_text(start_data, row_obj)
                return self.comment(url, ctext)
            if "like" in act or any(seg in url for seg in ("/p/", "/reel/", "/reels/", "/tv/")):
                return self.like(url)
            if "follow" in act or "sub" in act:
                return self.follow(uname)
            return False, f"Tipe tugas belum didukung ({act})", False
        except Exception as e:
            return False, f"IG error: {str(e)[:50]}", False


# =====================================================================
# PR.SOCIAL API
# =====================================================================
def pr_api(
    method: str,
    path: str,
    referer: str,
    cookies: List[str],
    payload: Optional[Dict[str, Any]] = None,
    html_nav: bool = False,
) -> Dict[str, Any]:
    PR_RATE_LIMITER.acquire()
    body = None
    if payload is not None:
        body = "{}" if not payload else json.dumps(payload, separators=(",", ":"))
    cookie_header = _merge_cookie_header(cookies, PR_SESSION)
    headers: Dict[str, str] = {"Cookie": cookie_header, "Referer": referer}
    if html_nav:
        headers.update({
            "upgrade-insecure-requests": "1",
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "sec-fetch-site": "same-origin",
            "sec-fetch-mode": "navigate",
            "sec-fetch-dest": "document",
        })
    else:
        headers.update({
            "accept": "application/json, text/plain, */*",
            "sec-fetch-site": "same-origin",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
        })
    if body is not None:
        headers["content-type"] = "application/json"
        headers["origin"] = "https://pr.social"
    try:
        resp = PR_SESSION.request(
            method.upper(),
            "https://pr.social" + path,
            headers=headers,
            data=body,
            timeout=30,
            allow_redirects=False,
        )
    except requests.RequestException as e:
        return {"ok": False, "status": 0, "error": str(e), "raw": None, "data": None}
    if resp.status_code == 429:
        wait_429 = _compute_429_wait(resp)
        return {"ok": False, "status": 429, "retry_after": wait_429, "error": f"Rate limit ({wait_429}s)", "raw": resp.text, "data": None}
    PR_BACKOFF.reset()
    if 200 <= resp.status_code < 300:
        _reset_429_streak()
    if resp.status_code in (301, 302) and "/login" in resp.headers.get("Location", "").lower():
        return {"ok": False, "status": 401, "error": "Redirect login", "raw": resp.text, "data": None}
    if html_nav:
        return {"ok": 200 <= resp.status_code < 400, "status": resp.status_code, "error": None, "raw": resp.text, "data": None}
    try:
        return {"ok": 200 <= resp.status_code < 300, "status": resp.status_code, "error": None, "raw": resp.text, "data": resp.json()}
    except ValueError as e:
        return {"ok": False, "status": resp.status_code, "error": str(e), "raw": resp.text, "data": None}


def get_profile(cookies: List[str], fallback_bal: str = "0") -> Dict[str, Any]:
    info: Dict[str, Any] = {"id": "-", "username": "-", "balance": fallback_bal, "expired": False}
    r = pr_api("GET", "/api/auth/me", "https://pr.social/dashboard", cookies)
    if r["status"] in (401, 403):
        info["expired"] = True
        return info
    if r["ok"] and isinstance(r["data"], dict):
        if isinstance(r["data"].get("user"), dict):
            u = r["data"]["user"]
            info["id"] = u.get("id", "-")
            info["username"] = u.get("username", "-")
            info["balance"] = u.get("balance", fallback_bal)
    return info


def find_ig_account_ids(cookies: List[str], list_data: Dict[str, Any]) -> List[int]:
    priority: List[int] = []
    others: List[int] = []

    def scan(node: Any) -> None:
        if isinstance(node, dict):
            plat = str(node.get("platform") or node.get("network") or "").lower().strip()
            aid: Optional[int] = None
            for k in ("id", "social_account_id", "account_id"):
                v = node.get(k)
                if v is not None and str(v).isdigit():
                    aid = int(v)
                    break
            if aid and plat == "instagram":
                if aid not in priority and aid not in others:
                    priority.append(aid)
            for v in node.values():
                scan(v)
        elif isinstance(node, list):
            for item in node:
                scan(item)

    scan(list_data)
    for path in ("/api/cabinet/accounts", "/api/social-accounts", "/api/auth/me"):
        r = pr_api("GET", path, "https://pr.social/tasks", cookies)
        if r["ok"] and isinstance(r["data"], dict):
            scan(r["data"])
    return priority + [x for x in others if x not in priority]


def parse_err(res: Dict[str, Any]) -> str:
    d = res.get("data")
    st = res.get("status", 0)
    if isinstance(d, dict):
        for k in ("error", "message", "msg", "code"):
            if d.get(k):
                return f"HTTP {st} · {d[k]}"
    raw = str(res.get("raw") or "")[:75].strip()
    return f"HTTP {st} · {raw or res.get('error') or 'no response'}"


# =====================================================================
# WORKER LOOP HEADLESS (UNLIMITED MODE)
# =====================================================================
def run_worker_loop() -> None:
    completed_tids: Set[int] = _load_history_task_ids()
    failed_tids: Set[int] = set()
    retry_403: Dict[int, int] = {}
    session_done = 0
    total_session_done = 0
    balance_est = 0.0

    cookies = [PR_COOKIE] if PR_COOKIE else []
    ig_cookie = IG_COOKIE

    if not cookies:
        tg_send(f"[{VERSION}] ❌ PR_COOKIE belum diset di Environment Variables!")
        log_line("START", "PR_COOKIE kosong")
        sys.exit(1)
    if not ig_cookie:
        tg_send(f"[{VERSION}] ❌ IG_COOKIE belum diset di Environment Variables!")
        log_line("START", "IG_COOKIE kosong")
        sys.exit(1)

    mode_label = "UNLIMITED ♾" if UNLIMITED else f"{MAX_SESSION_TASKS}/sesi"
    tg_send(f"[PR.SOCIAL AUTO {VERSION}] 🚀 Worker starting (mode: {mode_label})...")

    while True:
        try:
            while _PAUSE_EVENT.is_set():
                time.sleep(2)

            if _RESET_SESSION_FLAG.is_set():
                _RESET_SESSION_FLAG.clear()
                session_done = 0
                log_line("SESSION", "Session counter di-reset ke 0")

            user = get_profile(cookies, "0")
            if user.get("expired"):
                msg = (
                    f"[PR.SOCIAL AUTO {VERSION}] ⚠️ Cookie PR.SOCIAL expired!\n"
                    f"Update ENV PR_COOKIE di Railway lalu redeploy."
                )
                tg_send(msg)
                log_line("AUTH", "PR_COOKIE expired — exit(1) agar Railway redeploy")
                time.sleep(30)
                sys.exit(1)

            if balance_est == 0.0:
                try:
                    balance_est = float(user.get("balance") or 0)
                except (ValueError, TypeError):
                    balance_est = 0.0

            ig = InstagramExecutor(ig_cookie)
            ok_ig, ig_label = ig.verify_session()
            if not ok_ig:
                msg = (
                    f"[PR.SOCIAL AUTO {VERSION}] ⚠️ Cookie Instagram expired ({ig_label})!\n"
                    f"Update ENV IG_COOKIE di Railway lalu redeploy."
                )
                tg_send(msg)
                log_line("AUTH", f"IG_COOKIE expired ({ig_label}) — exit(1)")
                time.sleep(30)
                sys.exit(1)

            log_line("AUTH", f"PR={user.get('username')} IG={ig_label} bal={balance_est:.4f}")

            # Ambil halaman daftar tugas
            list_data: Dict[str, Any] = {}
            merged_rows: List[Dict[str, Any]] = []
            seen_page_ids: Set[int] = set()
            for page_num in range(1, 4):
                if page_num > 1:
                    time.sleep(random.uniform(1.2, 2.5))
                res_p = pr_api(
                    "GET",
                    f"/api/cabinet/tasks/list?sort=reward&p={page_num}&net=instagram",
                    "https://pr.social/tasks",
                    cookies,
                )
                if res_p["status"] == 0:
                    log_line("NET", "Koneksi error saat scan, tunggu 15s")
                    time.sleep(15)
                    break
                if res_p["status"] == 429:
                    w429 = int(res_p.get("retry_after") or 30)
                    log_line("429", f"Rate limit scan, jeda {w429}s")
                    time.sleep(w429)
                    break
                if res_p["status"] in (401, 403):
                    log_line("AUTH", "PR.SOCIAL 401/403 — exit(1)")
                    sys.exit(1)
                if res_p["ok"] and isinstance(res_p["data"], dict):
                    if page_num == 1:
                        list_data = res_p["data"]
                    p_rows = res_p["data"].get("list", {}).get("rows", []) or []
                    if not p_rows:
                        break
                    new_in_page = 0
                    for r_item in p_rows:
                        if isinstance(r_item, dict) and "id" in r_item:
                            rid = int(r_item["id"])
                            if rid not in seen_page_ids:
                                seen_page_ids.add(rid)
                                new_in_page += 1
                                if rid not in failed_tids and rid not in completed_tids:
                                    merged_rows.append(r_item)
                    if new_in_page == 0 or len(merged_rows) >= 8:
                        break
                else:
                    break

            if isinstance(list_data.get("list"), dict):
                list_data["list"]["rows"] = merged_rows

            candidates = find_ig_account_ids(cookies, list_data)
            if not candidates:
                log_line("TASK", "Social ID Instagram tidak ditemukan, tunggu 10s")
                time.sleep(10)
                continue
            sid = candidates[0]

            idx = 0
            while True:
                while _PAUSE_EVENT.is_set():
                    time.sleep(2)

                rows = list_data.get("list", {}).get("rows", [])
                if not rows or idx >= len(rows) or "id" not in rows[idx]:
                    break
                row = rows[idx]
                tid = int(row["id"])
                uname = "@" + str(row.get("target") or "-").lstrip("@")
                act = str(row.get("type") or row.get("action") or row.get("task_type") or "follow").lower().strip()
                try:
                    rew = float(row.get("reward") or 0.0)
                except (ValueError, TypeError):
                    rew = 0.0

                if tid in completed_tids or tid in failed_tids:
                    idx += 1
                    continue
                if ALLOWED_ACTIONS and not any(a in act for a in ALLOWED_ACTIONS):
                    failed_tids.add(tid)
                    idx += 1
                    continue
                if MIN_REWARD > 0 and rew < MIN_REWARD:
                    failed_tids.add(tid)
                    idx += 1
                    continue

                log_line("TASK", f"Ambil #{tid} {act} {uname} +{rew:.4f}")
                res_start = pr_api("POST", f"/api/tasks/{tid}/start", "https://pr.social/tasks", cookies, {"social_account_id": sid})
                if res_start["status"] == 0:
                    time.sleep(8)
                    continue
                if res_start["status"] in (401, 403):
                    if "follows are being checked" in parse_err(res_start).lower():
                        failed_tids.add(tid)
                        idx += 1
                        continue
                    retry_403[tid] = retry_403.get(tid, 0) + 1
                    if retry_403[tid] >= 2:
                        failed_tids.add(tid)
                        idx += 1
                        continue
                    time.sleep(3)
                    continue
                if res_start["status"] == 429:
                    w429 = int(res_start.get("retry_after") or 60)
                    time.sleep(w429)
                    break
                if res_start["status"] == 409:
                    err = parse_err(res_start)
                    log_line("CONFLICT", err)
                    failed_tids.add(tid)
                    idx += 1
                    continue
                if not res_start["ok"] or not isinstance(res_start["data"], dict) or not res_start["data"].get("ok"):
                    err_s = parse_err(res_start)
                    if any(w in err_s.lower() for w in ("already", "completed", "done", "taken")):
                        completed_tids.add(tid)
                    else:
                        failed_tids.add(tid)
                        log_line("SKIP", f"#{tid} {err_s}")
                    idx += 1
                    continue

                start_data = res_start["data"]
                parsed_act, _, parsed_u = InstagramExecutor._extract_ig_target(start_data, row)
                eff_act = act or parsed_act or "follow"
                t_user = "@" + (parsed_u or uname.lstrip("@"))

                ok_exec, msg_exec, ig_expired = ig.run_task(start_data, row)
                if ig_expired:
                    tg_send(
                        f"[PR.SOCIAL AUTO {VERSION}] ⚠️ Cookie IG expired di tengah sesi!\n"
                        f"Update ENV IG_COOKIE lalu redeploy."
                    )
                    log_line("AUTH", f"IG expired: {msg_exec} — exit(1)")
                    time.sleep(30)
                    sys.exit(1)

                if not ok_exec:
                    failed_tids.add(tid)
                    log_line("SKIP", f"#{tid} {msg_exec}")
                    time.sleep(2.5)
                    idx += 1
                    continue

                wait_sec = random.randint(DELAY_MIN, DELAY_MAX)
                log_line("WAIT", f"Jeda {wait_sec}s sebelum verifikasi #{tid}")
                time.sleep(wait_sec)

                res_chk = pr_api("POST", f"/api/tasks/{tid}/api-check", "https://pr.social/tasks", cookies, {})
                if res_chk["status"] == 429:
                    w429 = int(res_chk.get("retry_after") or 25)
                    time.sleep(w429)
                    continue
                if res_chk["status"] in (401, 403):
                    time.sleep(5)
                    continue

                chk_data = res_chk["data"] if (res_chk["ok"] and isinstance(res_chk["data"], dict)) else {}
                eligible = bool(chk_data.get("eligible"))
                code = str(chk_data.get("code") or "unknown")
                if not eligible:
                    failed_tids.add(tid)
                    log_line("REJECT", f"#{tid} {code}")
                    time.sleep(2.5)
                    idx += 1
                    continue

                # ============ SUKSES ============
                completed_tids.add(tid)
                session_done += 1
                total_session_done += 1
                balance_est = balance_est + rew
                log_history(tid, t_user, eff_act, rew, code)

                tg_notify_success(eff_act, t_user, rew, session_done, total_session_done, balance_est)
                log_line("OK", f"#{tid} {eff_act} {t_user} +{rew:.4f} prog={session_done}/{MAX_SESSION_TASKS if not UNLIMITED else '∞'} bal={balance_est:.4f}")

                # Mode terbatas: break + notif target
                if not UNLIMITED and session_done >= MAX_SESSION_TASKS:
                    tg_notify_target()
                    log_line("SESSION", f"Target {MAX_SESSION_TASKS}/{MAX_SESSION_TASKS} tercapai, jeda {BREAK_SECONDS}s lalu reset")
                    time.sleep(BREAK_SECONDS)
                    session_done = 0

                # Refresh daftar
                rem_local = [
                    r for r in rows
                    if isinstance(r, dict)
                    and "id" in r
                    and int(r["id"]) not in completed_tids
                    and int(r["id"]) not in failed_tids
                ]
                if rem_local:
                    list_data["list"]["rows"] = rem_local
                    idx = 0
                else:
                    time.sleep(random.uniform(1.5, 3.0))
                    res_next = pr_api(
                        "GET",
                        "/api/cabinet/tasks/list?sort=reward&p=1&net=instagram&next=1",
                        "https://pr.social/tasks",
                        cookies,
                    )
                    if res_next["ok"] and isinstance(res_next["data"], dict):
                        list_data = res_next["data"]
                    else:
                        fb = pr_api(
                            "GET",
                            "/api/cabinet/tasks/list?sort=reward&p=1&net=instagram",
                            "https://pr.social/tasks",
                            cookies,
                        )
                        if fb["ok"] and isinstance(fb["data"], dict):
                            list_data = fb["data"]
                    if isinstance(list_data.get("list"), dict) and isinstance(list_data["list"].get("rows"), list):
                        list_data["list"]["rows"] = [
                            r for r in list_data["list"]["rows"]
                            if isinstance(r, dict)
                            and "id" in r
                            and int(r["id"]) not in completed_tids
                            and int(r["id"]) not in failed_tids
                        ]
                    idx = 0

            # Idle refresh
            log_line("IDLE", f"Antrean selesai, refresh dalam {IDLE_REFRESH}s")
            for _ in range(IDLE_REFRESH):
                if _PAUSE_EVENT.is_set():
                    break
                time.sleep(1)

        except SystemExit:
            raise
        except Exception as e:
            log_line("LOOP_ERR", str(e))
            time.sleep(5)


# =====================================================================
# MAIN
# =====================================================================
def main() -> None:
    log_line("BOOT", f"PR.SOCIAL AUTO {VERSION} | PORT={PORT} | DATA_DIR={DATA_DIR}")
    log_line("BOOT", f"MODE={'UNLIMITED ♾' if UNLIMITED else str(MAX_SESSION_TASKS) + '/sesi'}")

    # 1) Healthcheck HTTP (Railway butuh port listen)
    start_health_server()

    # 2) Telegram bot via Telebot polling
    start_polling_bot()

    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        log_line("CONFIG", "TG_BOT_TOKEN / TG_CHAT_ID kosong — notifikasi nonaktif")
    else:
        log_line("CONFIG", f"Telegram aktif via telebot, chat_id={TG_CHAT_ID}")
        tg_send(f"[PR.SOCIAL AUTO {VERSION}] 🚀 Bot online via Telebot polling")

    try:
        run_worker_loop()
    except KeyboardInterrupt:
        log_line("EXIT", "KeyboardInterrupt")
        sys.exit(0)


if __name__ == "__main__":
    main()
