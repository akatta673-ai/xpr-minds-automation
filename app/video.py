import os, re, subprocess, textwrap, wave
from pathlib import Path
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from .audio import clean_script_for_tts

def _load_font(size: int, bold: bool = True):
    names = (
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
        'arialbd.ttf',
        'segoeuib.ttf',
        'arial.ttf',
    ) if bold else (
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
        'segoeui.ttf',
        'arial.ttf',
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
    with wave.open(str(wav_path), 'rb') as wf:
        return wf.getnframes() / float(wf.getframerate())

def _chunk_narration(narration: str, max_words: int = 8) -> list[str]:
    sentences = [x.strip() for x in re.split(r'(?<=[.!?])\s+', narration) if x.strip()]
    chunks = []
    for sent in sentences:
        words = sent.split()
        for i in range(0, len(words), max_words):
            part = ' '.join(words[i:i + max_words]).strip()
            if part:
                chunks.append(part)
    return chunks or [narration]

def _make_gradient(width: int, height: int) -> Image.Image:
    base = Image.new('RGB', (width, height), (9, 13, 28))
    draw = ImageDraw.Draw(base)
    for y in range(0, height, 4):
        t = y / max(height, 1)
        draw.rectangle([0, y, width, y + 4], fill=(int(10 + 18 * t), int(16 + 24 * t), int(38 + 44 * t)))
    draw.ellipse([width - 360, -140, width + 180, 400], fill=(18, 42, 78))
    draw.ellipse([-180, height - 420, 340, height + 140], fill=(24, 28, 66))
    return base

def _render_slide(img_path: Path, topic: str, caption: str, idx: int, total: int, width: int, height: int):
    img = _make_gradient(width, height)
    draw = ImageDraw.Draw(img)
    is_vert = width < height
    pad = 76 if is_vert else 110
    badge_font = _load_font(30 if is_vert else 28, True)
    topic_font = _load_font(34 if is_vert else 32, True)
    hero_font = _load_font(74 if is_vert else 68, True)
    sub_font = _load_font(28, False)
    if idx == 1:
        badge_txt, badge_bg, badge_fg = 'WAIT FOR IT...', (250, 204, 21), (15, 23, 42)
    elif idx == total:
        badge_txt, badge_bg, badge_fg = 'KEY TAKEAWAY', (56, 189, 248), (15, 23, 42)
    else:
        badge_txt, badge_bg, badge_fg = f'FACT #{idx - 1}', (30, 41, 59), (56, 189, 248)
    draw.rounded_rectangle([pad, 95, pad + 300, 152], radius=28, fill=badge_bg)
    draw.text((pad + 26, 108), badge_txt, fill=badge_fg, font=badge_font)
    t_lines = textwrap.wrap(topic.upper(), width=30 if is_vert else 54)[:2]
    ty = 180
    for line in t_lines:
        draw.text((pad, ty), line, fill=(148, 163, 184), font=topic_font)
        ty += 44
    card_top = ty + 55
    card_bot = height - 210
    draw.rounded_rectangle([pad - 24, card_top, width - pad + 24, card_bot], radius=36, fill=(15, 23, 42), outline=(56, 189, 248), width=3)
    lines = textwrap.wrap(caption, width=18 if is_vert else 32)
    line_h = 94 if is_vert else 86
    cy = card_top + max(40, ((card_bot - card_top) - len(lines) * line_h) // 2)
    for li, line in enumerate(lines):
        color = (250, 204, 21) if (idx == 1 or li == len(lines) - 1) else (248, 250, 252)
        draw.text((pad + 18, cy + 4), line, fill=(2, 6, 23), font=hero_font)
        draw.text((pad + 14, cy), line, fill=color, font=hero_font)
        cy += line_h
    bar_y = height - 120
    draw.rounded_rectangle([pad, bar_y, width - pad, bar_y + 18], radius=9, fill=(30, 41, 59))
    fill_w = pad + int((width - 2 * pad) * (idx / max(total, 1)))
    draw.rounded_rectangle([pad, bar_y, fill_w, bar_y + 18], radius=9, fill=(56, 189, 248))
    draw.text((pad, bar_y + 32), f'ChannelForge AI  |  Scene {idx} of {total}', fill=(148, 163, 184), font=sub_font)
    img.save(img_path, 'PNG')

def render_project_video(project_id: int, topic: str, script: str, audio_path: str, fmt: str = 'short') -> str:
    wav_file = Path(audio_path)
    if not wav_file.exists():
        raise FileNotFoundError(f'Audio file not found at {wav_file}')
    narration = clean_script_for_tts(script)
    chunks = _chunk_narration(narration, max_words=8)
    duration = max(_get_wav_duration(wav_file), 1.0)
    total_chars = max(sum(len(c) for c in chunks), 1)
    width, height = (1080, 1920) if fmt == 'short' else (1920, 1080)
    local_app = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    out_dir = local_app / 'cf-output'
    slides_dir = out_dir / f'slides_{project_id}'
    slides_dir.mkdir(parents=True, exist_ok=True)
    concat_lines = []
    for i, chunk in enumerate(chunks, start=1):
        slide_path = slides_dir / f'slide_{i:03d}.png'
        _render_slide(slide_path, topic, chunk, i, len(chunks), width, height)
        seg_dur = max(duration * (len(chunk) / total_chars), 0.35)
        concat_lines.append('file ' + chr(39) + str(slide_path) + chr(39))
        concat_lines.append(f'duration {seg_dur:.3f}')
    last_p = slides_dir / f'slide_{len(chunks):03d}.png'
    concat_lines.append('file ' + chr(39) + str(last_p) + chr(39))
    list_file = slides_dir / 'slides.txt'
    list_file.write_text(chr(10).join(concat_lines), encoding='utf-8')
    mp4_path = out_dir / f'project_{project_id}.mp4'
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    bgm_expr = '0.35*sin(2*PI*110*t)+0.25*sin(2*PI*164.81*t)+0.20*sin(2*PI*220*t)+0.15*sin(2*PI*277.18*t)'
    subprocess.run([ffmpeg_exe, '-y', '-f', 'concat', '-safe', '0', '-i', str(list_file), '-i', str(wav_file), '-f', 'lavfi', '-i', f'aevalsrc={bgm_expr}:s=44100', '-filter_complex', '[1:a]volume=1.0[v];[2:a]lowpass=f=420,volume=0.09[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]', '-map', '0:v', '-map', '[aout]', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-r', '24', '-c:a', 'aac', '-b:a', '128k', '-shortest', str(mp4_path)], check=True)
    return str(mp4_path)
