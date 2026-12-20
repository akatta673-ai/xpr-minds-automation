import os
import random
import re
import subprocess
import textwrap
import wave
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .audio import clean_script_for_tts

# Repo-relative asset paths
REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
MASCOT_PATH = ASSETS_DIR / "mascot.png"
MUSIC_DIR = ASSETS_DIR / "music"
CHARACTERS_DIR = ASSETS_DIR / "characters"

# Mood -> keywords for automatic scene/pose selection
POSE_KEYWORDS = {
    "shocked": ("secret", "shock", "never", "trap", "hack", "brain", "trick", "lie", "hidden", "fear", "stop"),
    "pointing": ("rule", "tip", "key", "first", "remember", "fact", "reason", "always", "watch", "listen", "notice"),
    "thinking": ("why", "wonder", "think", "mind", "psychology", "question", "mean", "actually", "almost"),
    "sad": ("tired", "stress", "alone", "exhaust", "mistake", "repeat", "fail", "hurt", "anxious", "anxiety", "guilt"),
    "happy": ("win", "calm", "power", "control", "peace", "smile", "freedom", "easy", "better", "confidence"),
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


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


def _load_character_backgrounds() -> dict[str, Image.Image]:
    """Loads any .png/.jpg/.jpeg/.webp images placed in assets/characters/."""
    images: dict[str, Image.Image] = {}
    if not CHARACTERS_DIR.exists():
        print(f"[character] Folder not found: {CHARACTERS_DIR}")
        return images
    for p in CHARACTERS_DIR.iterdir():
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            try:
                images[p.stem.lower()] = Image.open(p).convert("RGB")
            except Exception:
                pass
    print(f"[character] Loaded {len(images)} background(s): {', '.join(sorted(images)) or 'none'}")
    return images


def _pick_background(caption: str, idx: int, total: int, images: dict[str, Image.Image]) -> Image.Image | None:
    if not images:
        return None
    text = caption.lower()
    for pose_name, words in POSE_KEYWORDS.items():
        if pose_name in images and any(w in text for w in words):
            return images[pose_name]
    if idx == 1 and "pointing" in images:
        return images["pointing"]
    if idx == total and "happy" in images:
        return images["happy"]
    if "neutral" in images:
        return images["neutral"]
    return list(images.values())[(idx - 1) % len(images)]


def _overlay_mascot(img: Image.Image, width: int, height: int) -> None:
    """Overlays assets/mascot.png in the top-right corner if present."""
    if not MASCOT_PATH.exists():
        return
    try:
        mascot = Image.open(MASCOT_PATH).convert("RGBA")
        is_vert = width < height
        target_size = 130 if is_vert else 115
        mascot.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
        pad = 64 if is_vert else 96
        img.paste(mascot, (width - pad - mascot.width, 78), mascot)
    except Exception:
        pass


def _pick_music_track() -> Path | None:
    """Picks a random copyright-safe music file from assets/music/ if available."""
    if not MUSIC_DIR.exists():
        print(f"[music] Folder not found: {MUSIC_DIR}")
        return None
    tracks = [
        p for p in MUSIC_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".opus"}
    ]
    if not tracks:
        print(f"[music] No supported audio files found in {MUSIC_DIR}")
        return None
    chosen = random.choice(tracks)
    print(f"[music] Using track: {chosen.name}")
    return chosen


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
    if bg_img is not None:
        # Center-crop/fit the 3:4 image cleanly across the full 9:16 or 16:9 frame
        img = ImageOps.fit(bg_img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))
    else:
        img = Image.new("RGB", (width, height), (15, 23, 42))

    # Add a translucent dark overlay so text stays readable over any background
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    # Subtle top tint for badge/topic
    odraw.rectangle([0, 0, width, int(height * 0.22)], fill=(8, 12, 24, 150))
    # Stronger bottom tint for smart captions & progress bar
    odraw.rectangle([0, int(height * 0.62), width, height], fill=(8, 12, 24, 195))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    is_vert = width < height
    pad = 72 if is_vert else 108

    badge_font = _load_font(30 if is_vert else 28, True)
    topic_font = _load_font(34 if is_vert else 30, True)
    hero_font = _load_font(80 if is_vert else 68, True)
    sub_font = _load_font(28, True)

    if idx == 1:
        badge_txt, badge_bg, badge_fg = "WAIT FOR IT...", (250, 204, 21), (15, 23, 42)
    elif idx == total:
        badge_txt, badge_bg, badge_fg = "KEY TAKEAWAY", (56, 189, 248), (15, 23, 42)
    else:
        badge_txt, badge_bg, badge_fg = f"PART {idx}/{total}", (30, 41, 59), (56, 189, 248)

    draw.rounded_rectangle([pad, 80, pad + 290, 138], radius=28, fill=badge_bg)
    draw.text((pad + 26, 93), badge_txt, fill=badge_fg, font=badge_font)

    t_lines = textwrap.wrap(topic.upper(), width=26 if is_vert else 48)[:2]
    ty = 160
    for line in t_lines:
        draw.text((pad, ty), line, fill=(241, 245, 249), font=topic_font)
        ty += 42

    # Smart kinetic caption layered over the lower dark scrim
    lines = textwrap.wrap(caption, width=16 if is_vert else 32)
    line_h = 98 if is_vert else 84
    cy = int(height * 0.66) + max(10, (int(height * 0.22) - len(lines) * line_h) // 2)
    for li, line in enumerate(lines):
        color = (250, 204, 21) if (idx == 1 or li == len(lines) - 1) else (255, 255, 255)
        # Drop shadow for crisp readability
        draw.text((pad + 4, cy + 4), line, fill=(0, 0, 0), font=hero_font)
        draw.text((pad, cy), line, fill=color, font=hero_font)
        cy += line_h

    # Progress bar + XPR Minds footer
    bar_y = height - 115
    draw.rounded_rectangle([pad, bar_y, width - pad, bar_y + 16], radius=8, fill=(51, 65, 85))
    fill_w = pad + int((width - 2 * pad) * (idx / max(total, 1)))
    draw.rounded_rectangle([pad, bar_y, fill_w, bar_y + 16], radius=8, fill=(56, 189, 248))
    draw.text((pad, bar_y + 28), f"XPR Minds  |  Scene {idx} of {total}", fill=(226, 232, 240), font=sub_font)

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

    backgrounds = _load_character_backgrounds()

    concat_lines = []
    for i, chunk in enumerate(chunks, start=1):
        slide_path = slides_dir / f"slide_{i:03d}.png"
        bg_img = _pick_background(chunk, i, len(chunks), backgrounds)
        _render_slide(slide_path, topic, chunk, i, len(chunks), width, height, bg_img=bg_img)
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
        audio_filter = "[1:a]volume=1.0[v];[2:a]volume=0.28[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]"
    else:
        audio_input = []
        audio_filter = "[1:a]volume=1.0[aout]"

    video_filter = f"[0:v]scale={width}:{height},fps=24[vout]"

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
