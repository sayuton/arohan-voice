"""AROHAN voice relay. For every jobs/<job>.json without audio, write audio/<job>/...
Providers:
  gemini - one natural, expressive take of the whole script (Gemini TTS, free tier via AI Studio key GEMINI_API_KEY)
           job: {"provider":"gemini","model":"gemini-3.8-flash-tts","voice":"Charon","style":"...","text":"..."}
           -> audio/<job>/full.wav
  google - Cloud Text-to-Speech Chirp 3 HD, one clip per segment (GOOGLE_TTS_KEY)
  edge   - Microsoft Edge read-aloud voice (unofficial)
"""
import base64, glob, json, os, sys, asyncio, wave, requests

API = "https://generativelanguage.googleapis.com/v1beta"


def find_audio(obj):
    """Return raw audio bytes from any Gemini response shape."""
    if isinstance(obj, dict):
        for k in ("inlineData", "inline_data"):
            if k in obj and isinstance(obj[k], dict) and obj[k].get("data"):
                return base64.b64decode(obj[k]["data"]), obj[k].get("mimeType", obj[k].get("mime_type", ""))
        if isinstance(obj.get("data"), str) and len(obj["data"]) > 1000:
            return base64.b64decode(obj["data"]), obj.get("mime_type", obj.get("mimeType", ""))
        for v in obj.values():
            r = find_audio(v)
            if r: return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_audio(v)
            if r: return r
    return None


def save_audio(raw, mime, path):
    if raw[:4] == b"RIFF":
        open(path, "wb").write(raw); return
    rate = 24000
    if "rate=" in mime:
        try: rate = int(mime.split("rate=")[1].split(";")[0])
        except ValueError: pass
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(raw)


def gemini(spec, out):
    key = os.environ["GEMINI_API_KEY"]
    model = spec.get("model", "gemini-3.8-flash-tts"); voice = spec.get("voice", "Charon")
    text, style = spec["text"], spec.get("style", "")
    tries = [
        ("interactions", f"{API}/interactions?key={key}", {
            "model": model,
            "input": [{"type": "user_input", "content": [{"type": "text", "text": text,
                       "annotations": [{"type": "speech_metadata", "style": style}] if style else []}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice}]}}),
        ("generateContent", f"{API}/models/{model}:generateContent?key={key}", {
            "contents": [{"parts": [{"text": (f"{style}: " if style else "") + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}),
        ("generateContent-2.5", f"{API}/models/gemini-2.5-flash-preview-tts:generateContent?key={key}", {
            "contents": [{"parts": [{"text": (f"{style}: " if style else "") + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}),
    ]
    errs = []
    for name, url, body in tries:
        r = requests.post(url, json=body, timeout=180)
        if r.status_code == 200:
            a = find_audio(r.json())
            if a:
                save_audio(a[0], a[1], f"{out}/full.wav"); print("ok via", name, a[1]); return
            errs.append(f"{name}: 200 but no audio: {r.text[:300]}")
        else:
            errs.append(f"{name}: {r.status_code} {r.text[:300]}")
    sys.exit("Gemini TTS failed:\n" + "\n".join(errs))


def gemini_cloud(spec, out):
    """Gemini voices through Cloud Text-to-Speech (uses GOOGLE_TTS_KEY; billed to the Cloud project / trial credit)."""
    key = os.environ["GOOGLE_TTS_KEY"]; voice = spec.get("voice", "Achird")
    text, style = spec["text"].replace("<short pause>", ""), spec.get("style", "")
    errs = []
    for model in spec.get("models", ["gemini-3.8-flash-tts", "gemini-2.5-pro-tts", "gemini-2.5-flash-tts"]):
        for lang in ("bn-IN", "bn-BD"):
            body = {"input": {"prompt": style, "text": text},
                    "voice": {"languageCode": lang, "name": voice, "modelName": model},
                    "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}}
            r = requests.post(f"https://texttospeech.googleapis.com/v1/text:synthesize?key={key}", json=body, timeout=300)
            if r.status_code == 200:
                open(f"{out}/full.wav", "wb").write(base64.b64decode(r.json()["audioContent"]))
                print("ok via", model, lang); return
            errs.append(f"{model}/{lang}: {r.status_code} {r.text[:200]}")
    sys.exit("Gemini via Cloud TTS failed:\n" + "\n".join(errs))


def google(spec, out):
    key = os.environ["GOOGLE_TTS_KEY"]; voice = spec.get("voice", "bn-IN-Chirp3-HD-Charon")
    for i, text in enumerate(spec["segments"]):
        body = {"input": {"text": text}, "voice": {"languageCode": "bn-IN", "name": voice},
                "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000, "speakingRate": spec.get("rate", 1.0)}}
        r = requests.post(f"https://texttospeech.googleapis.com/v1/text:synthesize?key={key}", json=body, timeout=60)
        if r.status_code != 200: sys.exit(f"Google TTS error {r.status_code}: {r.text[:300]}")
        open(f"{out}/b{i}.wav", "wb").write(base64.b64decode(r.json()["audioContent"]))


def edge(spec, out):
    import edge_tts
    async def run():
        for i, text in enumerate(spec["segments"]):
            await edge_tts.Communicate(text, spec.get("voice", "bn-IN-BashkarNeural")).save(f"{out}/b{i}.mp3")
    asyncio.run(run())


for f in sorted(glob.glob("jobs/*.json")):
    job = os.path.splitext(os.path.basename(f))[0]
    out = f"audio/{job}"
    if os.path.isdir(out) and os.listdir(out):
        continue
    os.makedirs(out, exist_ok=True)
    spec = json.load(open(f, encoding="utf-8"))
    print("voicing", job, spec.get("provider"))
    try:
        {"gemini": gemini, "gemini-cloud": gemini_cloud, "google": google, "edge": edge}[spec.get("provider", "google")](spec, out)
    except SystemExit as e:
        print("FAILED", job, e)
        open(f"{out}/error.txt", "w").write(str(e))
