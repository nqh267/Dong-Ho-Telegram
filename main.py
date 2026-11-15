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

client = TelegramClient("only_rename", API_ID, API_HASH)
tz = ZoneInfo("Asia/Ho_Chi_Minh")

PREFIX = "NQH"
DEVICE = "A51"
CITY = "Cao Bang"

temperature = None
last_weather_update = 0
last_name = ""


# Web server ao de giu Koyeb / Render song 24/7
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
                except Exception as error:
                    print("Loi lay thoi tiet:", error)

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
                    print("Da cap nhat:", new_name)

        except FloodWaitError as e:
            print(f"Dinh FloodWait, nghi {e.seconds}s...")
            await asyncio.sleep(e.seconds + 2)
        except Exception as error:
            print("Loi:", error)

        await asyncio.sleep(5)


async def main():
    await client.connect()
    if not await client.is_user_authorized():
        print("Loi: File session chua dang nhap!")
        return
    print("Telegram rename da khoi dong 24/7!")
    await rename_loop()


if __name__ == "__main__":
    threading.Thread(target=run_dummy_server, daemon=True).start()
    with client:
        client.loop.run_until_complete(main())
