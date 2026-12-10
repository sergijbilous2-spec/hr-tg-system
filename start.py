import asyncio
import sys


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
    asyncio.run(main())