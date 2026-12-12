import pathlib
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from .db import Base, engine, get_db
from .models import VideoProject, AuditEvent
from .workflow import transition
from .ai import generate_script, generate_youtube_seo
from .audio import synthesize_voiceover
from .video import render_project_video
from .config import settings

Base.metadata.create_all(bind=engine)
Path(settings.output_dir).mkdir(parents=True, exist_ok=True)
Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
app = FastAPI(title=settings.app_name, version="0.1.0", description="Local-first educational video production studio")

class ProjectIn(BaseModel):
    topic: str = Field(min_length=4, max_length=300)
    format: str = Field(pattern="^(short|long)$")

class TransitionIn(BaseModel):
    target: str

@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.app_name, "mode": "local-first"}

@app.get("/api/projects")
def list_projects(db: Session = Depends(get_db)):
    return [{"id": p.id, "topic": p.topic, "format": p.format, "status": p.status, "script": p.script} for p in db.query(VideoProject).order_by(VideoProject.id.desc()).all()]

@app.post("/api/projects")
def create_project(data: ProjectIn, db: Session = Depends(get_db)):
    p = VideoProject(topic=data.topic, format=data.format)
    db.add(p); db.commit(); db.refresh(p)
    db.add(AuditEvent(project_id=p.id, action="PROJECT_CREATED", detail=f"format={p.format}")); db.commit()
    return {"id": p.id, "topic": p.topic, "format": p.format, "status": p.status}

@app.post("/api/projects/{project_id}/script")
async def make_script(project_id: int, db: Session = Depends(get_db)):
    p = db.get(VideoProject, project_id)
    if not p: raise HTTPException(404, "Project not found")
    seconds = 45 if p.format == "short" else 180
    try:
        draft = await generate_script(p.topic, seconds)
    except Exception as exc:
        raise HTTPException(503, f"Local Ollama unavailable or generation failed: {exc}")
    p.script = draft
    p.status = transition(p.status, "SCRIPTING")
    db.add(AuditEvent(project_id=p.id, action="SCRIPT_GENERATED", detail="Local Ollama draft; fact-check required"))
    db.commit()
    return {"id": p.id, "status": p.status, "script": p.script, "notice": "AI draft only. Verify every factual claim and source before production."}

@app.post("/api/projects/{project_id}/transition")
def move_project(project_id: int, data: TransitionIn, db: Session = Depends(get_db)):
    p = db.get(VideoProject, project_id)
    if not p: raise HTTPException(404, "Project not found")
    try: p.status = transition(p.status, data.target)
    except ValueError as exc: raise HTTPException(400, str(exc))
    db.add(AuditEvent(project_id=p.id, action="STATUS_CHANGED", detail=p.status)); db.commit()
    return {"id": p.id, "status": p.status}

@app.get("/api/audit")
def audit(db: Session = Depends(get_db)):
    return [{"id": e.id, "project_id": e.project_id, "action": e.action, "detail": e.detail, "created_at": e.created_at.isoformat()} for e in db.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(100).all()]


@app.post("/api/projects/{project_id}/audio")
def make_audio(project_id: int, db: Session = Depends(get_db)):
    p = db.get(VideoProject, project_id)
    if not p: raise HTTPException(404, "Project not found")
    if not p.script.strip(): raise HTTPException(400, "Generate a script first")
    try:
        wav_path = synthesize_voiceover(p.id, p.script)
    except Exception as exc:
        raise HTTPException(500, f"Voiceover generation failed: {exc}")
    p.output_path = wav_path
    p.status = "NARRATION"
    db.add(AuditEvent(project_id=p.id, action="AUDIO_GENERATED", detail=wav_path))
    db.commit()
    return {"id": p.id, "status": p.status, "audio_path": wav_path}


@app.post("/api/projects/{project_id}/render")
def make_video(project_id: int, db: Session = Depends(get_db)):
    p = db.get(VideoProject, project_id)
    if not p: raise HTTPException(404, "Project not found")
    if not p.script.strip() or not p.output_path.endswith(".wav"): raise HTTPException(400, "Generate script and audio first")
    try:
        mp4_path = render_project_video(p.id, p.topic, p.script, p.output_path, p.format)
    except Exception as exc:
        raise HTTPException(500, f"Video render failed: {exc}")
    p.output_path = mp4_path
    p.status = "RENDERING"
    db.add(AuditEvent(project_id=p.id, action="VIDEO_RENDERED", detail=mp4_path))
    db.commit()
    return {"id": p.id, "status": p.status, "video_path": mp4_path}



@app.post("/api/projects/{project_id}/seo")
async def project_seo(project_id: int, db: Session = Depends(get_db)):
    p = db.get(VideoProject, project_id)
    if not p:
        raise HTTPException(404, "Project not found")
    seo = await generate_youtube_seo(p.topic, p.script or p.topic)
    return {"id": p.id, "seo": seo}

@app.get("/api/projects/{project_id}/video")
def stream_video(project_id: int, db: Session = Depends(get_db)):
    p = db.get(VideoProject, project_id)
    if not p or not p.output_path or not pathlib.Path(p.output_path).exists():
        raise HTTPException(404, "Rendered video not found")
    return FileResponse(p.output_path, media_type="video/mp4", filename=f"channelforge_{p.id}.mp4")

@app.post("/api/projects/produce")
async def produce_video(data: dict, db: Session = Depends(get_db)):
    topic = str(data.get("topic", "")).strip()
    fmt = "long" if data.get("format") == "long" else "short"
    if not topic:
        raise HTTPException(400, "Topic is required")
    p = VideoProject(topic=topic, format=fmt)
    db.add(p)
    db.commit()
    db.refresh(p)
    seconds = 45 if fmt == "short" else 180
    p.script = await generate_script(p.topic, seconds)
    p.status = "SCRIPTING"
    db.commit()
    wav_path = synthesize_voiceover(p.id, p.script)
    p.status = "NARRATION"
    db.commit()
    mp4_path = render_project_video(p.id, p.topic, p.script, wav_path, p.format)
    p.output_path = mp4_path
    p.status = "COMPLETED"
    db.add(AuditEvent(project_id=p.id, action="ONE_CLICK_PRODUCED", detail=mp4_path))
    db.commit()
    return {"id": p.id, "topic": p.topic, "format": p.format, "status": p.status, "script": p.script, "video_url": f"/api/projects/{p.id}/video"}

app.mount("/", StaticFiles(directory=str(pathlib.Path(__file__).resolve().parent.parent / "web"), html=True), name="web")
