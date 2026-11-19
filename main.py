import asyncio
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import web
from telethon import TelegramClient, functions
from telethon.errors import (
    FloodWaitError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

# Ep day log ngay lap tuc len Render
sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

API_ID = 30151709
API_HASH = "07a6ed32edba42b8fc9015c2386cc03f"

# Mat khau quan tri de them/xoa tai khoan tren web
ADMIN_PASS = "concachahaha"

DATA_FILE = "accounts.json"
tz = ZoneInfo("Asia/Ho_Chi_Minh")

# Bo nho dem thoi tiet theo tung tinh/thanh pho
weather_cache = {}
# Luu trang thai cho nhap OTP/2FA
pending_logins = {}
# Danh sach client dang chay song song
active_tasks = {}


def load_accounts():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print("Loi doc accounts.json:", e, flush=True)
    return []


def save_accounts(accounts):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(accounts, f, ensure_ascii=False, indent=2)


def fetch_weather_sync(city_query):
    encoded_city = urllib.parse.quote(city_query.strip())
    url = f"https://wttr.in/{encoded_city}?format=j1"
    req = urllib.request.Request(url, headers={"User-Agent": "curl/7.68.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return round(float(data["current_condition"][0]["temp_C"]))


async def get_temperature(city_query):
    key = city_query.strip().lower()
    now_ts = datetime.now(tz).timestamp()
    cached = weather_cache.get(key)

    if cached and (now_ts - cached["time"] < 900):
        return cached["temp"]

    try:
        temp = await asyncio.to_thread(fetch_weather_sync, city_query)
        weather_cache[key] = {"temp": temp, "time": now_ts}
        return temp
    except Exception as e:
        print(f"Loi lay thoi tiet ({city_query}):", e, flush=True)
        return cached["temp"] if cached else None


async def worker_account(acc_id, acc_data, is_legacy_file=False):
    prefix = acc_data.get("prefix", "User")
    device = acc_data.get("device", "Phone")
    city_label = acc_data.get("city_label", "VN")
    city_query = acc_data.get("city_query", city_label)

    if is_legacy_file:
        client = TelegramClient("only_rename", API_ID, API_HASH)
    else:
        client = TelegramClient(StringSession(acc_data["session"]), API_ID, API_HASH)

    last_name = ""

    try:
        await client.connect()
        if not await client.is_user_authorized():
            print(f"[{prefix}] Session het han hoac bi thu hoi!", flush=True)
            acc_data["status"] = "Session hết hạn"
            return

        acc_data["status"] = "Đang chạy"
        print(f"[{prefix}] Da khoi dong dong ho 24/7!", flush=True)
        weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

        while True:
            try:
                now = datetime.now(tz)
                temp = await get_temperature(city_query)
                day = weekdays[now.weekday()]
                weather_text = f"{city_label} {temp}°" if temp is not None else city_label

                new_name = (
                    f"{prefix} | "
                    f"{day}, {now.strftime('%d/%m')} - "
                    f"{now.strftime('%H:%M')} - "
                    f"{weather_text} | "
                    f"{device}"
                )

                if new_name != last_name:
                    await asyncio.wait_for(
                        client(functions.account.UpdateProfileRequest(first_name=new_name)),
                        timeout=15,
                    )
                    last_name = new_name
                    acc_data["current_name"] = new_name
                    acc_data["status"] = "Đang chạy"
                    print(f"[{prefix}] Da cap nhat: {new_name}", flush=True)

            except asyncio.TimeoutError:
                print(f"[{prefix}] Timeout mang, dang ket noi lai...", flush=True)
                await client.disconnect()
                await client.connect()
            except FloodWaitError as e:
                acc_data["status"] = f"FloodWait ({e.seconds}s)"
                print(f"[{prefix}] Dinh FloodWait {e.seconds}s", flush=True)
                await asyncio.sleep(e.seconds + 2)
            except Exception as err:
                acc_data["status"] = f"Lỗi: {str(err)[:30]}"
                print(f"[{prefix}] Loi:", err, flush=True)

            now_after = datetime.now(tz)
            sleep_sec = max(1.0, 60 - now_after.second + 0.2)
            await asyncio.sleep(sleep_sec)

    except asyncio.CancelledError:
        print(f"[{prefix}] Da dung worker.", flush=True)
    finally:
        await client.disconnect()


def start_account_task(acc_id, acc_data, is_legacy_file=False):
    if acc_id in active_tasks and not active_tasks[acc_id].done():
        active_tasks[acc_id].cancel()
    task = asyncio.create_task(worker_account(acc_id, acc_data, is_legacy_file))
    active_tasks[acc_id] = task


# ==================== GIAO DIEN WEB DASHBOARD ====================
HTML_PAGE = """<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Telegram Clock Manager</title>
<style>
  :root { --bg: #0a0a0c; --card: #131318; --border: #24242e; --text: #e4e4e7; --muted: #8e8e98; --accent: #00e5ff; --danger: #ff4757; }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { background: var(--bg); color: var(--text); margin: 0; padding: 16px; display: flex; justify-content: center; }
  .wrap { width: 100%; max-width: 540px; }
  h2 { margin: 0 0 4px; font-size: 20px; letter-spacing: 0.5px; color: #fff; }
  .sub { color: var(--muted); font-size: 13px; margin-bottom: 18px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; margin-bottom: 16px; }
  .card-title { font-size: 14px; font-weight: 600; color: var(--accent); margin-bottom: 12px; text-transform: uppercase; letter-spacing: 0.8px; }
  label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 5px; }
  input { width: 100%; background: #0d0d11; border: 1px solid var(--border); color: #fff; padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 14px; outline: none; }
  input:focus { border-color: var(--accent); }
  .row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  button { width: 100%; background: var(--accent); color: #000; border: none; padding: 11px; border-radius: 8px; font-weight: 700; font-size: 14px; cursor: pointer; }
  button:disabled { opacity: 0.5; }
  .btn-del { background: transparent; border: 1px solid var(--danger); color: var(--danger); padding: 5px 10px; width: auto; font-size: 12px; }
  .btn-sec { background: #1e1e26; color: #fff; border: 1px solid var(--border); margin-top: 8px; }
  .acc-item { border-bottom: 1px solid var(--border); padding: 12px 0; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
  .acc-item:last-child { border-bottom: none; padding-bottom: 0; }
  .acc-name { font-size: 14px; font-weight: 600; color: #fff; word-break: break-word; }
  .acc-meta { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .badge { display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 11px; background: rgba(0, 229, 255, 0.12); color: var(--accent); }
  .msg { font-size: 13px; margin-top: 10px; color: #ffd166; }
  .hidden { display: none; }
</style>
</head>
<body>
<div class="wrap">
  <h2>TELEGRAM LIVE CLOCK</h2>
  <div class="sub">Hệ thống treo tên thời gian thực & thời tiết 24/7</div>

  <div class="card">
    <div class="card-title">+ Thêm tài khoản mới</div>
    <div id="step1">
      <div class="row">
        <div>
          <label>Tên hiển thị (Prefix)</label>
          <input id="prefix" placeholder="VD: NQH">
        </div>
        <div>
          <label>Tên máy (Device)</label>
          <input id="device" placeholder="VD: A51">
        </div>
      </div>
      <div class="row">
        <div>
          <label>Tỉnh/TP hiển thị</label>
          <input id="city_label" placeholder="VD: Cao Bang">
        </div>
        <div>
          <label>Tỉnh/TP lấy thời tiết</label>
          <input id="city_query" placeholder="VD: Cao Bang">
        </div>
      </div>
      <label>Số điện thoại Telegram (kèm +84)</label>
      <input id="phone" placeholder="VD: +84912345678">
      <label>Mật khẩu Admin Web</label>
      <input id="admin_pass" type="password" placeholder="Nhập mật khẩu quản trị">
      <button id="btnSend" onclick="sendCode()">Gửi mã OTP Telegram</button>
    </div>

    <div id="step2" class="hidden">
      <label>Mã OTP (5 số gửi về Telegram)</label>
      <input id="otp" placeholder="Nhập mã xác nhận">
      <label>Mật khẩu 2FA (Để trống nếu không bật)</label>
      <input id="password2fa" type="password" placeholder="Mật khẩu xác minh 2 bước">
      <button id="btnVerify" onclick="verifyCode()">Xác nhận & Kích hoạt</button>
      <button class="btn-sec" onclick="resetForm()">Quay lại</button>
    </div>
    <div id="msg" class="msg"></div>
  </div>

  <div class="card">
    <div class="card-title">Danh sách đang treo (<span id="count">0</span>)</div>
    <div id="list">Đang tải...</div>
    <button class="btn-sec" onclick="exportBackup()">Copy dữ liệu Backup (JSON)</button>
  </div>
</div>

<script>
async function loadList() {
  const res = await fetch('/api/accounts');
  const data = await res.json();
  document.getElementById('count').innerText = data.length;
  const list = document.getElementById('list');
  if (!data.length) { list.innerHTML = '<div class="acc-meta">Chưa có tài khoản nào.</div>'; return; }
  list.innerHTML = data.map(a => `
    <div class="acc-item">
      <div>
        <div class="acc-name">${a.current_name || a.prefix}</div>
        <div class="acc-meta"><span class="badge">${a.status || 'Đang chạy'}</span> • ${a.phone || 'Session gốc'}</div>
      </div>
      ${a.id !== 'legacy_main' ? `<button class="btn-del" onclick="delAcc('${a.id}')">Xóa</button>` : ''}
    </div>
  `).join('');
}

async function sendCode() {
  const btn = document.getElementById('btnSend');
  const msg = document.getElementById('msg');
  btn.disabled = true; msg.innerText = 'Đang gửi yêu cầu tới Telegram...';
  const payload = {
    prefix: document.getElementById('prefix').value.trim(),
    device: document.getElementById('device').value.trim(),
    city_label: document.getElementById('city_label').value.trim(),
    city_query: document.getElementById('city_query').value.trim() || document.getElementById('city_label').value.trim(),
    phone: document.getElementById('phone').value.trim(),
    admin_pass: document.getElementById('admin_pass').value
  };
  const res = await fetch('/api/send_code', { method: 'POST', body: JSON.stringify(payload) });
  const data = await res.json();
  btn.disabled = false;
  if (data.ok) {
    msg.innerText = 'Đã gửi mã OTP! Vui lòng kiểm tra tin nhắn Telegram.';
    document.getElementById('step1').classList.add('hidden');
    document.getElementById('step2').classList.remove('hidden');
  } else {
    msg.innerText = 'Lỗi: ' + data.error;
  }
}

async function verifyCode() {
  const btn = document.getElementById('btnVerify');
  const msg = document.getElementById('msg');
  btn.disabled = true; msg.innerText = 'Đang xác thực...';
  const payload = {
    phone: document.getElementById('phone').value.trim(),
    code: document.getElementById('otp').value.trim(),
    password: document.getElementById('password2fa').value
  };
  const res = await fetch('/api/verify_code', { method: 'POST', body: JSON.stringify(payload) });
  const data = await res.json();
  btn.disabled = false;
  if (data.ok) {
    msg.innerText = 'Thành công! Tài khoản đã bắt đầu chạy đồng hồ.';
    resetForm();
    loadList();
  } else {
    msg.innerText = 'Lỗi: ' + data.error;
  }
}

async function delAcc(id) {
  const pass = prompt('Nhập mật khẩu Admin Web để xóa tài khoản này:');
  if (!pass) return;
  const res = await fetch('/api/delete', { method: 'POST', body: JSON.stringify({ id, admin_pass: pass }) });
  const data = await res.json();
  if (data.ok) loadList(); else alert(data.error);
}

async function exportBackup() {
  const pass = prompt('Nhập mật khẩu Admin Web để lấy dữ liệu backup:');
  if (!pass) return;
  const res = await fetch('/api/backup?admin_pass=' + encodeURIComponent(pass));
  const data = await res.json();
  if (data.ok) {
    await navigator.clipboard.writeText(JSON.stringify(data.accounts));
    alert('Đã copy toàn bộ dữ liệu tài khoản vào bộ nhớ tạm!');
  } else {
    alert(data.error);
  }
}

function resetForm() {
  document.getElementById('step1').classList.remove('hidden');
  document.getElementById('step2').classList.add('hidden');
  document.getElementById('otp').value = '';
  document.getElementById('password2fa').value = '';
}

loadList();
setInterval(loadList, 15000);
</script>
</body>
</html>
"""

# Luu danh sach quan ly trong bo nho
legacy_account = {
    "id": "legacy_main",
    "prefix": "NQH",
    "device": "A51",
    "city_label": "Cao Bang",
    "city_query": "Cao Bang",
    "phone": "Nick chính (only_rename.session)",
    "status": "Đang khởi động...",
    "current_name": "NQH | Cao Bang | A51",
}
accounts_store = []


async def handle_index(request):
    return web.Response(text=HTML_PAGE, content_type="text/html")


async def handle_accounts(request):
    result = []
    if os.path.exists("only_rename.session"):
        result.append({
            "id": legacy_account["id"],
            "prefix": legacy_account["prefix"],
            "phone": legacy_account["phone"],
            "status": legacy_account.get("status"),
            "current_name": legacy_account.get("current_name"),
        })
    for acc in accounts_store:
        result.append({
            "id": acc["id"],
            "prefix": acc["prefix"],
            "phone": acc["phone"][:4] + "****" + acc["phone"][-3:],
            "status": acc.get("status", "Đang chạy"),
            "current_name": acc.get("current_name", acc["prefix"]),
        })
    return web.json_response(result)


async def handle_send_code(request):
    data = await request.json()
    if data.get("admin_pass") != ADMIN_PASS:
        return web.json_response({"ok": False, "error": "Sai mật khẩu Admin!"})

    phone = data.get("phone", "").strip()
    if not phone.startswith("+"):
        return web.json_response({"ok": False, "error": "SĐT phải bắt đầu bằng +84..."})

    try:
        client = TelegramClient(StringSession(), API_ID, API_HASH)
        await client.connect()
        sent = await client.send_code_request(phone)
        pending_logins[phone] = {
            "client": client,
            "phone_code_hash": sent.phone_code_hash,
            "prefix": data.get("prefix") or "User",
            "device": data.get("device") or "Phone",
            "city_label": data.get("city_label") or "VN",
            "city_query": data.get("city_query") or "Hanoi",
        }
        return web.json_response({"ok": True})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)})


async def handle_verify_code(request):
    data = await request.json()
    phone = data.get("phone", "").strip()
    code = data.get("code", "").strip()
    password = data.get("password", "")

    info = pending_logins.get(phone)
    if not info:
        return web.json_response({"ok": False, "error": "Phiên OTP hết hạn, hãy gửi lại mã!"})

    client = info["client"]
    try:
        try:
            await client.sign_in(phone=phone, code=code, phone_code_hash=info["phone_code_hash"])
        except SessionPasswordNeededError:
            if not password:
                return web.json_response({"ok": False, "error": "Tài khoản có bật 2FA, vui lòng nhập mật khẩu 2FA!"})
            await client.sign_in(password=password)

        session_str = client.session.save()
        await client.disconnect()
        del pending_logins[phone]

        acc_id = str(int(datetime.now().timestamp()))
        new_acc = {
            "id": acc_id,
            "phone": phone,
            "prefix": info["prefix"],
            "device": info["device"],
            "city_label": info["city_label"],
            "city_query": info["city_query"],
            "session": session_str,
            "status": "Đang khởi động...",
        }
        accounts_store.append(new_acc)
        save_accounts(accounts_store)
        start_account_task(acc_id, new_acc, is_legacy_file=False)

        return web.json_response({"ok": True})
    except (PhoneCodeInvalidError, PhoneCodeExpiredError):
        return web.json_response({"ok": False, "error": "Mã OTP không đúng hoặc đã hết hạn!"})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)})


async def handle_delete(request):
    data = await request.json()
    if data.get("admin_pass") != ADMIN_PASS:
        return web.json_response({"ok": False, "error": "Sai mật khẩu Admin!"})

    acc_id = data.get("id")
    global accounts_store
    accounts_store = [a for a in accounts_store if a["id"] != acc_id]
    save_accounts(accounts_store)

    if acc_id in active_tasks:
        active_tasks[acc_id].cancel()
        del active_tasks[acc_id]

    return web.json_response({"ok": True})


async def handle_backup(request):
    if request.query.get("admin_pass") != ADMIN_PASS:
        return web.json_response({"ok": False, "error": "Sai mật khẩu Admin!"})
    return web.json_response({"ok": True, "accounts": accounts_store})


async def on_startup(app):
    global accounts_store
    # 1. Khoi dong nick chinh tu file only_rename.session co san
    if os.path.exists("only_rename.session"):
        start_account_task("legacy_main", legacy_account, is_legacy_file=True)

    # 2. Khoi dong cac tai khoan ban be da luu
    accounts_store = load_accounts()
    for acc in accounts_store:
        start_account_task(acc["id"], acc, is_legacy_file=False)


def main():
    app = web.Application()
    app.on_startup.append(on_startup)
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/accounts", handle_accounts)
    app.router.add_post("/api/send_code", handle_send_code)
    app.router.add_post("/api/verify_code", handle_verify_code)
    app.router.add_post("/api/delete", handle_delete)
    app.router.add_get("/api/backup", handle_backup)

    port = int(os.environ.get("PORT", 8000))
    print(f"Khoi dong Web Dashboard & Clock Manager tai port {port}", flush=True)
    web.run_app(app, host="0.0.0.0", port=port, print=None)


if __name__ == "__main__":
    main()
