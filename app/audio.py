import os, re, subprocess, sys
from pathlib import Path

def clean_script_for_tts(script: str) -> str:
    text = script.split('**Notes for a Truthful Ending:**')[0]
    text = text.split('Notes for a Truthful Ending:')[0]
    text = re.sub(r'\[[^\]]*\]', ' ', text)
    text = re.sub(r'\([^)]*\)', ' ', text)
    text = re.sub(r'\*\*[^*]+:\*\*', ' ', text)
    for ch in (chr(34), chr(39), chr(8220), chr(8221), chr(8216), chr(8217), '*', '#', '_', '`'): text = text.replace(ch, '')
    text = re.sub(r'\s+([,.!?])', r'\1', text)
    return re.sub(r'\s+', ' ', text).strip()

def synthesize_voiceover(project_id: int, script: str) -> str:
    narration = clean_script_for_tts(script)
    if not narration: raise ValueError('No spoken narration text found in script.')
    local_app = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    model_path = local_app / 'cf-voices' / 'en_US-ryan-high.onnx'
    if not model_path.exists(): model_path = local_app / 'cf-voices' / 'en_US-lessac-medium.onnx'
    if not model_path.exists(): raise FileNotFoundError(f'Piper voice model not found at {model_path}')
    out_dir = local_app / 'cf-output'
    out_dir.mkdir(parents=True, exist_ok=True)
    wav_path = out_dir / f'project_{project_id}.wav'
    subprocess.run([sys.executable, '-m', 'piper', '--model', str(model_path), '--sentence-silence', '0.25', '--output_file', str(wav_path)], input=narration, text=True, encoding='utf-8', check=True)
    return str(wav_path)
