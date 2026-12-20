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
MASCOT_PATH = ASSETS_DIR / "mascot.png.jpeg"
MUSIC_DIR = ASSETS_DIR / "music"
CHARACTERS_DIR = ASSETS_DIR / "characters"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

# Exact mapping for all 40 dark psychology images -> spoken trigger words
SCENE_KEYWORDS = {
    "neutral": ("normal", "people", "everyday", "person", "someone", "most", "usually", "simple", "start", "basic"),
    "pointing": ("rule", "tip", "first", "remember", "fact", "always", "listen", "watch", "notice", "important", "truth"),
    "thinking": ("think", "why", "wonder", "mind", "psychology", "question", "reason", "brain", "idea", "consider"),
    "shocked": ("shock", "never", "disbelief", "surpris", "crazy", "unreal", "instant", "sudden", "jaw", "stop"),
    "sad": ("sad", "tired", "exhaust", "hurt", "pain", "cry", "depress", "down", "sleep", "morning", "wake"),
    "happy": ("happy", "win", "success", "smile", "joy", "great", "good", "better", "victory", "proud"),
    "puppet": ("puppet", "string", "use", "manipulat", "steer", "obey", "follow", "blind"),
    "focused": ("focus", "study", "work", "discipline", "learn", "habit", "read", "write", "desk", "deep"),
    "conversation": ("talk", "speak", "convo", "conversation", "say", "tell", "chat", "discuss", "explain", "respond"),
    "key": ("key", "solution", "answer", "unlock", "fix", "method", "hack", "technique", "tool"),
    "undercover": ("detect", "spot", "catch", "clue", "investigat", "observe", "watch", "sign", "hidden", "red flag"),
    "control": ("control", "dominate", "power", "command", "force", "dictate", "boss", "manipulat"),
    "mask": ("mask", "fake", "pretend", "two face", "persona", "act", "smile", "false", "hide"),
    "trapped": ("trapped", "cage", "stuck", "prison", "escape", "loop", "helpless", "cornered"),
    "gaslighting": ("gaslight", "doubt", "memory", "reality", "crazy", "fault", "blame", "argue", "deny", "twist"),
    "obligation": ("favor", "gift", "debt", "owe", "obligation", "string", "reciproc", "trap", "return"),
    "whisper": ("whisper", "rumor", "gossip", "behind", "spread", "talk behind", "poison", "toxic"),
    "strategy": ("strategy", "chess", "plan", "move", "ahead", "tactic", "game", "smart", "outsmart", "think ahead"),
    "isolated": ("alone", "isolate", "ignore", "left out", "lonely", "group", "exclude", "nobody", "friend"),
    "freedom": ("free", "freedom", "break free", "escape", "clarity", "chain", "release", "independent"),
    "overthinking": ("overthink", "anxi", "worry", "spiral", "head", "race", "thought", "mess", "tangled"),
    "intimidation": ("intimidat", "yell", "shout", "scream", "angry", "scare", "threat", "fear", "bully", "loud"),
    "analyzing": ("analyz", "therap", "diagnos", "understand", "pattern", "profile", "read people", "notes"),
    "trap": ("trap", "pit", "blindfold", "fall", "mistake", "bait", "lure", "trick", "scheme"),
    "lie": ("lie", "liar", "deceiv", "deception", "cheat", "dishonest", "scam", "money", "hide", "secretly"),
    "silence": ("silence", "silent", "quiet", "ignore", "stonewall", "shut", "wall", "nothing", "mute", "pause"),
    "decoding": ("decode", "body language", "eye", "micro", "behavior", "human", "book", "signal", "cue"),
    "secret": ("secret", "confidential", "shh", "private", "never tell", "reveal", "expose", "know"),
    "guilt": ("guilt", "sorry", "fault", "shame", "apolog", "blame", "bad person", "manipulat"),
    "backstab": ("backstab", "betray", "stab", "dagger", "knife", "trust", "traitor", "fake friend", "shadow"),
    "provoke": ("provoke", "trigger", "react", "bait", "angry", "calm", "ignore", "tightrope", "emotion"),
    "barrier": ("boundar", "shield", "defend", "protect", "block", "insult", "attack", "arrow", "word"),
    "pressure": ("pressure", "deadline", "time", "clock", "stress", "rush", "burnout", "hour", "late"),
    "mindgames": ("mind game", "maze", "confus", "play", "psych", "puzzle", "lost", "trick"),
    "ego": ("ego", "narciss", "pride", "arrogant", "crown", "king", "selfish", "superior", "status"),
    "vulnerability": ("vulnerab", "open up", "heart", "trust", "weak", "share", "lock", "feel"),
    "calm": ("calm", "peace", "meditat", "zen", "unbothered", "stoic", "still", "breathe", "bubble"),
    "scrutiny": ("judge", "spotlight", "public", "crowd", "watch", "stare", "opinion", "critic", "scrutin"),
    "confidence": ("confiden", "mirror", "self", "belief", "respect", "strong", "worthy", "alpha", "mindset"),
    "burden": ("burden", "expectation", "heavy", "weight", "carry", "boulder", "responsib", "tired"),
}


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


def _chunk_narration(narration: str, target_min: int = 10, target_max: int = 20) -> list[str]:
    """Splits narration into 10-20 tight visual beats so the video shows 10-20 images."""
    words = narration.split()
    if not words:
        return [narration]

    # Pick a word-per-slide size that naturally lands between 10 and 20 chunks
    max_words = max(3, min(8, len(words) // target_min))
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", narration) if x.strip()]
    chunks: list[str] = []
    for sent in sentences:
        sw = sent.split()
        for i in range(0, len(sw), max_words):
            part = " ".join(sw[i : i + max_words]).strip()
            if part:
                chunks.append(part)

    # If a short script has fewer than 10 chunks, split longest chunks in half until ~10
    while len(chunks) < target_min and any(len(c.split()) >= 4 for c in chunks):
        idx = max(range(len(chunks)), key=lambda i: len(chunks[i].split()))
        cw = chunks[idx].split()
        mid = len(cw) // 2
        chunks[idx : idx + 1] = [" ".join(cw[:mid]), " ".join(cw[mid:])]

    # If a very long script exceeds 20 chunks, merge adjacent smallest pairs down to 20
    while len(chunks) > target_max:
        pair_idx = min(
            range(len(chunks) - 1),
            key=lambda i: len(chunks[i].split()) + len(chunks[i + 1].split()),
        )
        chunks[pair_idx : pair_idx + 2] = [f"{chunks[pair_idx]} {chunks[pair_idx + 1]}"]

    return chunks or [narration]


def _load_character_backgrounds() -> dict[str, Image.Image]:
    """Loads all .png/.jpg/.jpeg/.webp images from assets/characters/."""
    images: dict[str, Image.Image] = {}
    if not CHARACTERS_DIR.exists():
        print(f"[character] Folder not found: {CHARACTERS_DIR}")
        return images
    for p in sorted(CHARACTERS_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            try:
                images[p.stem.lower()] = Image.open(p).convert("RGB")
            except Exception:
                pass
    print(f"[character] Loaded {len(images)} background(s): {', '.join(sorted(images)) or 'none'}")
    return images


def _pick_background(
    caption: str,
    topic: str,
    idx: int,
    total: int,
    images: dict[str, Image.Image],
    used_counts: dict[str, int],
    last_key: str | None,
) -> tuple[str | None, Image.Image | None]:
    """Scores every available image against the spoken words and avoids repeating the last slide."""
    if not images:
        return None, None

    text = caption.lower()
    topic_text = topic.lower()
    best_key = None
    best_score = -1.0

    for key in sorted(images):
        score = 0.0
        # Direct filename match inside the spoken text or topic
        if key in text:
            score += 6.0
        elif key in topic_text:
            score += 1.5

        # Keyword list matches
        for kw in SCENE_KEYWORDS.get(key, ()):
            if kw in text:
                score += 4.0
            elif kw in topic_text:
                score += 0.5

        # Strong opening / closing hints
        if idx == 1 and key in ("pointing", "shocked", "undercover", "mask", "trap"):
            score += 1.0
        if idx == total and key in ("freedom", "confidence", "calm", "happy", "key"):
            score += 1.0

        # Penalize repeats so the video cycles through diverse images
        if key == last_key:
            score -= 100.0
        score -= used_counts.get(key, 0) * 1.8

        if score > best_score:
            best_score = score
            best_key = key

    if best_key is None:
        best_key = sorted(images)[(idx - 1) % len(images)]

    used_counts[best_key] = used_counts.get(best_key, 0) + 1
    return best_key, images[best_key]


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
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".opus", ".mpeg"}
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
        img = ImageOps.fit(bg_img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))
    else:
        img = Image.new("RGB", (width, height), (15, 23, 42))

    # Translucent dark scrims so text stays readable over any parchment/light/dark background
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    odraw.rectangle([0, 0, width, int(height * 0.22)], fill=(8, 12, 24, 150))
    odraw.rectangle([0, int(height * 0.62), width, height], fill=(8, 12, 24, 195))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    is_vert = width < height
    pad = 72 if is_vert else 108

    badge_font = _load_font(30 if is_vert else 28, True)
    topic_font = _load_font(34 if is_vert else 30, True)
    hero_font = _load_font(76 if is_vert else 64, True)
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

    lines = textwrap.wrap(caption, width=18 if is_vert else 34)
    line_h = 92 if is_vert else 78
    cy = int(height * 0.65) + max(8, (int(height * 0.23) - len(lines) * line_h) // 2)
    for li, line in enumerate(lines):
        color = (250, 204, 21) if (idx == 1 or li == len(lines) - 1) else (255, 255, 255)
        draw.text((pad + 4, cy + 4), line, fill=(0, 0, 0), font=hero_font)
        draw.text((pad, cy), line, fill=color, font=hero_font)
        cy += line_h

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
    chunks = _chunk_narration(narration, target_min=10, target_max=20)
    duration = max(_get_wav_duration(wav_file), 1.0)
    total_chars = max(sum(len(c) for c in chunks), 1)
    width, height = (1080, 1920) if fmt == "short" else (1920, 1080)

    local_app = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    out_dir = local_app / "cf-output"
    slides_dir = out_dir / f"slides_{project_id}"
    slides_dir.mkdir(parents=True, exist_ok=True)

    backgrounds = _load_character_backgrounds()
    used_counts: dict[str, int] = {}
    last_key: str | None = None

    print(f"[video] Rendering {len(chunks)} scene(s) for {duration:.1f}s narration")

    concat_lines = []
    for i, chunk in enumerate(chunks, start=1):
        slide_path = slides_dir / f"slide_{i:03d}.png"
        chosen_key, bg_img = _pick_background(
            chunk, topic, i, len(chunks), backgrounds, used_counts, last_key
        )
        last_key = chosen_key
        print(f"  [scene {i:02d}/{len(chunks):02d}] {chosen_key or 'fallback'} <- {chunk[:60]}")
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
