import asyncio
import json
import os
import sys
import threading
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

from telethon import TelegramClient, functions
from telethon.errors import FloodWaitError

# Ep Python day log ra Render ngay lap tuc, khong giu trong bo dem
sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

API_ID = 30151709
API_HASH = "07a6ed32edba42b8fc9015c2386cc03f"

tz = ZoneInfo("Asia/Ho_Chi_Minh")

PREFIX = "NQH"
DEVICE = "A51"
CITY = "Cao Bang"

temperature = None
last_weather_update = 0
last_name = ""


class PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        pass


def run_dummy_server():
    port = int(os.environ.get("PORT", 8000))
    server = HTTPServer(("0.0.0.0", port), PingHandler)
    print(f"Web server ao dang chay o port {port}", flush=True)
    server.serve_forever()


def get_temperature():
    try:
        url1 = "https://wttr.in/Cao+Bang?format=j1"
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


async def rename_loop(client):
    global temperature, last_weather_update, last_name
    weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    while True:
        try:
            now = datetime.now(tz)
            timestamp = now.timestamp()

            # Cap nhat nhiet do moi 15 phut (900s)
            if temperature is None or timestamp - last_weather_update >= 900:
                last_weather_update = timestamp
                try:
                    temperature = await asyncio.to_thread(get_temperature)
                    print(f"Nhiet do {CITY}: {temperature}°", flush=True)
                except Exception as error:
                    print("Loi lay thoi tiet:", error, flush=True)

            day = weekdays[now.weekday()]
            weather_text = f"{CITY} {temperature}°" if temperature is not None else CITY
            new_name = (
                f"{PREFIX} | "
                f"{day}, {now.strftime('%d/%m')} - "
                f"{now.strftime('%H:%M')} - "
                f"{weather_text} | "
                f"{DEVICE}"
            )

            if new_name != last_name:
                # Gioi han 15s: neu mang treo se tu ngat va ket noi lai thay vi ket log
                await asyncio.wait_for(
                    client(functions.account.UpdateProfileRequest(first_name=new_name)),
                    timeout=15
                )
                last_name = new_name
                print("Da cap nhat:", new_name, flush=True)

        except asyncio.TimeoutError:
            print("Ket noi Telegram bi treo (Timeout), dang ket noi lai...", flush=True)
            try:
                await client.disconnect()
                await client.connect()
            except Exception as reconnect_err:
                print("Loi ket noi lai:", reconnect_err, flush=True)
        except FloodWaitError as e:
            print(f"Dinh FloodWait, nghi {e.seconds}s...", flush=True)
            await asyncio.sleep(e.seconds + 2)
        except Exception as error:
            print("Loi:", error, flush=True)

        # Ngu chuan toi giay thu 00 cua phut tiep theo
        now_after = datetime.now(tz)
        sleep_seconds = max(1.0, 60 - now_after.second + 0.2)
        await asyncio.sleep(sleep_seconds)


async def main():
    if not os.path.exists("only_rename.session"):
        print("LOI: Khong tim thay file only_rename.session!", flush=True)
        return

    # Khoi tao client ben trong event loop de tranh deadlock
    client = TelegramClient("only_rename", API_ID, API_HASH)
    print("Dang ket noi toi Telegram...", flush=True)
    await client.connect()

    if not await client.is_user_authorized():
        print("LOI: Session da het han hoac bi thu hoi!", flush=True)
        return

    print("Telegram rename da khoi dong 24/7!", flush=True)
    await rename_loop(client)


if __name__ == "__main__":
    threading.Thread(target=run_dummy_server, daemon=True).start()
    asyncio.run(main())
