"""Mac only. PYTHONPATH=src python scripts/bench-responsiveness.py. Synthetic pixels and AX only."""

import asyncio
from io import BytesIO
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

from freefall.assistant import ocr
from freefall.capture.ring import FrameRing
from freefall.live.conditions import Condition
from freefall.live.resolve import Resolver
from freefall.types import Frame


def fixture():
    image = Image.new("RGB", (1280, 720), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 26)
    for i, label in enumerate(("Applications", "Documents", "Downloads", "Settings", "Music",
                               "Photos", "Library", "Privacy")):
        draw.text((400, 100 + i * 60), label, font=font, fill="black")
    data = BytesIO()
    image.save(data, "JPEG", quality=85)
    return Frame(data.getvalue(), 1280, 720, 0)


async def measure(name, operation, count):
    times = []
    for i in range(-3, count):
        start = perf_counter()
        await operation()
        elapsed = 1000 * (perf_counter() - start)
        if i >= 0:
            times.append(elapsed)
    print(f"{name:<25} n={count} median={median(times):.3f} ms p95={sorted(times)[ceil(count*.95)-1]:.3f} ms")


async def wait_trial(push):
    ring = FrameRing()
    enabled = False

    def change():
        nonlocal enabled
        enabled = True
        if push:
            ring.push(Frame(b"new", 100, 100, .01))

    async def observe():
        return dict(app="Fixture", windows=[[0, 0, 100, 100]],
                    elements=[dict(title="Continue", enabled=enabled)])

    session = SimpleNamespace(ring=ring, ax_snapshot=observe, capabilities={"ax.query"},
                              stopping=False, frames_held=None, guard_tripped=lambda: False)
    asyncio.get_running_loop().call_later(.01, change)
    await Condition("enabled", "continue", 1).verify(SimpleNamespace(elements=None), session)


async def main():
    frame = fixture()
    resolver = Resolver(None, None, lambda: frame)

    async def read():
        result = await asyncio.to_thread(ocr.read_frame, frame)
        if not ocr.plan(result, "click Applications"):
            raise ValueError("fixture text missing")

    async def lookup():
        found = await resolver.find("Applications", wait_s=0)
        if not found or found.via != "ocr":
            raise ValueError("OCR lookup failed")

    ocr.binary()
    await measure("Warm Vision", read, 40)
    await measure("Same frame resolution", lookup, 100)
    print("Cache hits", resolver.stats.get("ocr_cache", 0))
    await measure("Wait without push", lambda: wait_trial(False), 20)
    await measure("Wait with 10 ms push", lambda: wait_trial(True), 20)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        ocr.ROOT = Path(tmp)
        asyncio.run(main())
