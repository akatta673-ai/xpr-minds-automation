import os, re, time, random, pathlib
from google import genai
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from app.audio import synthesize_voiceover
from app.video import render_project_video

NICHE = "Dark Psychology and Human Behavior"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def ask_gemini(prompt: str) -> str:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
   resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    return resp.text.strip()

def get_youtube():
    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        pathlib.Path("token.json").write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds)

def main():
    proj_id = int(time.time())
    seed = random.randint(1000, 9999)
    topic = ask_gemini(f"Generate 1 unique, curiosity-driven YouTube Short topic for channel XPR Minds in the niche: {NICHE} (seed {seed}). Return ONLY the topic title in under 10 words, no quotes or labels.").splitlines()[0].strip()
    print("1/4 Topic:", topic)

    script = ask_gemini(f"Write a punchy 40-second YouTube Short narration script on '{topic}' for XPR Minds ({NICHE}). Start with an immediate psychological hook in sentence 1, deliver 2-3 sharp insights, and end with a thought-provoking closing line. Return ONLY spoken narration text (no stage directions, emojis, or labels).")
    print("2/4 Script ready, synthesizing voiceover...")

    wav = synthesize_voiceover(proj_id, script)
    print("3/4 Rendering MP4 Short...")
    mp4 = render_project_video(proj_id, topic, script, wav, "short")

    seo = ask_gemini(f"Write YouTube Shorts metadata for topic '{topic}'. Format strictly as:\nTITLE: <viral title under 60 chars>\nDESCRIPTION: <2 engaging sentences>\nHASHTAGS: #XPRMinds #DarkPsychology #Psychology #Shorts")
    t_m = re.search(r"TITLE:\s*(.+)", seo)
    d_m = re.search(r"DESCRIPTION:\s*(.+)", seo)
    h_m = re.search(r"HASHTAGS:\s*(.+)", seo)
    title = (t_m.group(1).strip() if t_m else topic)[:95]
    desc = (d_m.group(1).strip() if d_m else topic) + "\n\n" + (h_m.group(1).strip() if h_m else "#XPRMinds #DarkPsychology #Shorts")
    tags = [t.lstrip("#") for t in re.findall(r"#\w+", desc)] or ["XPRMinds", "DarkPsychology", "Shorts"]

    print("4/4 Uploading to XPR Minds:", title)
    yt = get_youtube()
    req = yt.videos().insert(
        part="snippet,status",
        body={
            "snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "27"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        },
        media_body=MediaFileUpload(str(mp4), chunksize=-1, resumable=True)
    )
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print("Uploaded! Video ID:", resp.get("id"))

if __name__ == "__main__":
    main()
