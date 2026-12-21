"""Transcript QA for AROHAN voice takes: for every job listed in qa/requests/*.txt, transcribe audio/<job>/full.wav
with faster-whisper (Bengali) and write qa/out/<job>.json with segment and word timestamps."""
import glob, json, os
from faster_whisper import WhisperModel

jobs = []
for f in sorted(glob.glob("qa/requests/*.txt")):
    jobs += [l.strip() for l in open(f, encoding="utf-8") if l.strip()]
os.makedirs("qa/out", exist_ok=True)
model = None
for job in jobs:
    out = f"qa/out/{job}.json"; wav = f"audio/{job}/full.wav"
    if os.path.exists(out) or not os.path.exists(wav):
        continue
    if model is None:
        model = WhisperModel(os.environ.get("WHISPER_MODEL", "medium"), device="cpu", compute_type="int8")
    segs, info = model.transcribe(wav, language="bn", word_timestamps=True, vad_filter=False, beam_size=5)
    res = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text,
            "words": [{"s": round(w.start, 2), "e": round(w.end, 2), "w": w.word} for w in (s.words or [])]} for s in segs]
    json.dump({"job": job, "duration": info.duration, "segments": res}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("transcribed", job, len(res), "segments")
