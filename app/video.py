import os
import random
import re
import subprocess
import textwrap
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from .audio import clean_script_for_tts

# Repo-relative optional asset paths
REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
MASCOT_PATH = ASSETS_DIR / "mascot.png"
MUSIC_DIR = ASSETS_DIR / "music"


def _load_font(size: int, bold: bool = True):
    names = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "arialbd.ttf",
        "segoeuib.ttf",
        "arial.ttf",
    ) if bold else (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "segoeui.ttf",
        "arial.ttf",
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _get_wav_duration(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def _chunk_narration(narration: str, max_words: int = 5) -> list[str]:
    """Splits narration into punchy 4-5 word kinetic caption chunks."""
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", narration) if x.strip()]
    chunks = []
    for sent in sentences:
        words = sent.split()
        for i in range(0, len(words), max_words):
            part = " ".join(words[i : i + max_words]).strip()
            if part:
                chunks.append(part)
    return chunks or [narration]


def _make_gradient(width: int, height: int) -> Image.Image:
    base = Image.new("RGB", (width, height), (9, 13, 28))
    draw = ImageDraw.Draw(base)
    for y in range(0, height, 4):
        t = y / max(height, 1)
        draw.rectangle(
            [0, y, width, y + 4],
            fill=(int(10 + 18 * t), int(16 + 24 * t), int(38 + 44 * t)),
        )
    draw.ellipse([width - 360, -140, width + 180, 400], fill=(18, 42, 78))
    draw.ellipse([-180, height - 420, 340, height + 140], fill=(24, 28, 66))
    return base


def _fetch_ai_scene_bg(prompt: str, width: int, height: int, save_path: Path) -> Image.Image | None:
    """Fetches a moody dark-psychology AI scene from Pollinations.ai (free, no key required)."""
    try:
        styled_prompt = (
            f"{prompt}, dark psychology aesthetic, moody cinematic lighting, "
            "deep navy and subtle cyan rim light, minimal silhouette, ultra clean, no text, no watermark"
        )
        encoded = urllib.parse.quote(styled_prompt)
        seed = random.randint(1, 999999)
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width={width}&height={height}&nologo=true&seed={seed}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=18) as resp:
            save_path.write_bytes(resp.read())

        img = Image.open(save_path).convert("RGB").resize((width, height))
        # Darken slightly so white/yellow kinetic captions stay super readable
        img = ImageEnhance.Brightness(img).enhance(0.42)
        img = ImageEnhance.Contrast(img).enhance(1.18)
        return img
    except Exception:
        return None


def _overlay_mascot(img: Image.Image, width: int, height: int) -> None:
    """Overlays assets/mascot.png in the top-right corner if present."""
    if not MASCOT_PATH.exists():
        return
    try:
        mascot = Image.open(MASCOT_PATH).convert("RGBA")
        is_vert = width < height
        target_size = 135 if is_vert else 120
        mascot.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
        pad = 64 if is_vert else 96
        pos = (width - pad - mascot.width, 82)
        img.paste(mascot, pos, mascot)
    except Exception:
        pass


def _pick_music_track() -> Path | None:
    """Picks a random copyright-safe music file from assets/music/ if available."""
    if not MUSIC_DIR.exists():
        return None
    tracks = [
        p for p in MUSIC_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a"}
    ]
    return random.choice(tracks) if tracks else None


def _render_slide(
    img_path: Path,
    topic: str,
    caption: str,
    idx: int,
    total: int,
    width: int,
    height: int,
    bg_img: Image.Image | None = None,
):
    img = bg_img.copy() if bg_img is not None else _make_gradient(width, height)
    # Add a subtle semi-transparent dark vignette layer for crisp text contrast
    overlay = Image.new("RGBA", (width, height), (6, 10, 22, 115))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    is_vert = width < height
    pad = 76 if is_vert else 110
    badge_font = _load_font(30 if is_vert else 28, True)
    topic_font = _load_font(34 if is_vert else 32, True)
    hero_font = _load_font(82 if is_vert else 74, True)
    sub_font = _load_font(28, False)

    if idx == 1:
        badge_txt, badge_bg, badge_fg = "WAIT FOR IT...", (250, 204, 21), (15, 23, 42)
    elif idx == total:
        badge_txt, badge_bg, badge_fg = "KEY TAKEAWAY", (56, 189, 248), (15, 23, 42)
    else:
        badge_txt, badge_bg, badge_fg = f"PART {idx}/{total}", (30, 41, 59), (56, 189, 248)

    draw.rounded_rectangle([pad, 95, pad + 290, 152], radius=28, fill=badge_bg)
    draw.text((pad + 26, 108), badge_txt, fill=badge_fg, font=badge_font)

    t_lines = textwrap.wrap(topic.upper(), width=26 if is_vert else 48)[:2]
    ty = 180
    for line in t_lines:
        draw.text((pad, ty), line, fill=(203, 213, 225), font=topic_font)
        ty += 44

    # Translucent dark glass card behind kinetic captions
    card_top = ty + 65
    card_bot = height - 220
    glass = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glass)
    gdraw.rounded_rectangle(
        [pad - 24, card_top, width - pad + 24, card_bot],
        radius=36,
        fill=(10, 15, 30, 175),
        outline=(56, 189, 248, 220),
        width=3,
    )
    img = Image.alpha_composite(img.convert("RGBA"), glass).convert("RGB")
    draw = ImageDraw.Draw(img)

    lines = textwrap.wrap(caption, width=15 if is_vert else 28)
    line_h = 104 if is_vert else 96
    cy = card_top + max(40, ((card_bot - card_top) - len(lines) * line_h) // 2)
    for li, line in enumerate(lines):
        color = (250, 204, 21) if (idx == 1 or li == len(lines) - 1) else (248, 250, 252)
        draw.text((pad + 18, cy + 5), line, fill=(2, 6, 23), font=hero_font)
        draw.text((pad + 14, cy), line, fill=color, font=hero_font)
        cy += line_h

    # Progress bar + XPR Minds footer
    bar_y = height - 120
    draw.rounded_rectangle([pad, bar_y, width - pad, bar_y + 18], radius=9, fill=(30, 41, 59))
    fill_w = pad + int((width - 2 * pad) * (idx / max(total, 1)))
    draw.rounded_rectangle([pad, bar_y, fill_w, bar_y + 18], radius=9, fill=(56, 189, 248))
    draw.text((pad, bar_y + 32), f"XPR Minds  |  Scene {idx} of {total}", fill=(203, 213, 225), font=sub_font)

    # Optional XPR Minds mascot/logo overlay
    _overlay_mascot(img, width, height)
    img.save(img_path, "PNG")


def render_project_video(
    project_id: int,
    topic: str,
    script: str,
    audio_path: str,
    fmt: str = "short",
) -> str:
    wav_file = Path(audio_path)
    if not wav_file.exists():
        raise FileNotFoundError(f"Audio file not found at {wav_file}")

    narration = clean_script_for_tts(script)
    chunks = _chunk_narration(narration, max_words=5)
    duration = max(_get_wav_duration(wav_file), 1.0)
    total_chars = max(sum(len(c) for c in chunks), 1)
    width, height = (1080, 1920) if fmt == "short" else (1920, 1080)

    local_app = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    out_dir = local_app / "cf-output"
    slides_dir = out_dir / f"slides_{project_id}"
    slides_dir.mkdir(parents=True, exist_ok=True)

    # Fetch 4 distinct AI backgrounds across the video to keep generation fast
    bg_cache: dict[int, Image.Image | None] = {}
    num_scenes = min(4, max(1, len(chunks)))
    for s_idx in range(num_scenes):
        sample_chunk = chunks[int(s_idx * len(chunks) / num_scenes)]
        bg_path = slides_dir / f"bg_{s_idx}.jpg"
        bg_cache[s_idx] = _fetch_ai_scene_bg(f"{topic}, {sample_chunk}", width, height, bg_path)

    concat_lines = []
    for i, chunk in enumerate(chunks, start=1):
        slide_path = slides_dir / f"slide_{i:03d}.png"
        scene_bucket = min(num_scenes - 1, int((i - 1) * num_scenes / len(chunks)))
        _render_slide(
            slide_path,
            topic,
            chunk,
            i,
            len(chunks),
            width,
            height,
            bg_img=bg_cache.get(scene_bucket),
        )
        seg_dur = max(duration * (len(chunk) / total_chars), 0.35)
        concat_lines.append("file " + chr(39) + str(slide_path) + chr(39))
        concat_lines.append(f"duration {seg_dur:.3f}")

    last_p = slides_dir / f"slide_{len(chunks):03d}.png"
    concat_lines.append("file " + chr(39) + str(last_p) + chr(39))
    list_file = slides_dir / "slides.txt"
    list_file.write_text(chr(10).join(concat_lines), encoding="utf-8")

    mp4_path = out_dir / f"project_{project_id}.mp4"
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

    music_track = _pick_music_track()
    if music_track is not None:
        audio_input = ["-stream_loop", "-1", "-i", str(music_track)]
        audio_filter = "[1:a]volume=1.0[v];[2:a]volume=0.12[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]"
    else:
        bgm_expr = "0.35*sin(2*PI*110*t)+0.25*sin(2*PI*164.81*t)+0.20*sin(2*PI*220*t)+0.15*sin(2*PI*277.18*t)"
        audio_input = ["-f", "lavfi", "-i", f"aevalsrc={bgm_expr}:s=44100"]
        audio_filter = "[1:a]volume=1.0[v];[2:a]lowpass=f=420,volume=0.09[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]"

    # Gentle Ken Burns slow zoom + crisp libx264 output
    video_filter = f"[0:v]scale=iw*1.04:ih*1.04,zoompan=z='min(zoom+0.0005,1.06)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps=24[vout]"

    subprocess.run(
        [
            ffmpeg_exe,
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-i", str(wav_file),
            *audio_input,
            "-filter_complex",
            f"{video_filter};{audio_filter}",
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-r", "24",
            "-c:a", "aac",
            "-b:a", "128k",
            "-shortest",
            str(mp4_path),
        ],
        check=True,
    )
    return str(mp4_path)
