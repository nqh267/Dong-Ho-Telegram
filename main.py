import asyncio
import json
import os
import threading
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

from telethon import TelegramClient, functions
from telethon.errors import FloodWaitError

API_ID = 30151709
API_HASH = "07a6ed32edba42b8fc9015c2386cc03f"

# Kiem tra xem file session co ton tai khong
if not os.path.exists("only_rename.session"):
    print("LOI NGHIEM TRONG: Khong tim thay file only_rename.session tren GitHub!", flush=True)

client = TelegramClient("only_rename", API_ID, API_HASH)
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
    url = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=22.4820&longitude=106.4180"
        "&current=temperature_2m"
        "&timezone=Asia%2FHo_Chi_Minh"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return round(data["current"]["temperature_2m"])


async def rename_loop():
    global temperature, last_weather_update, last_name
    weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    while True:
        try:
            now = datetime.now(tz)
            timestamp = now.timestamp()

            if temperature is None or timestamp - last_weather_update >= 600:
                try:
                    temperature = await asyncio.to_thread(get_temperature)
                    last_weather_update = timestamp
                    print(f"Nhiet do {CITY}: {temperature}°", flush=True)
                except Exception as error:
                    print("Loi lay thoi tiet:", error, flush=True)

            if temperature is not None:
                day = weekdays[now.weekday()]
                new_name = (
                    f"{PREFIX} | "
                    f"{day}, {now.strftime('%d/%m')} - "
                    f"{now.strftime('%H:%M')} - "
                    f"{CITY} {temperature}° | "
                    f"{DEVICE}"
                )

                if new_name != last_name:
                    await client(
                        functions.account.UpdateProfileRequest(
                            first_name=new_name
                        )
                    )
                    last_name = new_name
                    print("Da cap nhat:", new_name, flush=True)

        except FloodWaitError as e:
            print(f"Dinh FloodWait, nghi {e.seconds}s...", flush=True)
            await asyncio.sleep(e.seconds + 2)
        except Exception as error:
            print("Loi:", error, flush=True)

        await asyncio.sleep(5)


async def main():
    print("Dang ket noi toi Telegram...", flush=True)
    await client.connect()
    if not await client.is_user_authorized():
        print("LOI: File session chua dang nhap hoac bi Telegram thu hoi!", flush=True)
        return
    print("Telegram rename da khoi dong 24/7!", flush=True)
    await rename_loop()


if __name__ == "__main__":
    threading.Thread(target=run_dummy_server, daemon=True).start()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(main())
