"""Turn jobs/<job>.json into audio/<job>/b<i>.wav (or .mp3 for Edge).
Job file: {"provider": "google" | "edge", "voice": "...", "rate": 1.0, "segments": ["text 1", "text 2", ...]}
Google: Cloud Text-to-Speech REST, Chirp 3: HD Bengali voice (free tier: 1M characters/month).
Edge:   Microsoft Edge read-aloud voice via edge-tts (no account; unofficial service, may change).
"""
import base64, json, os, sys, asyncio, requests

import glob


def do(job):
  spec = json.load(open(f"jobs/{job}.json", encoding="utf-8"))
  out = f"audio/{job}"; os.makedirs(out, exist_ok=True)
  prov = spec.get("provider", "google")

  if prov == "google":
      key = os.environ["GOOGLE_TTS_KEY"]
      voice = spec.get("voice", "bn-IN-Chirp3-HD-Charon")
      for i, text in enumerate(spec["segments"]):
          body = {"input": {"text": text},
                  "voice": {"languageCode": "bn-IN", "name": voice},
                  "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000, "speakingRate": spec.get("rate", 1.0)}}
          r = requests.post(f"https://texttospeech.googleapis.com/v1/text:synthesize?key={key}", json=body, timeout=60)
          if r.status_code != 200:
              sys.exit(f"Google TTS error {r.status_code}: {r.text[:300]}")
          open(f"{out}/b{i}.wav", "wb").write(base64.b64decode(r.json()["audioContent"]))
          print("ok", i, len(text))
  else:
      import edge_tts
      voice = spec.get("voice", "bn-IN-BashkarNeural")
      async def run():
          for i, text in enumerate(spec["segments"]):
              await edge_tts.Communicate(text, voice, rate=spec.get("edge_rate", "+0%")).save(f"{out}/b{i}.mp3")
              print("ok", i, len(text))
      asyncio.run(run())


for f in sorted(glob.glob("jobs/*.json")):
    job = os.path.splitext(os.path.basename(f))[0]
    if os.path.isdir(f"audio/{job}") and os.listdir(f"audio/{job}"):
        continue  # already voiced
    print("voicing", job); do(job)
