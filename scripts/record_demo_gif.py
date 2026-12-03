"""Script to record the demonstration GIF and mobile screenshot of the B2B Lead Qualifier dashboard.

Captures a reproducible sequence of frames using local headless Chrome via CDP
at 1280x720 resolution, with subtitles in Portuguese, and compiles an optimized
looping GIF with a single unified color palette using Image.Quantize.MEDIANCUT,
zero dithering, and programmatic color fidelity verification. The same session then
captures docs/images/dashboard_mobile.png at 390x844 (2x).

The storyboard follows the four-lead agency demo (ADR 0009): run scripts/demo.sh or
scripts/demo.ps1 against an empty demo tenant first, so the dashboard shows exactly those leads.
"""

import asyncio
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import websockets
from PIL import Image, ImageChops

DEMO_KEY = os.environ.get("DEMO_API_KEY", "b2b_live_demo_acme_111111111111111111111111")
BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
OUTPUT_PATH = Path("docs/images/demo.gif")
MOBILE_OUTPUT_PATH = Path("docs/images/dashboard_mobile.png")
CDP_PORT = int(os.environ.get("CDP_PORT", "9222"))
VIEWPORT_WIDTH = 1280
VIEWPORT_HEIGHT = 720
MOBILE_WIDTH = 390
MOBILE_HEIGHT = 844
# Leads created by the demo scripts: tiers A, B and C plus one knockout
EXPECTED_LEADS = 4
MAX_ALLOWED_COLOR_CHANNEL_DIFF = 3

# Exact design system anchor colors from dashboard CSS variables
EXACT_PALETTE_ANCHORS = [
    (241, 243, 246),  # --bg-canvas #f1f3f6
    (255, 255, 255),  # --bg-surface #ffffff
    (31, 78, 120),  # --seg-role #1f4e78
    (42, 117, 126),  # --seg-rev #2a757e
    (74, 101, 114),  # --seg-size #4a6572
    (251, 232, 232),  # --color-disq-bg #fbe8e8
    (141, 29, 29),  # --color-disq #8d1d1d
    (24, 32, 43),  # --text-main #18202b
    (11, 87, 150),  # --color-brand #0b5796
    (8, 66, 115),  # --color-brand-hover #084273
    (13, 94, 63),  # --color-qual #0d5e3f
    (228, 244, 236),  # --color-qual-bg #e4f4ec
    (141, 79, 0),  # --color-notqual #8d4f00
    (255, 244, 229),  # --color-notqual-bg #fff4e5
    (210, 215, 223),  # --border-subtle #d2d7df
    (83, 97, 115),  # --text-muted #536173
]


def find_chrome_binary() -> str:
    """Locate the Chrome executable on Windows, Linux, or macOS."""
    env_path = os.environ.get("CHROME_PATH")
    if env_path and os.path.exists(env_path):
        return env_path

    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium-browser",
        "/usr/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]

    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand

    which_chrome = shutil.which("chrome") or shutil.which("google-chrome")
    if which_chrome:
        return which_chrome

    raise FileNotFoundError(
        "Google Chrome executable not found. Set CHROME_PATH environment variable."
    )


async def cdp_call(
    ws: Any,
    method: str,
    params: dict[str, Any] | None = None,
    msg_id: list[int] | None = None,
) -> dict[str, Any]:
    """Execute a Chrome DevTools Protocol command over WebSocket."""
    if msg_id is None:
        msg_id = [1]
    current_id = msg_id[0]
    msg_id[0] += 1
    req = {"id": current_id, "method": method, "params": params or {}}
    await ws.send(json.dumps(req))
    while True:
        resp = json.loads(await ws.recv())
        if resp.get("id") == current_id:
            raw_result = resp.get("result", {})
            if isinstance(raw_result, dict):
                return raw_result
            return {}


async def capture_frame(ws: Any, msg_id: list[int]) -> Image.Image:
    """Capture the current viewport as a PIL Image in RGB mode."""
    shot_res = await cdp_call(ws, "Page.captureScreenshot", {"format": "png"}, msg_id)
    img_bytes = base64.b64decode(shot_res["data"])
    temp_img = Image.open(io.BytesIO(img_bytes))
    return temp_img.convert("RGB")


async def execute_js(ws: Any, expression: str, msg_id: list[int]) -> Any:
    """Evaluate a JavaScript expression in the browser context."""
    res = await cdp_call(
        ws,
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True},
        msg_id,
    )
    return res.get("result", {}).get("value")


async def record_frames() -> tuple[
    list[Image.Image], list[int], dict[str, Image.Image], dict[str, int]
]:
    """Record frames, durations and reference frames across the five storyboard stages.

    Returns:
        tuple: Frames, per-frame durations in ms, the raw capture of each stage and the index of
        that capture in the frame list, so fidelity checks compare the same frame in the GIF.
    """
    chrome_bin = find_chrome_binary()
    temp_dir = tempfile.mkdtemp(prefix="chrome_gif_")

    proc = subprocess.Popen(
        [
            chrome_bin,
            "--headless=new",
            f"--remote-debugging-port={CDP_PORT}",
            f"--user-data-dir={temp_dir}",
            f"--window-size={VIEWPORT_WIDTH},{VIEWPORT_HEIGHT}",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    frames: list[Image.Image] = []
    durations: list[int] = []
    stage_raw_samples: dict[str, Image.Image] = {}
    stage_frame_indices: dict[str, int] = {}

    async def add_frames(ws: Any, msg_id: list[int], count: int, duration: int) -> None:
        for _ in range(count):
            frames.append(await capture_frame(ws, msg_id))
            durations.append(duration)

    async def mark_stage(ws: Any, msg_id: list[int], stage: str, duration: int) -> None:
        # The stage sample is a frame of the GIF itself, so its index is the one to verify
        raw = await capture_frame(ws, msg_id)
        stage_frame_indices[stage] = len(frames)
        stage_raw_samples[stage] = raw
        frames.append(raw)
        durations.append(duration)

    try:
        # Give Chrome a moment to initialize the CDP endpoint
        await asyncio.sleep(2.0)

        new_tab_url = f"http://127.0.0.1:{CDP_PORT}/json/new?{BASE_URL}/dashboard"
        req = urllib.request.Request(new_tab_url, method="PUT")
        with urllib.request.urlopen(req) as resp:
            tab_data = json.loads(resp.read().decode())

        async with websockets.connect(tab_data["webSocketDebuggerUrl"], max_size=None) as ws:
            msg_id = [1]
            await cdp_call(ws, "Page.enable", {}, msg_id)
            await cdp_call(ws, "Runtime.enable", {}, msg_id)

            await cdp_call(
                ws,
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": VIEWPORT_WIDTH,
                    "height": VIEWPORT_HEIGHT,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                },
                msg_id,
            )

            await asyncio.sleep(1.0)

            # Inject discrete footer caption banner with >= 20px font and proportional height
            init_caption_js = """
            (() => {
                let banner = document.getElementById('demoCaptionBanner');
                if (!banner) {
                    banner = document.createElement('div');
                    banner.id = 'demoCaptionBanner';
                    banner.style.position = 'fixed';
                    banner.style.bottom = '0';
                    banner.style.left = '0';
                    banner.style.right = '0';
                    banner.style.height = '64px';
                    banner.style.backgroundColor = '#ffffff';
                    banner.style.borderTop = '1px solid #d2d7df';
                    banner.style.display = 'flex';
                    banner.style.alignItems = 'center';
                    banner.style.justifyContent = 'center';
                    banner.style.fontFamily = "'IBM Plex Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
                    banner.style.fontSize = '21px';
                    banner.style.fontWeight = '600';
                    banner.style.color = '#1f4e78';
                    banner.style.letterSpacing = '0.01em';
                    banner.style.boxShadow = '0 -2px 10px rgba(0, 0, 0, 0.05)';
                    banner.style.zIndex = '999999';
                    document.body.appendChild(banner);
                    document.body.style.paddingBottom = '72px';
                }
            })()
            """
            await execute_js(ws, init_caption_js, msg_id)

            async def caption(text: str) -> None:
                await execute_js(
                    ws,
                    f"document.getElementById('demoCaptionBanner').textContent = {json.dumps(text)};",
                    msg_id,
                )

            await caption("1. O operador informa uma key com escopo leads:read")
            await asyncio.sleep(0.5)

            print("[Stage A] Initial state without key...")
            await mark_stage(ws, msg_id, "Stage A", 800)
            await execute_js(ws, "document.getElementById('apiKeyInput').focus();", msg_id)
            await asyncio.sleep(0.2)
            await add_frames(ws, msg_id, 2, 800)

            print("[Stage B] Typing password and clicking button...")
            await caption("2. Consulta autenticada à API")
            await execute_js(
                ws, "document.getElementById('apiKeyInput').value = 'b2b_live_demo';", msg_id
            )
            await asyncio.sleep(0.2)
            await add_frames(ws, msg_id, 1, 600)

            await execute_js(
                ws,
                f"document.getElementById('apiKeyInput').value = {json.dumps(DEMO_KEY)};",
                msg_id,
            )
            await asyncio.sleep(0.2)
            await mark_stage(ws, msg_id, "Stage B", 800)

            click_btn_js = """
            (() => {
                const btn = document.getElementById('connectBtn');
                btn.style.transform = 'scale(0.97)';
                btn.style.backgroundColor = '#084273';
            })()
            """
            await execute_js(ws, click_btn_js, msg_id)
            await asyncio.sleep(0.2)
            await add_frames(ws, msg_id, 1, 800)

            trigger_fetch_js = f"""
            (() => {{
                const btn = document.getElementById('connectBtn');
                btn.style.transform = '';
                btn.style.backgroundColor = '';
                fetchLeads({json.dumps(DEMO_KEY)});
            }})()
            """
            await execute_js(ws, trigger_fetch_js, msg_id)
            await wait_for_count(ws, msg_id, "#leadsTableBody tr", EXPECTED_LEADS)

            # Caption changes before the first frame with the table, so text and data stay in sync
            print("[Stage C] Fit and intent bars...")
            await caption("3. Cada lead recebe duas notas: Perfil (encaixe) e Momento (urgência)")
            await asyncio.sleep(0.3)
            await mark_stage(ws, msg_id, "Stage C", 1000)
            await add_frames(ws, msg_id, 2, 1000)

            print("[Stage D] Tier badges...")
            highlight_tiers_js = """
            (() => {
                document.querySelectorAll('#leadsTableBody .decision-badge').forEach(b => {
                    if (!b.classList.contains('disqualified')) {
                        b.style.outline = '2px solid var(--color-brand, #0b5796)';
                        b.style.outlineOffset = '2px';
                    }
                });
            })()
            """
            await caption("4. O quadrante diz o próximo passo: ligar hoje, nutrir ou plano enxuto")
            await execute_js(ws, highlight_tiers_js, msg_id)
            await asyncio.sleep(0.3)
            await mark_stage(ws, msg_id, "Stage D", 1000)
            await add_frames(ws, msg_id, 2, 1000)

            # Strict dashboard palette: background --color-disq-bg, outline --color-disq
            print("[Stage E] Highlight knocked-out lead...")
            highlight_knockout_js = """
            (() => {
                document.querySelectorAll('#leadsTableBody .decision-badge').forEach(b => {
                    b.style.outline = '';
                });
                document.querySelectorAll('#leadsTableBody tr').forEach(r => {
                    r.style.transition = 'none';
                    if (r.querySelector('.decision-badge.disqualified')) {
                        r.style.backgroundColor = 'var(--color-disq-bg, #fbe8e8)';
                        r.style.outline = '2px solid var(--color-disq, #8d1d1d)';
                        r.style.outlineOffset = '-2px';
                    } else {
                        r.style.opacity = '0.55';
                    }
                });
            })()
            """
            await caption("5. Regras eliminatórias encerram a avaliação na hora")
            await execute_js(ws, highlight_knockout_js, msg_id)
            await asyncio.sleep(0.3)
            await mark_stage(ws, msg_id, "Stage E", 1000)
            await add_frames(ws, msg_id, 2, 1000)

            print("[Mobile] Capturing mobile screenshot...")
            await capture_mobile_screenshot(ws, msg_id, MOBILE_OUTPUT_PATH)

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        shutil.rmtree(temp_dir, ignore_errors=True)

    return frames, durations, stage_raw_samples, stage_frame_indices


async def wait_for_count(ws: Any, msg_id: list[int], selector: str, expected: int) -> None:
    """Wait until the page renders at least `expected` elements matching the selector.

    Raises:
        RuntimeError: If the elements do not appear in time, so a partial demo is never recorded.
    """
    count = 0
    for _ in range(50):
        await asyncio.sleep(0.2)
        count = (
            await execute_js(
                ws, f"document.querySelectorAll({json.dumps(selector)}).length", msg_id
            )
            or 0
        )
        if count >= expected:
            return
    raise RuntimeError(
        f"Expected {expected} elements for '{selector}', found {count}. Run the demo script first."
    )


async def capture_mobile_screenshot(ws: Any, msg_id: list[int], output_path: Path) -> None:
    """Capture the dashboard as a phone shows it (390x844 at 2x) after loading the leads."""
    await cdp_call(
        ws,
        "Emulation.setDeviceMetricsOverride",
        {
            "width": MOBILE_WIDTH,
            "height": MOBILE_HEIGHT,
            "deviceScaleFactor": 2,
            "mobile": True,
        },
        msg_id,
    )
    # A fresh load drops the GIF captions and highlights before the screenshot
    await cdp_call(ws, "Page.reload", {"ignoreCache": True}, msg_id)
    await asyncio.sleep(1.5)
    await execute_js(
        ws,
        f"""
        (() => {{
            document.getElementById('apiKeyInput').value = {json.dumps(DEMO_KEY)};
            fetchLeads({json.dumps(DEMO_KEY)});
        }})()
        """,
        msg_id,
    )
    await wait_for_count(ws, msg_id, "#mobileCards .lead-card", EXPECTED_LEADS)
    await asyncio.sleep(0.5)
    shot = await cdp_call(ws, "Page.captureScreenshot", {"format": "png"}, msg_id)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(base64.b64decode(shot["data"]))
    print(f"Mobile screenshot saved: {output_path}")


def build_unified_palette(frames: list[Image.Image]) -> Image.Image:
    """Create a single global palette covering all storyboard stages using Image.Quantize.MEDIANCUT."""
    sample_indices = [0, len(frames) // 2, len(frames) - 1]
    ref_w = VIEWPORT_WIDTH
    ref_h = VIEWPORT_HEIGHT * len(sample_indices)
    palette_canvas = Image.new("RGB", (ref_w, ref_h))

    for idx, frame_idx in enumerate(sample_indices):
        palette_canvas.paste(frames[frame_idx], (0, idx * VIEWPORT_HEIGHT))

    # 1. Base quantization with MEDIANCUT algorithm
    pal_base = palette_canvas.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
    raw_palette = list(pal_base.getpalette() or [])

    palette_colors = [list(raw_palette[i * 3 : i * 3 + 3]) for i in range(256)]

    # 2. Sanitize near-whites into pure white (255, 255, 255)
    for c in palette_colors:
        if c[0] >= 249 and c[1] >= 249 and c[2] >= 249:
            c[0], c[1], c[2] = 255, 255, 255

    # 3. Snap entries in vicinity of background canvas (241, 243, 246)
    for c in palette_colors:
        dist_bg = sum((c[i] - (241 if i == 0 else 243 if i == 1 else 246)) ** 2 for i in range(3))
        if dist_bg <= 36:
            c[0], c[1], c[2] = 241, 243, 246

    # 4. Explicitly anchor core design system colors in closest slots. A slot holds one anchor
    # only: otherwise a later anchor (such as the cream badge background) can take the slot of
    # an earlier one (white) and silently drop it from the palette.
    anchored: set[int] = set()
    for target in EXACT_PALETTE_ANCHORS:
        best_idx = 0
        min_dist = float("inf")
        for idx, col in enumerate(palette_colors):
            if idx in anchored:
                continue
            dist = sum((col[i] - target[i]) ** 2 for i in range(3))
            if dist < min_dist:
                min_dist = dist
                best_idx = idx
        palette_colors[best_idx] = list(target)
        anchored.add(best_idx)

    # 5. Build fresh 'P' image to force Pillow to compile an accurate search tree
    flattened = [val for col in palette_colors for val in col]
    fresh_pal_img = Image.new("P", (1, 1))
    fresh_pal_img.putpalette(flattened)
    return fresh_pal_img


def pin_anchor_colors(
    frame: Image.Image, quantized: Image.Image, palette_base: Image.Image
) -> Image.Image:
    """Force pixels that exactly match a design anchor color onto that anchor's palette entry.

    Pillow's palette lookup is approximate: it truncates each channel to 6 bits and picks the
    entry nearest to that corner, so pure white can map to a near-white such as #f8fafc even
    when white is in the palette. Anchors are the colors the fidelity check guarantees, so they
    are mapped exactly; antialiased pixels keep Pillow's approximation.

    Args:
        frame: Original RGB capture.
        quantized: The same frame quantized to palette_base.
        palette_base: Unified palette image.

    Returns:
        Image.Image: Quantized frame with exact anchor colors.
    """
    palette = palette_base.getpalette() or []
    entries = [tuple(palette[i : i + 3]) for i in range(0, len(palette), 3)]
    pinned = quantized.copy()
    for anchor in EXACT_PALETTE_ANCHORS:
        if anchor not in entries:
            continue
        diff = ImageChops.difference(frame, Image.new("RGB", frame.size, anchor))
        red, green, blue = diff.split()
        distance = ImageChops.add(ImageChops.add(red, green), blue)
        mask = distance.point(lambda value: 255 if value == 0 else 0)
        pinned.paste(entries.index(anchor), mask=mask)
    return pinned


def build_optimized_gif(
    frames: list[Image.Image],
    durations: list[int],
    output_path: Path,
) -> tuple[int, list[int]]:
    """Compile frames into a single-palette looping GIF without dithering.

    Returns:
        tuple[int, list[int]]: File size in bytes, and for each captured frame the index of the
        GIF frame that shows it. Pillow merges identical consecutive frames into one longer
        frame, so captured and stored indices differ.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"Deriving unified color palette from {len(frames)} frames...")
    palette_base = build_unified_palette(frames)

    quantized_frames: list[Image.Image] = []
    frame_map: list[int] = []
    for frame in frames:
        q_frame = pin_anchor_colors(
            frame, frame.quantize(palette=palette_base, dither=Image.Dither.NONE), palette_base
        )
        is_new = (
            not quantized_frames
            or ImageChops.difference(
                q_frame.convert("RGB"), quantized_frames[-1].convert("RGB")
            ).getbbox()
            is not None
        )
        frame_map.append((frame_map[-1] + 1 if frame_map else 0) if is_new else frame_map[-1])
        quantized_frames.append(q_frame)

    quantized_frames[0].save(
        output_path,
        save_all=True,
        append_images=quantized_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )

    size_bytes = output_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    print(f"GIF saved successfully: {output_path} ({size_bytes} bytes / {size_mb:.2f} MB)")
    return size_bytes, frame_map


def locate_color_in_image(
    img: Image.Image,
    target_rgb: tuple[int, int, int],
    tolerance: int = 1,
) -> tuple[int, int] | None:
    """Find coordinates of the first pixel matching target RGB within tolerance."""
    w, h = img.size
    for y in range(h):
        for x in range(w):
            p = img.getpixel((x, y))
            if (
                isinstance(p, tuple)
                and len(p) >= 3
                and all(abs(p[i] - target_rgb[i]) <= tolerance for i in range(3))
            ):
                return (x, y)
    return None


def verify_color_fidelity(
    gif_path: Path,
    stage_samples: dict[str, Image.Image],
    stage_frame_indices: dict[str, int],
    max_allowed_diff: int = MAX_ALLOWED_COLOR_CHANNEL_DIFF,
) -> list[dict[str, Any]]:
    """Verify color fidelity between raw captured PNGs and the compiled GIF.

    Compares key color points across all storyboard stages:
    - Page background (--bg-canvas #f1f3f6) and panel surface (--bg-surface #ffffff)
    - Fit and intent bars (--seg-role #1f4e78) and main text (--text-main #18202b)
    - Tier badges: call or smaller package (--color-qual-bg #e4f4ec), nurture
      (--color-notqual-bg #fff4e5) and the highlight outline (--color-brand #0b5796)
    - Knockout highlight background (--color-disq-bg #fbe8e8) and border (--color-disq #8d1d1d)

    Fails with SystemExit(1) if a key color is missing from its stage or if any channel
    difference exceeds max_allowed_diff.

    Args:
        gif_path: Compiled GIF.
        stage_samples: Raw capture of each stage.
        stage_frame_indices: Position of each stage capture in the GIF.
        max_allowed_diff: Largest allowed difference per RGB channel.

    Returns:
        list[dict[str, Any]]: One entry per checked point.
    """
    with Image.open(gif_path) as im:
        gif_stage_frames: dict[str, Image.Image] = {}
        for stage_name, f_idx in stage_frame_indices.items():
            im.seek(f_idx)
            gif_stage_frames[stage_name] = im.convert("RGB")

    def required_point(stage: str, rgb: tuple[int, int, int], label: str) -> tuple[int, int]:
        # A missing color means the dashboard changed; checking a guessed pixel would hide it
        point = locate_color_in_image(stage_samples[stage], rgb)
        if point is None:
            print(f"ERRO: cor {rgb} ({label}) não encontrada em {stage}.")
            sys.exit(1)
        return point

    pt_bg = (20, 200)
    pt_surface = (640, 200)

    verification_items: list[tuple[str, str, tuple[int, int]]] = [
        ("Fundo da página (canvas)", "Stage A", pt_bg),
        ("Superfície do painel", "Stage A", pt_surface),
        ("Fundo da página (canvas)", "Stage B", pt_bg),
        ("Superfície do painel", "Stage B", pt_surface),
        ("Fundo da página (canvas)", "Stage C", pt_bg),
        ("Superfície da tabela", "Stage C", (100, 150)),
        ("Barras Perfil e Momento", "Stage C", required_point("Stage C", (31, 78, 120), "barra")),
        ("Texto principal", "Stage C", required_point("Stage C", (24, 32, 43), "texto")),
        (
            "Selo A/C (ligar, enxuto)",
            "Stage D",
            required_point("Stage D", (228, 244, 236), "selo A/C"),
        ),
        ("Selo B (nutrir)", "Stage D", required_point("Stage D", (255, 244, 229), "selo B")),
        ("Contorno do selo", "Stage D", required_point("Stage D", (11, 87, 150), "contorno")),
        ("Fundo da página (canvas)", "Stage E", pt_bg),
        (
            "Fundo do destaque eliminado",
            "Stage E",
            required_point("Stage E", (251, 232, 232), "fundo eliminado"),
        ),
        (
            "Borda do destaque eliminado",
            "Stage E",
            required_point("Stage E", (141, 29, 29), "borda eliminado"),
        ),
    ]

    print("\n================================================================================")
    print(" VERIFICAÇÃO DE FIDELIDADE DE CORES (TOLERÂNCIA MÁXIMA: 3 POR CANAL)")
    print("================================================================================")
    print(
        f"{'Etapa':<10} | {'Elemento':<32} | {'Esperado (PNG)':<18} | {'GIF':<18} | {'Diff':<12} | {'Status'}"
    )
    print("-" * 105)

    results: list[dict[str, Any]] = []
    has_failure = False

    for label, stage, coord in verification_items:
        raw_img = stage_samples[stage]
        gif_img = gif_stage_frames[stage]

        raw_color_raw = raw_img.getpixel(coord)
        gif_color_raw = gif_img.getpixel(coord)

        if not isinstance(raw_color_raw, tuple) or not isinstance(gif_color_raw, tuple):
            continue

        raw_rgb = (raw_color_raw[0], raw_color_raw[1], raw_color_raw[2])
        gif_rgb = (gif_color_raw[0], gif_color_raw[1], gif_color_raw[2])

        diffs = [abs(raw_rgb[i] - gif_rgb[i]) for i in range(3)]
        max_d = max(diffs)
        status = "APROVADO" if max_d <= max_allowed_diff else "FALHA"

        if max_d > max_allowed_diff:
            has_failure = True

        entry = {
            "stage": stage,
            "label": label,
            "coord": coord,
            "expected": raw_rgb,
            "obtained": gif_rgb,
            "diff": diffs,
            "max_diff": max_d,
            "status": status,
        }
        results.append(entry)

        print(
            f"{stage:<10} | {label:<32} | {str(raw_rgb):<18} | {str(gif_rgb):<18} | {str(diffs):<12} | {status}"
        )

    print("================================================================================\n")

    if has_failure:
        print(
            f"ERRO: A verificação de fidelidade de cores FALHOU (diferença máxima > {max_allowed_diff})."
        )
        sys.exit(1)

    print(
        "SUCESSO: Todos os pontos de cores-chave atendem ao critério de fidelidade (máx diff <= 3)."
    )
    return results


def main() -> None:
    """Main execution entrypoint."""
    print("================================================================================")
    print(" Recording B2B Lead Qualifier Demo GIF (1280x720 - MedianCut & Fidelity)")
    print("================================================================================")
    frames, durations, stage_samples, stage_indices = asyncio.run(record_frames())
    size_bytes, frame_map = build_optimized_gif(frames, durations, OUTPUT_PATH)

    if size_bytes > 5 * 1024 * 1024:
        raise ValueError(f"GIF size ({size_bytes} bytes) exceeds 5 MB limit!")

    with Image.open(OUTPUT_PATH) as im:
        actual_frames: int = getattr(im, "n_frames", 1)

    print(f"GIF compiled: {size_bytes} bytes, {actual_frames} frames in file.")
    if actual_frames != frame_map[-1] + 1:
        print(
            f"ERRO: esperados {frame_map[-1] + 1} quadros após a fusão, o GIF tem {actual_frames}."
        )
        sys.exit(1)
    gif_indices = {stage: frame_map[index] for stage, index in stage_indices.items()}
    verify_color_fidelity(OUTPUT_PATH, stage_samples, gif_indices)


if __name__ == "__main__":
    main()
