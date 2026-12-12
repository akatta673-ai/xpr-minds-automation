import httpx
from .config import settings

SYSTEM_PROMPT = "You write viral, high-retention educational video scripts for YouTube Shorts. Start immediately with a jaw-dropping hook in the first sentence that stops viewers from scrolling. Write in a conversational, energetic human voice using short, punchy sentences. Output ONLY the spoken narration words. Do NOT include quotation marks, brackets, scene directions, speaker labels, markdown, emojis, or numbered labels like Fact 1 or Cool Fact 2. Flow naturally from one idea to the next."

async def generate_script(topic: str, seconds: int = 45) -> str:
    words = max(70, int(seconds * 2.2))
    prompt = f"Topic: {topic}. Write an engaging {seconds}-second (~{words} words) educational video narration with a powerful hook, 3 fascinating facts, and a memorable ending."
    payload = {"model": settings.ollama_model, "prompt": SYSTEM_PROMPT + "\n\n" + prompt, "stream": False}
    async with httpx.AsyncClient(timeout=90.0) as client:
        r = await client.post(f"{settings.ollama_url}/api/generate", json=payload)
        r.raise_for_status()
        return r.json().get("response", "").strip()

async def generate_youtube_seo(topic: str, script: str) -> str:
    prompt = f"Generate YouTube metadata for this video.\nTopic: {topic}\nScript: {script[:600]}\n\nFormat your reply cleanly with:\nTITLE: [viral curiosity title under 65 chars]\nDESCRIPTION: [2 engaging sentences summarizing the hook]\nHASHTAGS: [6 relevant tags starting with #]"
    return await generate_script(prompt, 30)
