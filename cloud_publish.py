import os
import re
import random
import asyncio
import subprocess
from pathlib import Path
import edge_tts
from google import genai
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from app.video import render_project_video

NICHE = "Dark Psychology and Human Behavior"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def ask_gemini(prompt: str) -> str:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
    return (resp.text or "").strip()

async def generate_voiceover(text: str, wav_path: str) -> None:
    mp3_path = str(Path(wav_path).with_suffix(".mp3"))
    communicate = edge_tts.Communicate(text, voice="en-US-AndrewNeural", rate="+5%")
    await communicate.save(mp3_path)
    subprocess.run(
        ["ffmpeg", "-y", "-i", mp3_path, "-acodec", "pcm_s16le", "-ar", "22050", "-ac", "1", wav_path],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

def get_youtube_service():
    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        Path("token.json").write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)

def main():
    seed = random.randint(1000, 99999)
    topic = ask_gemini(
        f"Generate 1 unique, curiosity-driven YouTube Short topic for channel XPR Minds in the niche: {NICHE} (seed {seed}). "
        "Return ONLY the topic title in under 10 words, no quotes or labels."
    ).splitlines()[0].strip()

    script = ask_gemini(
        f"Write a punchy, high-retention 45-second YouTube Short narration script about: '{topic}' for the dark psychology channel XPR Minds. "
        "Start with a strong 2-second psychological hook. Use short, direct sentences. "
        "Return ONLY the spoken narration text with no stage directions, speaker labels, markdown, or emojis."
    )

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

    title = (t_m.group(1).strip() if t_m else f"{topic} #Shorts")[:95]
    if "#shorts" not in title.lower():
        title = f"{title[:85]} #Shorts"
    desc = d_m.group(1).strip() if d_m else f"The hidden psychology behind {topic.lower()}."
    tags_raw = h_m.group(1).strip() if h_m else "#DarkPsychology #HumanBehavior #PsychologyFacts #Shorts"
    tags = [t.lstrip("#") for t in re.findall(r"#\w+", tags_raw)] or ["DarkPsychology", "Psychology", "Shorts"]
    full_description = f"{desc}\n\n{tags_raw}"

    out_dir = Path("output")
    out_dir.mkdir(exist_ok=True)
    audio_path = str(out_dir / "voiceover.wav")

    print(f"Generating voiceover for topic: {title}")
    asyncio.run(generate_voiceover(script, audio_path))

    print("Rendering video...")
    video_path = render_project_video(
        project_id=seed,
        topic=topic,
        script=script,
        audio_path=audio_path,
        fmt="short",
    )

    print(f"Uploading {video_path} to YouTube...")
    youtube = get_youtube_service()
    body = {
        "snippet": {
            "title": title,
            "description": full_description,
            "tags": tags,
            "categoryId": "27",
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    print(f"Uploaded successfully! Video ID: {response.get('id')}")

if __name__ == "__main__":
    main()
