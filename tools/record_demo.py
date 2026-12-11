"""Record the live demo into docs/demo.gif.

Drives the published site in headless Microsoft Edge (no browser download),
captures frames while a question runs, and writes an optimized
GIF. The hosted model is warmed first so the GIF shows answer speed, not a
cold start.

    .venv\\Scripts\\python -m pip install playwright pillow
    .venv\\Scripts\\python tools\\record_demo.py
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import time
import urllib.request
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://symooomzip.github.io/ask-the-warehouse/live.html"
QUESTION = "What was the total sales amount by product category in 2024?"


def warm(endpoint: str, origin: str, copies: int = 2) -> None:
    """Wake the model server; two parallel calls warm two instances for compare mode."""
    def call() -> None:
        body = json.dumps({"messages": [{"role": "user", "content": "SELECT 1"}], "max_tokens": 4}).encode()
        request = urllib.request.Request(f"{endpoint}/v1/chat/completions", data=body, method="POST",
                                         headers={"Content-Type": "application/json", "Origin": origin})
        urllib.request.urlopen(request, timeout=150).read()

    async def both() -> None:
        await asyncio.gather(*(asyncio.to_thread(call) for _ in range(copies)))

    started = time.time()
    asyncio.run(both())
    print(f"model warm after {time.time() - started:.0f} s")


async def record(site: str, width: int, height: int) -> list[tuple[Image.Image, float]]:
    frames: list[tuple[Image.Image, float]] = []
    recording = True

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        await page.add_init_script("localStorage.setItem('atw-theme','daylight')")
        await page.goto(site, wait_until="networkidle")
        await page.wait_for_function("/READY/.test(document.getElementById('connection').textContent)", timeout=180_000)
        await page.add_style_tag(content="html{scroll-behavior:smooth} ::-webkit-scrollbar{display:none}")

        async def capture() -> None:
            while recording:
                shot = await page.screenshot(type="png")
                frames.append((Image.open(io.BytesIO(shot)).convert("RGB"), time.monotonic()))
                await asyncio.sleep(0.06)

        async def scroll_to(selector: str, offset: int = 0, wait: float = 1.0) -> None:
            await page.evaluate(
                "([s, o]) => window.scrollTo({top: document.querySelector(s).getBoundingClientRect().top + scrollY - o, behavior: 'smooth'})",
                [selector, offset])
            await asyncio.sleep(wait)

        async def act() -> None:
            nonlocal recording
            await asyncio.sleep(1.6)                                   # hero and conveyor
            await scroll_to("#playground", 150, 1.2)
            await page.fill("#question", "")
            await page.type("#question", QUESTION, delay=28)
            await asyncio.sleep(0.5)
            await page.click("#run")
            await asyncio.sleep(0.6)
            await scroll_to("#outputs", 16, 0.4)
            await page.wait_for_function(
                "/EXECUTED|STOPPED/.test(document.querySelector('.run-card [data-part=badge]')?.textContent || '')",
                timeout=120_000)
            await asyncio.sleep(3.2)                                   # SQL beside its chart and table
            await scroll_to("#know", 8, 2.6)                           # dashboard
            recording = False

        await asyncio.gather(capture(), act())
        await browser.close()
    return frames


def to_gif(frames: list[tuple[Image.Image, float]], out: Path, width: int, fps: int) -> None:
    # Resample to a steady frame rate, merge identical frames, shrink, and quantize.
    start, end = frames[0][1], frames[-1][1]
    step = 1 / fps
    picked, t, i = [], start, 0
    while t <= end:
        while i + 1 < len(frames) and frames[i + 1][1] <= t:
            i += 1
        picked.append(frames[i][0])
        t += step
    height = round(picked[0].height * width / picked[0].width)
    small = [f.resize((width, height), Image.LANCZOS) for f in picked]
    images, durations = [], []
    for frame in small:
        if images and frame.tobytes() == images[-1].tobytes():
            durations[-1] = min(durations[-1] + int(step * 1000), 3200)  # cap long idle waits
        else:
            images.append(frame)
            durations.append(int(step * 1000))
    durations[-1] += 1500                                              # pause on the last frame
    palette = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in images]
    out.parent.mkdir(parents=True, exist_ok=True)
    palette[0].save(out, save_all=True, append_images=palette[1:], duration=durations, loop=0, optimize=True, disposal=1)
    print(f"wrote {out} · {len(images)} frames · {out.stat().st_size / 1e6:.1f} MB")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", default=SITE)
    parser.add_argument("--endpoint", default="https://jhgzkf6sq6xid7lyll6mqvyndq0wothb.lambda-url.eu-north-1.on.aws")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "demo.gif")
    parser.add_argument("--width", type=int, default=880, help="GIF width in pixels")
    parser.add_argument("--fps", type=int, default=8)
    args = parser.parse_args()
    warm(args.endpoint, "https://symooomzip.github.io", copies=1)
    frames = asyncio.run(record(args.site, 1120, 680))
    print(f"captured {len(frames)} frames")
    to_gif(frames, args.out, args.width, args.fps)


if __name__ == "__main__":
    main()
