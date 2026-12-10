import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import asyncio
import sys
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.environ.get("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
async def run_script(script_name: str):
    while True:
        proc = await asyncio.create_subprocess_exec(sys.executable, script_name)
        code = await proc.wait()
        print(f"[{script_name}] завершився з кодом {code}, перезапуск через 3 сек...")
        await asyncio.sleep(3)


async def main():
    await asyncio.gather(
        run_script("control_bot.py"),
        run_script("poster_userbot.py"),
    )


if __name__ == "__main__":
    start_health_server()
    asyncio.run(main())