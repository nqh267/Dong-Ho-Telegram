import asyncio
import base64
import json
import os
import secrets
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

sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

API_ID = 30151709
API_HASH = "07a6ed32edba42b8fc9015c2386cc03f"
ADMIN_PASS = "Huy26072010!"

GITHUB_REPO = "nqh267/Dong-Ho-Telegram"
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

DATA_FILE = "accounts.json"
REF_FILE = "ref_codes.json"
LEGACY_CFG_FILE = "legacy_config.json"
PENDING_FILE = "pending_otps.json"
tz = ZoneInfo("Asia/Ho_Chi_Minh")

weather_cache = {}
pending_logins = {}
active_tasks = {}
ref_codes_store = []
accounts_store = []

legacy_account = {
    "id": "legacy_main",
    "prefix": "NQH",
    "device": "A51",
    "city_label": "Cao Bang",
    "city_query": "Cao Bang",
    "phone": "Nick chính (Admin)",
    "paused": False,
    "status": "Đang khởi động...",
    "current_name": "NQH | Cao Bang | A51",
}


def normalize_phone(phone):
    return "".join(str(phone).split())


def github_sync_push(filename, data):
    if not GITHUB_TOKEN:
        return
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{filename}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "Render-Clock-Sync",
    }
    sha = None
    try:
        req_get = urllib.request.Request(api_url, headers=headers)
        with urllib.request.urlopen(req_get, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
            sha = info.get("sha")
    except Exception:
        pass

    content_b64 = base64.b64encode(
        json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    ).decode("utf-8")

    payload = {
        "message": f"[skip ci] Auto-sync {filename}",
        "content": content_b64,
    }
    if sha:
        payload["sha"] = sha

    try:
        req_put = urllib.request.Request(
            api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={**headers, "Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=15):
            print(f"[GitHub Sync] Da luu {filename} len GitHub!", flush=True)
    except Exception as e:
        print(f"[GitHub Sync] Loi luu {filename}:", e, flush=True)


def load_json_file(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Loi doc {path}:", e, flush=True)
    return default


def save_json_file(path, data, sync_github=True):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    if sync_github:
        asyncio.create_task(asyncio.to_thread(github_sync_push, path, data))


def split_telegram_name(full_name):
    full_name = full_name.strip()
    if len(full_name) <= 64:
        return full_name, ""

    split_idx = full_name.rfind(" ", 0, 64)
    if split_idx == -1:
        return full_name[:64], full_name[64:128]

    first = full_name[:split_idx].strip()
    last = full_name[split_idx + 1:].strip()[:64]
    return first, last


def fetch_weather_sync(city_query):
    try:
        encoded_city = urllib.parse.quote(city_query.strip())
        url1 = f"https://wttr.in/{encoded_city}?format=j1"
        req1 = urllib.request.Request(url1, headers={"User-Agent": "curl/7.68.0"})
        with urllib.request.urlopen(req1, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return round(float(data["current_condition"][0]["temp_C"]))
    except Exception:
        pass

    url2 = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=22.4820&longitude=106.4180"
        "&current=temperature_2m"
        "&timezone=Asia%2FHo_Chi_Minh"
    )
    req2 = urllib.request.Request(url2, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req2, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return round(data["current"]["temperature_2m"])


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
    if is_legacy_file:
        client = TelegramClient("only_rename", API_ID, API_HASH, connection_retries=3)
    else:
        client = TelegramClient(StringSession(acc_data["session"]), API_ID, API_HASH, connection_retries=3)

    last_name_sent = ""

    try:
        await asyncio.wait_for(client.connect(), timeout=15)
        if not await client.is_user_authorized():
            print(f"[{acc_data.get('prefix')}] Session het han hoac bi thu hoi!", flush=True)
            acc_data["status"] = "Session hết hạn"
            return

        acc_data["status"] = "Đang chạy"
        print(f"[{acc_data.get('prefix')}] Da khoi dong dong ho 24/7!", flush=True)
        weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

        while True:
            prefix = acc_data.get("prefix", "User").strip()
            device = acc_data.get("device", "Phone").strip()
            city_label = acc_data.get("city_label", "VN").strip()
            city_query = acc_data.get("city_query", city_label).strip()

            if acc_data.get("paused"):
                acc_data["status"] = "Đang tạm dừng"
                await asyncio.sleep(5)
                continue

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

                if new_name != last_name_sent:
                    first_part, last_part = split_telegram_name(new_name)
                    await asyncio.wait_for(
                        client(
                            functions.account.UpdateProfileRequest(
                                first_name=first_part,
                                last_name=last_part,
                            )
                        ),
                        timeout=15,
                    )
                    last_name_sent = new_name
                    acc_data["current_name"] = new_name
                    acc_data["status"] = "Đang chạy"
                    print(f"[{prefix}] Da cap nhat: {new_name}", flush=True)

            except asyncio.TimeoutError:
                print(f"[{prefix}] Timeout mang, dang ket noi lai...", flush=True)
                await client.disconnect()
                await asyncio.wait_for(client.connect(), timeout=15)
            except FloodWaitError as e:
                acc_data["status"] = f"FloodWait ({e.seconds}s)"
                print(f"[{prefix}] Dinh FloodWait {e.seconds}s", flush=True)
                await asyncio.sleep(e.seconds + 2)
            except Exception as err:
                acc_data["status"] = f"Lỗi: {str(err)[:35]}"
                print(f"[{prefix}] Loi:", err, flush=True)

            now_after = datetime.now(tz)
            sleep_sec = max(1.0, 60 - now_after.second + 0.2)
            await asyncio.sleep(sleep_sec)

    except asyncio.CancelledError:
        print(f"[{acc_data.get('prefix')}] Da dung worker.", flush=True)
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
<title>Telegram Live Clock</title>
<style>
  :root { --bg: #0a0a0c; --card: #131318; --border: #24242e; --text: #e4e4e7; --muted: #8e8e98; --accent: #00e5ff; --danger: #ff4757; --warn: #ffa502; }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { background: var(--bg); color: var(--text); margin: 0; padding: 16px; display: flex; justify-content: center; }
  .wrap { width: 100%; max-width: 560px; }
  h2 { margin: 0 0 4px; font-size: 20px; letter-spacing: 0.5px; color: #fff; }
  .sub { color: var(--muted); font-size: 13px; margin-bottom: 18px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; margin-bottom: 16px; }
  .card-title { font-size: 13px; font-weight: 700; color: var(--accent); margin-bottom: 12px; text-transform: uppercase; letter-spacing: 0.8px; }
  label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 5px; }
  input, select { width: 100%; background: #0d0d11; border: 1px solid var(--border); color: #fff; padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 14px; outline: none; }
  input:focus, select:focus { border-color: var(--accent); }
  input.err-input { border-color: var(--danger) !important; }
  .row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  button { width: 100%; background: var(--accent); color: #000; border: none; padding: 11px; border-radius: 8px; font-weight: 700; font-size: 14px; cursor: pointer; }
  button:disabled { opacity: 0.5; }
  .btn-sm { width: auto; padding: 6px 11px; font-size: 12px; border-radius: 6px; }
  .btn-edit { background: #1e1e28; color: var(--accent); border: 1px solid var(--border); }
  .btn-del { background: transparent; border: 1px solid var(--danger); color: var(--danger); }
  .btn-sec { background: #1e1e26; color: #fff; border: 1px solid var(--border); margin-top: 8px; }
  .acc-item { border-bottom: 1px solid var(--border); padding: 12px 0; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
  .acc-item:last-child { border-bottom: none; padding-bottom: 0; }
  .acc-name { font-size: 14px; font-weight: 600; color: #fff; word-break: break-word; }
  .acc-meta { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .actions { display: flex; gap: 6px; flex-shrink: 0; }
  .badge { display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 11px; background: rgba(0, 229, 255, 0.12); color: var(--accent); }
  .badge.paused { background: rgba(255, 165, 2, 0.15); color: var(--warn); }
  .ref-box { display: flex; gap: 8px; margin-bottom: 10px; }
  .ref-box input { margin-bottom: 0; }
  .ref-box button { width: auto; white-space: nowrap; padding: 0 16px; }
  .msg { font-size: 13px; margin-top: 10px; color: #ffd166; }
  .hidden { display: none !important; }
  .modal-bg { position: fixed; inset: 0; background: rgba(0,0,0,0.82); display: flex; align-items: center; justify-content: center; padding: 16px; z-index: 99; }
  .modal { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px; width: 100%; max-width: 440px; }
</style>
</head>
<body>
<div class="wrap">
  <h2>TELEGRAM LIVE CLOCK</h2>
  <div class="sub">Hệ thống treo đồng hồ & thời tiết theo khu vực 24/7</div>

  <div class="card">
    <div class="card-title">Tài khoản đang hoạt động (<span id="count">0</span>)</div>
    <div id="list">Đang tải...</div>
  </div>

  <div class="card">
    <div class="card-title">+ Kích hoạt tài khoản</div>
    <div id="step1">
      <div class="row">
        <div>
          <label>Tên hiển thị (Prefix)</label>
          <input id="prefix" placeholder="VD: NQH" oninput="saveDraft()">
        </div>
        <div>
          <label>Tên máy (Device)</label>
          <input id="device" placeholder="VD: A51" oninput="saveDraft()">
        </div>
      </div>

      <label>Khu vực đo nhiệt độ</label>
      <select id="city_select" onchange="toggleCustomCity('city_select', 'custom_city_box'); saveDraft();">
        <option value="Cao Bang|Cao Bang">Cao Bằng</option>
        <option value="Ha Noi|Hanoi">Hà Nội</option>
        <option value="TPHCM|Ho Chi Minh">TP. Hồ Chí Minh</option>
        <option value="Hai Phong|Hai Phong">Hải Phòng</option>
        <option value="Da Nang|Da Nang">Đà Nẵng</option>
        <option value="Can Tho|Can Tho">Cần Thơ</option>
        <option value="Bac Kan|Bac Kan">Bắc Kạn</option>
        <option value="Lang Son|Lang Son">Lạng Sơn</option>
        <option value="Thai Nguyen|Thai Nguyen">Thái Nguyên</option>
        <option value="Ha Giang|Ha Giang">Hà Giang</option>
        <option value="Tuyen Quang|Tuyen Quang">Tuyên Quang</option>
        <option value="Lao Cai|Lao Cai">Lào Cai</option>
        <option value="Quang Ninh|Ha Long">Quảng Ninh</option>
        <option value="Bac Ninh|Bac Ninh">Bắc Ninh</option>
        <option value="Bac Giang|Bac Giang">Bắc Giang</option>
        <option value="Hai Duong|Hai Duong">Hải Dương</option>
        <option value="Nam Dinh|Nam Dinh">Nam Định</option>
        <option value="Thanh Hoa|Thanh Hoa">Thanh Hóa</option>
        <option value="Nghe An|Vinh">Nghệ An</option>
        <option value="Hue|Hue">Thừa Thiên Huế</option>
        <option value="Nha Trang|Nha Trang">Khánh Hòa (Nha Trang)</option>
        <option value="Da Lat|Da Lat">Lâm Đồng (Đà Lạt)</option>
        <option value="Binh Duong|Thu Dau Mot">Bình Dương</option>
        <option value="Dong Nai|Bien Hoa">Đồng Nai</option>
        <option value="CUSTOM">-- Khu vực khác (Tự nhập) --</option>
      </select>

      <div id="custom_city_box" class="row hidden">
        <div>
          <label>Tên hiển thị trên Telegram</label>
          <input id="custom_label" placeholder="VD: Son La" oninput="saveDraft()">
        </div>
        <div>
          <label>Tên tỉnh (không dấu)</label>
          <input id="custom_query" placeholder="VD: Son La" oninput="saveDraft()">
        </div>
      </div>

      <div class="row">
        <div>
          <label>Số điện thoại Telegram (+84)</label>
          <input id="phone" placeholder="VD: +84912345678" oninput="saveDraft()">
        </div>
        <div>
          <label>Key / Mã mời (Dùng để quản lý)</label>
          <input id="ref_code" placeholder="Nhập Key được cấp" oninput="clearKeyErr(); saveDraft();">
        </div>
      </div>

      <button id="btnSend" onclick="sendCode()">Gửi mã OTP Telegram</button>
    </div>

    <div id="step2" class="hidden">
      <label>Mã OTP (5 số gửi về Telegram)</label>
      <input id="otp" placeholder="Nhập mã xác nhận">
      <label>Mật khẩu 2FA (Để trống nếu không bật)</label>
      <input id="password2fa" type="password" placeholder="Mật khẩu xác minh 2 bước">
      <button id="btnVerify" onclick="verifyCode()">Xác nhận & Kích hoạt</button>
      <button class="btn-sec" onclick="backToStep1()">Quay lại (Giữ nguyên thông tin)</button>
    </div>
    <div id="msg" class="msg"></div>
  </div>

  <div class="card">
    <div class="card-title">Quản trị viên (Admin)</div>
    <div class="ref-box">
      <input id="admin_pass" type="password" placeholder="Nhập Pass gốc để tạo Key">
      <button onclick="createRef()">Tạo & Copy Key</button>
    </div>
    <button class="btn-sec" onclick="exportBackup()">Copy toàn bộ dữ liệu JSON</button>
  </div>
</div>

<div id="editModal" class="modal-bg hidden">
  <div class="modal">
    <div class="card-title">Chỉnh sửa cấu hình tài khoản</div>
    <input type="hidden" id="edit_id">
    <div class="row">
      <div>
        <label>Tên hiển thị (Prefix)</label>
        <input id="edit_prefix">
      </div>
      <div>
        <label>Tên máy (Device)</label>
        <input id="edit_device">
      </div>
    </div>

    <label>Khu vực đo nhiệt độ</label>
    <select id="edit_city_select" onchange="toggleCustomCity('edit_city_select', 'edit_custom_box')">
      <option value="Cao Bang|Cao Bang">Cao Bằng</option>
      <option value="Ha Noi|Hanoi">Hà Nội</option>
      <option value="TPHCM|Ho Chi Minh">TP. Hồ Chí Minh</option>
      <option value="Hai Phong|Hai Phong">Hải Phòng</option>
      <option value="Da Nang|Da Nang">Đà Nẵng</option>
      <option value="Can Tho|Can Tho">Cần Thơ</option>
      <option value="Bac Kan|Bac Kan">Bắc Kạn</option>
      <option value="Lang Son|Lang Son">Lạng Sơn</option>
      <option value="Thai Nguyen|Thai Nguyen">Thái Nguyên</option>
      <option value="Ha Giang|Ha Giang">Hà Giang</option>
      <option value="Tuyen Quang|Tuyen Quang">Tuyên Quang</option>
      <option value="Lao Cai|Lao Cai">Lào Cai</option>
      <option value="Quang Ninh|Ha Long">Quảng Ninh</option>
      <option value="Bac Ninh|Bac Ninh">Bắc Ninh</option>
      <option value="Bac Giang|Bac Giang">Bắc Giang</option>
      <option value="Hai Duong|Hai Duong">Hải Dương</option>
      <option value="Nam Dinh|Nam Dinh">Nam Định</option>
      <option value="Thanh Hoa|Thanh Hoa">Thanh Hóa</option>
      <option value="Nghe An|Vinh">Nghệ An</option>
      <option value="Hue|Hue">Thừa Thiên Huế</option>
      <option value="Nha Trang|Nha Trang">Khánh Hòa (Nha Trang)</option>
      <option value="Da Lat|Da Lat">Lâm Đồng (Đà Lạt)</option>
      <option value="Binh Duong|Thu Dau Mot">Bình Dương</option>
      <option value="Dong Nai|Bien Hoa">Đồng Nai</option>
      <option value="CUSTOM">-- Khu vực khác (Tự nhập) --</option>
    </select>

    <div id="edit_custom_box" class="row hidden">
      <div>
        <label>Tên hiển thị</label>
        <input id="edit_custom_label">
      </div>
      <div>
        <label>Tên tỉnh (không dấu)</label>
        <input id="edit_custom_query">
      </div>
    </div>

    <label>Trạng thái hoạt động</label>
    <select id="edit_paused">
      <option value="false">Đang chạy (Bật đồng hồ)</option>
      <option value="true">Tạm dừng (Giữ nguyên tên hiện tại)</option>
    </select>

    <label>Key của bạn (hoặc Pass gốc Admin)</label>
    <input id="edit_pass" type="password" placeholder="Nhập Key đã dùng để kích hoạt">

    <div class="row">
      <button class="btn-sec" style="margin-top:0" onclick="closeEdit()">Hủy</button>
      <button onclick="saveEdit()">Lưu thay đổi</button>
    </div>
  </div>
</div>

<script>
let cachedAccounts = [];
let otpTokenData = null;
const DRAFT_KEY = 'tg_clock_draft_v2';

function saveDraft() {
  const draft = {
    prefix: document.getElementById('prefix').value,
    device: document.getElementById('device').value,
    city_select: document.getElementById('city_select').value,
    custom_label: document.getElementById('custom_label').value,
    custom_query: document.getElementById('custom_query').value,
    phone: document.getElementById('phone').value,
    ref_code: document.getElementById('ref_code').value
  };
  localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
}

function loadDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (!raw) return;
    const d = JSON.parse(raw);
    if (d.prefix) document.getElementById('prefix').value = d.prefix;
    if (d.device) document.getElementById('device').value = d.device;
    if (d.city_select) document.getElementById('city_select').value = d.city_select;
    if (d.custom_label) document.getElementById('custom_label').value = d.custom_label;
    if (d.custom_query) document.getElementById('custom_query').value = d.custom_query;
    if (d.phone) document.getElementById('phone').value = d.phone;
    if (d.ref_code) document.getElementById('ref_code').value = d.ref_code;
    toggleCustomCity('city_select', 'custom_city_box');
  } catch (e) {}
}

function clearKeyErr() {
  document.getElementById('ref_code').classList.remove('err-input');
}

function toggleCustomCity(selectId, boxId) {
  const val = document.getElementById(selectId).value;
  const box = document.getElementById(boxId);
  if (val === 'CUSTOM') box.classList.remove('hidden');
  else box.classList.add('hidden');
}

async function loadData() {
  try {
    const res = await fetch('/api/state');
    const data = await res.json();
    cachedAccounts = data.accounts;

    document.getElementById('count').innerText = data.accounts.length;
    const list = document.getElementById('list');
    if (!data.accounts.length) {
      list.innerHTML = '<div class="acc-meta">Chưa có tài khoản nào.</div>';
    } else {
      list.innerHTML = data.accounts.map(a => `
        <div class="acc-item">
          <div>
            <div class="acc-name">${a.current_name || a.prefix}</div>
            <div class="acc-meta">
              <span class="badge ${a.paused ? 'paused' : ''}">${a.status || 'Đang chạy'}</span> • ${a.phone || 'Admin'}
            </div>
          </div>
          <div class="actions">
            <button class="btn-sm btn-edit" onclick="openEdit('${a.id}')">Sửa</button>
            ${a.id !== 'legacy_main' ? `<button class="btn-sm btn-del" onclick="delAcc('${a.id}')">Xóa</button>` : ''}
          </div>
        </div>
      `).join('');
    }
  } catch (e) {}
}

function openEdit(id) {
  const acc = cachedAccounts.find(x => x.id === id);
  if (!acc) return;
  document.getElementById('edit_id').value = acc.id;
  document.getElementById('edit_prefix').value = acc.prefix;
  document.getElementById('edit_device').value = acc.device;
  document.getElementById('edit_paused').value = acc.paused ? 'true' : 'false';
  document.getElementById('edit_pass').value = document.getElementById('admin_pass').value || document.getElementById('ref_code').value || '';

  const sel = document.getElementById('edit_city_select');
  const targetVal = `${acc.city_label}|${acc.city_query}`;
  let matched = false;
  for (let opt of sel.options) {
    if (opt.value === targetVal) { sel.value = targetVal; matched = true; break; }
  }
  if (!matched) {
    sel.value = 'CUSTOM';
    document.getElementById('edit_custom_label').value = acc.city_label;
    document.getElementById('edit_custom_query').value = acc.city_query;
  }
  toggleCustomCity('edit_city_select', 'edit_custom_box');
  document.getElementById('editModal').classList.remove('hidden');
}

function closeEdit() {
  document.getElementById('editModal').classList.add('hidden');
}

async function saveEdit() {
  const id = document.getElementById('edit_id').value;
  const cityVal = document.getElementById('edit_city_select').value;
  let city_label = '', city_query = '';
  if (cityVal === 'CUSTOM') {
    city_label = document.getElementById('edit_custom_label').value.trim();
    city_query = document.getElementById('edit_custom_query').value.trim() || city_label;
  } else {
    const parts = cityVal.split('|');
    city_label = parts[0];
    city_query = parts[1];
  }

  const payload = {
    id: id,
    prefix: document.getElementById('edit_prefix').value.trim(),
    device: document.getElementById('edit_device').value.trim(),
    city_label: city_label,
    city_query: city_query,
    paused: document.getElementById('edit_paused').value === 'true',
    password: document.getElementById('edit_pass').value
  };

  const res = await fetch('/api/update_account', { method: 'POST', body: JSON.stringify(payload) });
  const data = await res.json();
  if (data.ok) {
    closeEdit();
    loadData();
    alert('Đã cập nhật cấu hình! Tên mới sẽ đổi trong vòng 1 phút.');
  } else {
    alert('Lỗi: ' + data.error);
  }
}

async function createRef() {
  const pass = document.getElementById('admin_pass').value;
  if (!pass) return alert('Vui lòng nhập Pass gốc!');
  const res = await fetch('/api/create_ref', { method: 'POST', body: JSON.stringify({ admin_pass: pass }) });
  const data = await res.json();
  if (data.ok) {
    await copyText(data.code);
  } else {
    alert(data.error);
  }
}

async function copyText(txt) {
  try {
    await navigator.clipboard.writeText(txt);
    alert('Đã copy: ' + txt);
  } catch (e) {
    prompt('Copy nội dung của bạn:', txt);
  }
}

async function sendCode() {
  const btn = document.getElementById('btnSend');
  const msg = document.getElementById('msg');
  saveDraft();

  const cityVal = document.getElementById('city_select').value;
  let city_label = '', city_query = '';
  if (cityVal === 'CUSTOM') {
    city_label = document.getElementById('custom_label').value.trim();
    city_query = document.getElementById('custom_query').value.trim() || city_label;
  } else {
    const parts = cityVal.split('|');
    city_label = parts[0];
    city_query = parts[1];
  }

  btn.disabled = true; msg.innerText = 'Đang gửi mã OTP...';
  const payload = {
    prefix: document.getElementById('prefix').value.trim(),
    device: document.getElementById('device').value.trim(),
    city_label: city_label,
    city_query: city_query,
    phone: document.getElementById('phone').value.trim(),
    ref_code: document.getElementById('ref_code').value.trim()
  };

  try {
    const res = await fetch('/api/send_code', { method: 'POST', body: JSON.stringify(payload) });
    const data = await res.json();
    btn.disabled = false;
    if (data.ok) {
      otpTokenData = data.otp_state;
      msg.innerText = 'Đã gửi mã OTP! Kiểm tra tin nhắn Telegram.';
      document.getElementById('step1').classList.add('hidden');
      document.getElementById('step2').classList.remove('hidden');
      document.getElementById('otp').focus();
    } else {
      msg.innerText = 'Lỗi: ' + data.error;
      if (data.error && data.error.toLowerCase().includes('key')) {
        const keyInput = document.getElementById('ref_code');
        keyInput.classList.add('err-input');
        keyInput.focus();
        keyInput.select();
      }
    }
  } catch (e) {
    btn.disabled = false;
    msg.innerText = 'Lỗi kết nối mạng, vui lòng thử lại!';
  }
}

async function verifyCode() {
  const btn = document.getElementById('btnVerify');
  const msg = document.getElementById('msg');
  btn.disabled = true; msg.innerText = 'Đang xác thực...';
  const payload = {
    phone: document.getElementById('phone').value.trim(),
    code: document.getElementById('otp').value.trim(),
    password: document.getElementById('password2fa').value,
    otp_state: otpTokenData
  };
  try {
    const res = await fetch('/api/verify_code', { method: 'POST', body: JSON.stringify(payload) });
    const data = await res.json();
    btn.disabled = false;
    if (data.ok) {
      msg.innerText = 'Thành công! Tài khoản đã bắt đầu treo đồng hồ.';
      backToStep1();
      loadData();
    } else {
      msg.innerText = 'Lỗi: ' + data.error;
    }
  } catch (e) {
    btn.disabled = false;
    msg.innerText = 'Lỗi kết nối mạng, vui lòng bấm Xác nhận lại!';
  }
}

async function delAcc(id) {
  const savedKey = document.getElementById('admin_pass').value || document.getElementById('ref_code').value || '';
  const pass = savedKey || prompt('Nhập Key của bạn hoặc Pass gốc để xóa:');
  if (!pass) return;
  const res = await fetch('/api/delete', { method: 'POST', body: JSON.stringify({ id, password: pass }) });
  const data = await res.json();
  if (data.ok) loadData(); else alert(data.error);
}

async function exportBackup() {
  const pass = document.getElementById('admin_pass').value || prompt('Nhập Pass gốc để lấy backup:');
  if (!pass) return;
  const res = await fetch('/api/backup?admin_pass=' + encodeURIComponent(pass));
  const data = await res.json();
  if (data.ok) {
    await copyText(JSON.stringify({ accounts: data.accounts, ref_codes: data.ref_codes }));
  } else {
    alert(data.error);
  }
}

function backToStep1() {
  document.getElementById('step1').classList.remove('hidden');
  document.getElementById('step2').classList.add('hidden');
  document.getElementById('otp').value = '';
  document.getElementById('password2fa').value = '';
}

loadDraft();
loadData();
setInterval(loadData, 15000);
</script>
</body>
</html>
"""


async def handle_index(request):
    return web.Response(text=HTML_PAGE, content_type="text/html")


async def handle_ping(request):
    return web.Response(text="OK", status=200)


async def handle_state(request):
    result = []
    if os.path.exists("only_rename.session"):
        result.append({
            "id": legacy_account["id"],
            "prefix": legacy_account["prefix"],
            "device": legacy_account["device"],
            "city_label": legacy_account["city_label"],
            "city_query": legacy_account["city_query"],
            "phone": legacy_account["phone"],
            "paused": legacy_account.get("paused", False),
            "status": legacy_account.get("status"),
            "current_name": legacy_account.get("current_name"),
        })
    for acc in accounts_store:
        result.append({
            "id": acc["id"],
            "prefix": acc["prefix"],
            "device": acc["device"],
            "city_label": acc["city_label"],
            "city_query": acc["city_query"],
            "phone": acc["phone"][:4] + "****" + acc["phone"][-3:],
            "paused": acc.get("paused", False),
            "status": acc.get("status", "Đang chạy"),
            "current_name": acc.get("current_name", acc["prefix"]),
        })
    return web.json_response({"accounts": result})


async def handle_create_ref(request):
    data = await request.json()
    if data.get("admin_pass") != ADMIN_PASS:
        return web.json_response({"ok": False, "error": "Sai Pass gốc!"})

    code = "NQH-" + secrets.token_hex(3).upper()
    ref_codes_store.append(code)
    save_json_file(REF_FILE, ref_codes_store)
    return web.json_response({"ok": True, "code": code})


async def handle_send_code(request):
    data = await request.json()
    ref_code = data.get("ref_code", "").strip()

    if ref_code != ADMIN_PASS and ref_code not in ref_codes_store:
        return web.json_response({"ok": False, "error": "Key không hợp lệ hoặc đã dùng! Vui lòng nhập lại Key."})

    phone = normalize_phone(data.get("phone", ""))
    if not phone.startswith("+") or len(phone) < 9:
        return web.json_response({"ok": False, "error": "SĐT phải bắt đầu bằng +84..."})

    old = pending_logins.pop(phone, None)
    if old and old.get("client"):
        try:
            await old["client"].disconnect()
        except Exception:
            pass

    client = TelegramClient(StringSession(), API_ID, API_HASH, connection_retries=2)
    try:
        await asyncio.wait_for(client.connect(), timeout=12)
        sent = await asyncio.wait_for(client.send_code_request(phone), timeout=12)
        temp_session = client.session.save()

        otp_state = {
            "phone": phone,
            "phone_code_hash": sent.phone_code_hash,
            "temp_session": temp_session,
            "prefix": data.get("prefix") or "User",
            "device": data.get("device") or "Phone",
            "city_label": data.get("city_label") or "VN",
            "city_query": data.get("city_query") or "Hanoi",
            "ref_code": ref_code,
        }

        pending_logins[phone] = {**otp_state, "client": client}
        saved_pending = load_json_file(PENDING_FILE, {})
        saved_pending[phone] = otp_state
        save_json_file(PENDING_FILE, saved_pending, sync_github=False)

        return web.json_response({"ok": True, "otp_state": otp_state})
    except asyncio.TimeoutError:
        await client.disconnect()
        return web.json_response({"ok": False, "error": "Kết nối Telegram quá lâu (Timeout), vui lòng bấm lại!"})
    except FloodWaitError as e:
        await client.disconnect()
        return web.json_response({"ok": False, "error": f"Telegram giới hạn gửi mã, vui lòng đợi {e.seconds} giây!"})
    except Exception as e:
        await client.disconnect()
        return web.json_response({"ok": False, "error": str(e)})


async def handle_verify_code(request):
    data = await request.json()
    phone = normalize_phone(data.get("phone", ""))
    code = normalize_phone(data.get("code", ""))
    password = data.get("password", "")

    info = pending_logins.get(phone)
    client = info.get("client") if info else None

    if not info:
        saved_pending = load_json_file(PENDING_FILE, {})
        info = saved_pending.get(phone) or data.get("otp_state")

    if not info or not info.get("phone_code_hash"):
        return web.json_response({"ok": False, "error": "Chưa có yêu cầu gửi mã cho SĐT này, hãy bấm Quay lại và gửi mã!"})

    if not client:
        client = TelegramClient(StringSession(info.get("temp_session", "")), API_ID, API_HASH, connection_retries=2)
        await asyncio.wait_for(client.connect(), timeout=12)

    try:
        try:
            await asyncio.wait_for(
                client.sign_in(phone=phone, code=code, phone_code_hash=info["phone_code_hash"]),
                timeout=12,
            )
        except SessionPasswordNeededError:
            if not password:
                return web.json_response({"ok": False, "error": "Tài khoản có bật 2FA, vui lòng nhập mật khẩu 2FA!"})
            await asyncio.wait_for(client.sign_in(password=password), timeout=12)

        session_str = client.session.save()
        await client.disconnect()
        pending_logins.pop(phone, None)

        saved_pending = load_json_file(PENDING_FILE, {})
        if phone in saved_pending:
            del saved_pending[phone]
            save_json_file(PENDING_FILE, saved_pending, sync_github=False)

        used_ref = info.get("ref_code")
        if used_ref in ref_codes_store:
            ref_codes_store.remove(used_ref)
            save_json_file(REF_FILE, ref_codes_store)

        existing = next((a for a in accounts_store if a["phone"] == phone), None)
        if existing:
            existing.update({
                "prefix": info["prefix"],
                "device": info["device"],
                "city_label": info["city_label"],
                "city_query": info["city_query"],
                "user_pass": used_ref,
                "session": session_str,
                "paused": False,
                "status": "Đang khởi động...",
            })
            acc_id = existing["id"]
            target_acc = existing
        else:
            acc_id = str(int(datetime.now().timestamp()))
            target_acc = {
                "id": acc_id,
                "phone": phone,
                "prefix": info["prefix"],
                "device": info["device"],
                "city_label": info["city_label"],
                "city_query": info["city_query"],
                "user_pass": used_ref,
                "session": session_str,
                "paused": False,
                "status": "Đang khởi động...",
            }
            accounts_store.append(target_acc)

        save_json_file(DATA_FILE, accounts_store)
        start_account_task(acc_id, target_acc, is_legacy_file=False)

        return web.json_response({"ok": True})
    except (PhoneCodeInvalidError, PhoneCodeExpiredError):
        return web.json_response({"ok": False, "error": "Mã OTP 5 số không đúng hoặc đã hết hạn!"})
    except asyncio.TimeoutError:
        return web.json_response({"ok": False, "error": "Xác thực bị Timeout mạng, vui lòng bấm Xác nhận lại!"})
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)})


async def handle_update_account(request):
    data = await request.json()
    acc_id = data.get("id")
    pwd = data.get("password", "")

    if acc_id == "legacy_main":
        if pwd != ADMIN_PASS:
            return web.json_response({"ok": False, "error": "Chỉ Pass gốc Admin mới được sửa nick chính!"})
        legacy_account["prefix"] = data.get("prefix") or legacy_account["prefix"]
        legacy_account["device"] = data.get("device") or legacy_account["device"]
        legacy_account["city_label"] = data.get("city_label") or legacy_account["city_label"]
        legacy_account["city_query"] = data.get("city_query") or legacy_account["city_query"]
        legacy_account["paused"] = bool(data.get("paused", False))
        save_json_file(LEGACY_CFG_FILE, {
            "prefix": legacy_account["prefix"],
            "device": legacy_account["device"],
            "city_label": legacy_account["city_label"],
            "city_query": legacy_account["city_query"],
            "paused": legacy_account["paused"],
        })
        return web.json_response({"ok": True})

    acc = next((a for a in accounts_store if a["id"] == acc_id), None)
    if not acc:
        return web.json_response({"ok": False, "error": "Không tìm thấy tài khoản!"})

    if pwd != ADMIN_PASS and pwd != acc.get("user_pass"):
        return web.json_response({"ok": False, "error": "Sai Key quản lý!"})

    acc["prefix"] = data.get("prefix") or acc["prefix"]
    acc["device"] = data.get("device") or acc["device"]
    acc["city_label"] = data.get("city_label") or acc["city_label"]
    acc["city_query"] = data.get("city_query") or acc["city_query"]
    acc["paused"] = bool(data.get("paused", False))
    save_json_file(DATA_FILE, accounts_store)
    return web.json_response({"ok": True})


async def handle_delete(request):
    data = await request.json()
    acc_id = data.get("id")
    pwd = data.get("password") or data.get("admin_pass", "")

    global accounts_store
    acc = next((a for a in accounts_store if a["id"] == acc_id), None)
    if not acc:
        return web.json_response({"ok": False, "error": "Không tìm thấy tài khoản!"})

    if pwd != ADMIN_PASS and pwd != acc.get("user_pass"):
        return web.json_response({"ok": False, "error": "Sai Key quản lý!"})

    accounts_store = [a for a in accounts_store if a["id"] != acc_id]
    save_json_file(DATA_FILE, accounts_store)

    if acc_id in active_tasks:
        active_tasks[acc_id].cancel()
        del active_tasks[acc_id]

    return web.json_response({"ok": True})


async def handle_backup(request):
    if request.query.get("admin_pass") != ADMIN_PASS:
        return web.json_response({"ok": False, "error": "Sai Pass gốc!"})
    return web.json_response({
        "ok": True,
        "accounts": accounts_store,
        "ref_codes": ref_codes_store,
    })


async def on_startup(app):
    global accounts_store, ref_codes_store
    if os.path.exists("only_rename.session"):
        saved_legacy = load_json_file(LEGACY_CFG_FILE, {})
        legacy_account.update(saved_legacy)
        start_account_task("legacy_main", legacy_account, is_legacy_file=True)

    ref_codes_store = load_json_file(REF_FILE, [])
    accounts_store = load_json_file(DATA_FILE, [])
    for acc in accounts_store:
        start_account_task(acc["id"], acc, is_legacy_file=False)


def main():
    app = web.Application()
    app.on_startup.append(on_startup)
    app.router.add_get("/", handle_index)
    app.router.add_get("/ping", handle_ping)
    app.router.add_get("/api/state", handle_state)
    app.router.add_post("/api/create_ref", handle_create_ref)
    app.router.add_post("/api/send_code", handle_send_code)
    app.router.add_post("/api/verify_code", handle_verify_code)
    app.router.add_post("/api/update_account", handle_update_account)
    app.router.add_post("/api/delete", handle_delete)
    app.router.add_get("/api/backup", handle_backup)

    port = int(os.environ.get("PORT", 8000))
    print(f"Khoi dong Web Dashboard & Clock Manager tai port {port}", flush=True)
    web.run_app(app, host="0.0.0.0", port=port, print=None)


if __name__ == "__main__":
    main()
