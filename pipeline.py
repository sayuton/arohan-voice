"""AROHAN reel pipeline (runs on GitHub Actions).
For every episode in episodes/*.json (one episode or a list) without videos/epNN.mp4:
  1. voice the whole script in ONE take with the locked voice in config/voice.json (Gemini TTS, free key GEMINI_API_KEY),
     and reject any take whose length does not fit the script (e.g. the model reading the style direction aloud)
  2. render the 3D reel (render/build.py)
  3. commit audio + video, so each video has a public link
Voice requests that fail (e.g. the free daily limit) are skipped and retried on the next run.
"""
import base64, glob, json, os, subprocess, sys, wave, requests

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "render"))
from ttsnorm import norm

API = "https://generativelanguage.googleapis.com/v1beta"
CONF = json.load(open(os.path.join(ROOT, "config/voice.json"), encoding="utf-8"))


def find_audio(o):
    if isinstance(o, dict):
        for k in ("inlineData", "inline_data"):
            if isinstance(o.get(k), dict) and o[k].get("data"):
                return base64.b64decode(o[k]["data"]), o[k].get("mimeType", o[k].get("mime_type", ""))
        if isinstance(o.get("data"), str) and len(o["data"]) > 1000:
            return base64.b64decode(o["data"]), o.get("mime_type", o.get("mimeType", ""))
        for v in o.values():
            r = find_audio(v)
            if r: return r
    elif isinstance(o, list):
        for v in o:
            r = find_audio(v)
            if r: return r


# Quality gate. A normal take runs 6.1-7.0 s per 100 characters of the voiced text (eps 1-14, pause tags included).
# If the model reads the style direction aloud (happened on ep08 and ep13 in Dec 2026),
# the take runs 9.5-9.9 s per 100 characters. Such takes are rejected and never rendered.
MAX_S_PER_100 = float(CONF.get("max_s_per_100_chars", 8.0))
MIN_S_PER_100 = float(CONF.get("min_s_per_100_chars", 4.0))


def wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def take_ok(path, text):
    s = wav_seconds(path); rate = s / max(len(text), 1) * 100
    ok = MIN_S_PER_100 <= rate <= MAX_S_PER_100
    print(f"take check: {s:.1f}s for {len(text)} chars = {rate:.2f}s/100ch -> {'OK' if ok else 'REJECTED'}")
    return ok


def write_audio(raw, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if raw[:4] == b"RIFF":
        open(path, "wb").write(raw)
    else:
        with wave.open(path, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(raw)


def voice(text, path):
    key = os.environ["GEMINI_API_KEY"]; m, v, st = CONF["model"], CONF["voice"], CONF["style"]
    tries = [
        # Preferred: the style travels as metadata, separate from the words to speak.
        (f"{API}/interactions?key={key}", {"model": m, "input": [{"type": "user_input", "content": [{"type": "text", "text": text,
          "annotations": [{"type": "speech_metadata", "style": st}]}]}], "response_format": {"type": "audio"},
          "generation_config": {"speech_config": [{"voice": v}]}}),
        # Fallback: direction and script clearly separated; the quality gate catches any take that reads the direction.
        (f"{API}/models/{m}:generateContent?key={key}", {"contents": [{"parts": [{"text":
          "DIRECTOR'S NOTE (do not read this aloud): " + st + "\n\nSpeak only the Bengali script below, exactly as written, nothing else.\n\n" + text}]}],
          "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": v}}}}}),
    ]
    tmp = path + ".tmp.wav"
    import time
    for attempt in range(4):
        for url, body in tries:
            try:
                r = requests.post(url, json=body, timeout=240)
            except Exception as ex:
                print("voice error", ex); continue
            print("voice", attempt + 1, url.split("?")[0].rsplit("/", 1)[-1], r.status_code, r.text[:200] if r.status_code != 200 else "")
            if r.status_code != 200: continue
            a = find_audio(r.json())
            if not a: continue
            write_audio(a[0], tmp)
            if take_ok(tmp, text):
                os.replace(tmp, path); return True
            os.remove(tmp)
        time.sleep(20 * (attempt + 1))
    return False


def git(*a):
    subprocess.run(["git", *a], cwd=ROOT, check=False)


def commit(paths, msg):
    git("add", *paths); git("commit", "-m", msg)
    for _ in range(8):
        git("pull", "--rebase", "-X", "theirs")
        if subprocess.run(["git", "push"], cwd=ROOT).returncode == 0: return
        import time, random; time.sleep(5 + random.random() * 10)


def episodes():
    for f in sorted(glob.glob(os.path.join(ROOT, "episodes/*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        for e in (d if isinstance(d, list) else [d]):
            yield e


if "--plan" in sys.argv:  # print the episode numbers that still need a video, for the job matrix
    todo = [e["n"] for e in episodes() if not os.path.exists(os.path.join(ROOT, f"videos/ep{e['n']:02d}.mp4"))]
    print(json.dumps(sorted(set(todo)) or [0])); sys.exit(0)

only = os.environ.get("ONLY")
for e in sorted(episodes(), key=lambda x: x["n"]):
    n = e["n"]
    if only and str(n) not in only.split(","): continue
    vid = os.path.join(ROOT, f"videos/ep{n:02d}.mp4")
    if os.path.exists(vid) and not os.environ.get("FORCE"): continue
    adir = os.path.join(ROOT, f"audio/ep{n:02d}"); full = os.path.join(adir, "full.wav")
    if e.get("audio") and os.path.exists(os.path.join(ROOT, e["audio"])) and not os.path.exists(full):
        os.makedirs(adir, exist_ok=True); subprocess.run(["cp", os.path.join(ROOT, e["audio"]), full])
    text = "\n<short pause>\n".join(norm(b["sub"]) for b in e["beats"])
    if os.path.exists(full) and not take_ok(full, text):
        print(f"ep{n:02d}: stored voice failed the quality gate, re-voicing"); os.remove(full)
    if not os.path.exists(full):
        if not voice(text, full):
            print(f"ep{n:02d}: voice not available now, will retry next run"); continue
        commit([f"audio/ep{n:02d}"], f"voice ep{n:02d}")
    epf = os.path.join(ROOT, "render", "episodes", f"ep{n:02d}.json"); os.makedirs(os.path.dirname(epf), exist_ok=True)
    json.dump(e, open(epf, "w", encoding="utf-8"), ensure_ascii=False)
    os.makedirs(os.path.dirname(vid), exist_ok=True)
    r = subprocess.run([sys.executable, "build.py", epf, vid], cwd=os.path.join(ROOT, "render"),
                       env={**os.environ, "AROHAN_VOICE_DIR": adir})
    if r.returncode == 0 and os.path.exists(vid):
        cap = os.path.join(ROOT, f"videos/ep{n:02d}.txt")
        open(cap, "w", encoding="utf-8").write(e.get("caption", ""))
        commit([f"videos/ep{n:02d}.mp4", f"videos/ep{n:02d}.txt"], f"reel ep{n:02d}")
        print(f"ep{n:02d}: done")
