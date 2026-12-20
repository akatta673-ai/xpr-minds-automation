import os
import re
import json
import time
import random
import asyncio
import subprocess
from pathlib import Path
from datetime import datetime, timedelta, timezone

import edge_tts
from google import genai
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from app.video import render_project_video

NICHE = "Dark Psychology and Human Behavior"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
PKT = timezone(timedelta(hours=5))
HISTORY_FILE = Path("history.json")

BATCH_SLOTS = {
    "morning": [(16, 30), (21, 0)],   # 4:30 PM PKT (12:30 PM CET), 9:00 PM PKT (5:00 PM CET)
    "evening": [(22, 0), (23, 0)],    # 10:00 PM PKT (6:00 PM CET), 11:00 PM PKT (7:00 PM CET)
    "all4": [(16, 30), (21, 0), (22, 0), (23, 0)],
}


def load_history() -> list[dict]:
    if HISTORY_FILE.exists():
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def save_history(records: list[dict]) -> None:
    HISTORY_FILE.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")


def clean_text(text: str) -> str:
    # Prevent smart quotes or control chars from breaking FFmpeg drawtext filters
    return (
        text.replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("—", "-")
        .replace("–", "-")
        .strip()
    )


def ask_gemini(prompt: str) -> str:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    last_err = None
    for attempt in range(1, 4):
        try:
            resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
            text = (resp.text or "").strip()
            if text:
                return text
        except Exception as e:
            last_err = e
            print(f"Gemini attempt {attempt} failed: {e}")
            time.sleep(5 * attempt)
    raise RuntimeError(f"Gemini failed after 3 attempts: {last_err}")


async def generate_voiceover(text: str, wav_path: str) -> None:
    mp3_path = str(Path(wav_path).with_suffix(".mp3"))
    last_err = None
    for attempt in range(1, 5):
        try:
            communicate = edge_tts.Communicate(text, voice="en-US-AndrewNeural", rate="+5%")
            await communicate.save(mp3_path)
            subprocess.run(
                ["ffmpeg", "-y", "-i", mp3_path, "-acodec", "pcm_s16le", "-ar", "22050", "-ac", "1", wav_path],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except Exception as e:
            last_err = e
            print(f"Edge TTS attempt {attempt}/4 failed: {e}")
            await asyncio.sleep(8 * attempt)
    raise RuntimeError(f"Edge TTS failed after 4 attempts: {last_err}")


def get_youtube_service():
    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        Path("token.json").write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def resolve_target_slots(now_pkt: datetime, history: list[dict]) -> list[datetime]:
    mode = os.environ.get("BATCH_MODE", "auto").strip().lower()
    if mode not in BATCH_SLOTS:
        # Before 2:00 PM PKT -> morning batch (11:30 AM & 12:30 PM); otherwise -> evening batch (4:30 PM & 5:30 PM)
        mode = "morning" if now_pkt.hour < 14 else "evening"

    booked_slots = {item.get("scheduled_pkt") for item in history if item.get("scheduled_pkt")}
    slots = []

    for hour, minute in BATCH_SLOTS[mode]:
        target_pkt = now_pkt.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # If run manually after today's slot has passed (YouTube requires >= 15 min lead time), schedule for tomorrow
        if target_pkt <= now_pkt + timedelta(minutes=15):
            target_pkt += timedelta(days=1)

        # Double-check that no two Shorts are scheduled for the exact same PKT slot
        while target_pkt.strftime("%Y-%m-%d %I:%M %p PKT") in booked_slots:
            target_pkt += timedelta(days=1)

        booked_slots.add(target_pkt.strftime("%Y-%m-%d %I:%M %p PKT"))
        slots.append(target_pkt)

    print(f"Selected batch '{mode}' -> PKT slots: {[s.strftime('%Y-%m-%d %I:%M %p PKT') for s in slots]}")
    return slots


def generate_unique_topic(history: list[dict], today_topics: list[str]) -> str:
    recent_topics = [h.get("topic", "") for h in history[-60:] if h.get("topic")]
    avoid_list = recent_topics + today_topics
    avoid_block = (
        "\nDo NOT repeat or closely overlap with any of these already-used topics:\n- "
        + "\n- ".join(avoid_list)
        if avoid_list
        else ""
    )

    for _ in range(4):
        seed = random.randint(1000, 99999)
        raw = ask_gemini(
            f"Generate 1 unique, curiosity-driven YouTube Short topic for channel XPR Minds in the niche: {NICHE} (seed {seed}). "
            "Ensure strong topic variety across psychology sub-topics (e.g., body language, cognitive biases, persuasion, social dynamics, self-control, emotional intelligence). "
            "Return ONLY the topic title in under 10 words, with no quotes or labels."
            + avoid_block
        )
        topic = clean_text(raw.splitlines()[0])
        if topic.lower() not in {t.lower() for t in avoid_list}:
            return topic
    return topic


def produce_and_schedule_short(
    youtube,
    target_pkt: datetime,
    history: list[dict],
    today_topics: list[str],
    slot_index: int,
) -> dict:
    topic = generate_unique_topic(history, today_topics)
    today_topics.append(topic)

    script_raw = ask_gemini(
        f"Write a punchy, high-retention 45-second YouTube Short narration script about: '{topic}' for the dark psychology channel XPR Minds. "
        "Start with a strong 2-second psychological hook. Use short, direct sentences. "
        "Return ONLY the spoken narration text with no stage directions, speaker labels, markdown, or emojis."
    )
    script = clean_text(script_raw)

    seo = ask_gemini(
        f"Generate YouTube Shorts metadata for topic '{topic}' and script:\n{script}\n\n"
        "Format your response strictly as:\n"
        "TITLE: <engaging title under 70 chars including #Shorts>\n"
        "DESCRIPTION: <2-sentence curiosity description>\n"
        "HASHTAGS: <#tag1 #tag2 #tag3 #tag4 #tag5>"
    )

    t_m = re.search(r"TITLE:\s*(.+)", seo)
    d_m = re.search(r"DESCRIPTION:\s*(.+)", seo)
    h_m = re.search(r"HASHTAGS:\s*(.+)", seo)

    title = clean_text(t_m.group(1) if t_m else f"{topic} #Shorts")[:95]
    if "#shorts" not in title.lower():
        title = f"{title[:85]} #Shorts"
    desc = clean_text(d_m.group(1) if d_m else f"The hidden psychology behind {topic.lower()}.")
    tags_raw = h_m.group(1).strip() if h_m else "#DarkPsychology #HumanBehavior #PsychologyFacts #Shorts"
    tags = [t.lstrip("#") for t in re.findall(r"#\w+", tags_raw)] or ["DarkPsychology", "Psychology", "Shorts"]
    full_description = f"{desc}\n\n{tags_raw}"

    out_dir = Path("output")
    out_dir.mkdir(exist_ok=True)
    run_uid = random.randint(10000, 99999) + slot_index
    audio_path = str(out_dir / f"voiceover_{run_uid}.wav")

    print(f"\n[{slot_index}] Generating voiceover for: {title}")
    asyncio.run(generate_voiceover(script, audio_path))

    print(f"[{slot_index}] Rendering vertical 9:16 Short...")
    video_path = render_project_video(
        project_id=run_uid,
        topic=topic,
        script=script,
        audio_path=audio_path,
        fmt="short",
    )

    publish_at_utc = target_pkt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    scheduled_pkt_str = target_pkt.strftime("%Y-%m-%d %I:%M %p PKT")

    print(f"[{slot_index}] Uploading & scheduling for {scheduled_pkt_str} ({publish_at_utc})...")
    body = {
        "snippet": {
            "title": title,
            "description": full_description,
            "tags": tags,
            "categoryId": "27",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at_utc,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    record = {
        "video_id": response.get("id"),
        "title": title,
        "topic": topic,
        "scheduled_pkt": scheduled_pkt_str,
        "publish_at_utc": publish_at_utc,
        "created_at_pkt": datetime.now(PKT).strftime("%Y-%m-%d %I:%M %p PKT"),
    }
    history.append(record)
    save_history(history)
    print(f"[{slot_index}] Scheduled successfully! Video ID: {record['video_id']} -> {scheduled_pkt_str}")
    return record


def main():
    now_pkt = datetime.now(PKT)
    history = load_history()
    target_slots = resolve_target_slots(now_pkt, history)
    youtube = get_youtube_service()

    today_prefix = now_pkt.strftime("%Y-%m-%d")
    today_topics = [
        h["topic"]
        for h in history
        if h.get("scheduled_pkt", "").startswith(today_prefix) and h.get("topic")
    ]

    scheduled_summary = []
    for idx, slot_pkt in enumerate(target_slots, start=1):
        for attempt in range(1, 4):
            try:
                rec = produce_and_schedule_short(youtube, slot_pkt, history, today_topics, idx)
                scheduled_summary.append(rec)
                break
            except Exception as e:
                print(f"[{idx}] Attempt {attempt}/3 failed: {e}")
                if attempt == 3:
                    raise
                time.sleep(10 * attempt)

    print("\n" + "=" * 65)
    print("XPR MINDS — SCHEDULED SHORTS SUMMARY (PKT)")
    print("=" * 65)
    for item in scheduled_summary:
        print(f"- Title : {item['title']}")
        print(f"  Topic : {item['topic']}")
        print(f"  Time  : {item['scheduled_pkt']} (ID: {item['video_id']})")
    print("=" * 65)


if __name__ == "__main__":
    main()
