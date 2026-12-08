"""Render one AROHAN reel from an episode JSON.
python3 build.py episodes/ep15.json out/ep15.mp4 [--preview-frames 30,200,600]
"""
import json, sys, os, subprocess, wave, math, base64, threading, http.server, socketserver, functools, shutil
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import tts
except Exception:
    tts = None

FPS, SR = 30, 44100
GAP = 0.22          # pause between beats (s)
LEAD = 0.25         # silence before first word
MUTE_VOICE = "--mute-voice" in sys.argv
MAX_SEC = float(sys.argv[sys.argv.index("--max-seconds") + 1]) if "--max-seconds" in sys.argv else None


def read_wav(p):
    with wave.open(p) as w:
        sr = w.getframerate(); x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    if sr != SR:
        n = int(len(x) * SR / sr); x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return x


def write_wav(p, x, ch=1):
    x = np.clip(x, -1, 1); d = (x * 32767).astype(np.int16)
    with wave.open(p, "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(SR); w.writeframes(d.tobytes())


def chunk_text(text, size=5):
    ws = text.split(); return [" ".join(ws[i:i + size]) for i in range(0, len(ws), size)]


def music(dur, bpm=100):
    """Upbeat lo-fi bed: kick, clap, hats, warm chords (D: I-V-vi-IV), bass."""
    t = np.arange(int(dur * SR)) / SR; out = np.zeros_like(t); rng = np.random.default_rng(5)
    beat = 60 / bpm; f = lambda m: 440 * 2 ** ((m - 69) / 12)
    chords = [[62, 66, 69], [57, 61, 64], [59, 62, 66], [55, 59, 62]]
    def add(i0, sig):
        i0 = int(i0 * SR)
        if i0 >= len(out): return
        out[i0:i0 + len(sig)] += sig[: len(out) - i0]
    kt = np.arange(int(0.35 * SR)) / SR
    kick = 0.55 * np.sin(2 * np.pi * (50 + 90 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 9)
    ct = np.arange(int(0.2 * SR)) / SR; clap = 0.18 * rng.standard_normal(len(ct)) * np.exp(-ct * 25)
    ht = np.arange(int(0.05 * SR)) / SR; hat = 0.05 * rng.standard_normal(len(ht)) * np.exp(-ht * 90)
    hat = np.diff(np.concatenate([[0], hat]))
    nb = int(dur / beat) + 1
    for k in range(nb):
        s0 = k * beat
        if k % 4 in (0, 2): add(s0, kick)
        if k % 4 in (1, 3): add(s0, clap)
        add(s0, hat * 3); add(s0 + beat / 2, hat * 2)
        if k % 2 == 0:
            ch = chords[(k // 4) % 4]; ct2 = np.arange(int(beat * 2 * SR)) / SR
            env = np.minimum(1, ct2 / 0.05) * np.exp(-ct2 * 1.2)
            sig = sum(np.sin(2 * np.pi * f(m) * ct2) + 0.3 * np.sin(2 * np.pi * f(m) * 2 * ct2) for m in ch) * 0.045 * env
            bass = 0.16 * np.sin(2 * np.pi * f(ch[0] - 24) * ct2) * np.exp(-ct2 * 2.5)
            add(s0, sig + bass)
    fade = np.minimum(1, t / 0.6) * np.minimum(1, (dur - t) / 1.5)
    return out * fade


def boom(n=1.2):
    t = np.arange(int(n * SR)) / SR
    return 0.7 * np.sin(2 * np.pi * (40 + 60 * np.exp(-t * 12)) * t) * np.exp(-t * 3.5)


def riser(n=1.0):
    t = np.arange(int(n * SR)) / SR; rng = np.random.default_rng(9)
    return 0.12 * rng.standard_normal(len(t)) * (t / n) ** 2 + 0.06 * np.sin(2 * np.pi * (300 + 900 * t / n) * t) * (t / n)


def pop(n=0.12):
    t = np.arange(int(n * SR)) / SR
    return 0.25 * np.sin(2 * np.pi * (900 - 500 * t / n) * t) * np.exp(-t * 40)


def whoosh(n=0.5):
    t = np.arange(int(n * SR)) / SR; rng = np.random.default_rng(3)
    noise = rng.standard_normal(len(t)); env = np.sin(np.pi * t / n) ** 2
    a = 0.02 + 0.3 * (t / n); y = np.zeros_like(noise); acc = 0.0
    for i in range(len(noise)):
        acc += a[i] * (noise[i] - acc); y[i] = acc
    return y * env * 0.35


def ding(f=1320, n=0.7):
    t = np.arange(int(n * SR)) / SR
    return 0.18 * np.exp(-t * 6) * (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(2 * np.pi * f * 2.01 * t))


def build(ep_path, out_path, preview=None):
    ep = json.load(open(ep_path, encoding="utf-8"))
    name = os.path.splitext(os.path.basename(ep_path))[0]
    work = os.path.join(HERE, "work", name); os.makedirs(work, exist_ok=True)
    voice = ep.get("voice", {"rate": 180, "pitch": 40})
    # 1. voice per beat
    segs, beats, t = [], [], LEAD
    prov = os.environ.get("AROHAN_VOICE_PROVIDER", voice.get("provider", "espeak"))
    relay_files = None
    vdir = os.environ.get("AROHAN_VOICE_DIR")
    natural = False
    if vdir and os.path.exists(os.path.join(vdir, "full.wav")):
        import align
        relay_files, _ = align.split(os.path.join(vdir, "full.wav"), [bb["sub"].replace("*", "") for bb in ep["beats"]], os.path.join(work, "split"))
        natural = True
    elif vdir:
        relay_files = [os.path.join(vdir, f) for f in sorted(os.listdir(vdir), key=lambda x: int(x[1:].split(".")[0]))]
    gap = 0.0 if natural else GAP
    if prov in ("google", "edge"):
        import relay
        from ttsnorm import norm
        segs_text = [b.get("tts", norm(b["sub"])) for b in ep["beats"]]
        relay_files = relay.synth(f"{name}-{int(__import__('time').time())}", segs_text, os.path.join(work, "relay"), prov, voice.get("name"), voice.get("speed", 1.0))
    for i, b in enumerate(ep["beats"]):
        wp = os.path.join(work, f"b{i}.wav")
        if relay_files:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", relay_files[i], "-af", f"atempo={os.environ.get('AROHAN_TEMPO', '1.0')}", "-ac", "1", "-ar", str(SR), wp], check=True)
        else:
            from ttsnorm import norm as _n
            tts.synth(b.get("say", _n(b["sub"])), wp, voice["rate"], voice["pitch"])
        x = read_wav(wp)
        nz = np.where(np.abs(x) > 0.01)[0]
        if len(nz) and not natural: x = x[max(0, nz[0] - 200): nz[-1] + 2000]
        d = len(x) / SR
        sub = b["sub"] if "sub" in b else b["say"]; chunks = chunk_text(sub, b.get("chunk", 5))
        L = sum(len(c) for c in chunks); cs = t; cl = []
        for c in chunks:
            cd = d * len(c) / L; cl.append({"s": round(cs, 3), "e": round(cs + cd + (0.25 if c is chunks[-1] else 0), 3), "text": c}); cs += cd
        beats.append({"kind": b["kind"], "start": round(t, 3), "end": round(t + d + gap, 3), "card": b.get("card"), "chunks": cl})
        segs.append((t, x)); t += d + gap
    total = t + 1.6
    # close card stays to the end
    for k, b in enumerate(beats):
        if b["kind"] == "close":
            b["end"] = round(total + 1, 3)
    for k in range(len(beats) - 1):
        if beats[k]["kind"] != "close": beats[k]["end"] = beats[k + 1]["start"]
    # 2. voice track + envelope
    vt = np.zeros(int(total * SR))
    for s, x in segs:
        i0 = int(s * SR); vt[i0:i0 + len(x)] += x[: len(vt) - i0]
    nf = int(total * FPS); env = np.zeros(nf)
    hop = SR // FPS
    for f in range(nf):
        w = vt[f * hop:(f + 1) * hop]
        env[f] = math.sqrt(float(np.mean(w ** 2))) if len(w) else 0
    env = env / (np.percentile(env[env > 0], 95) if np.any(env > 0) else 1)
    env = np.clip(env, 0, 1)
    envS = np.convolve(env, np.ones(9) / 9, mode="same")
    closeStart = next(b["start"] for b in beats if b["kind"] == "close")
    tl = {"episode": ep["n"], "total": round(total, 3), "question": ep.get("question"), "beats": beats, "env": [round(v, 3) for v in env], "envS": [round(v, 3) for v in envS], "closeStart": closeStart}
    json.dump(tl, open(os.path.join(work, "timeline.json"), "w", encoding="utf-8"), ensure_ascii=False)
    # 3. audio mix: processed voice + music + sfx
    write_wav(os.path.join(work, "voice_raw.wav"), vt * 0.9)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", os.path.join(work, "voice_raw.wav"), "-af",
                    ("highpass=f=80,acompressor=threshold=-20dB:ratio=2.5" if relay_files else "highpass=f=90,lowpass=f=7500,equalizer=f=220:t=q:w=1:g=3,equalizer=f=3000:t=q:w=1:g=2,aecho=0.85:0.5:35:0.12,acompressor=threshold=-20dB:ratio=3"),
                    "-ar", str(SR), "-ac", "1", os.path.join(work, "voice.wav")], check=True)
    v = read_wav(os.path.join(work, "voice.wav"))
    bed = music(total)
    sfx = np.zeros(len(bed))
    def place(sec, sig):
        i0 = int(max(0, sec) * SR)
        if i0 < len(sfx): sfx[i0:i0 + len(sig)] += sig[: len(sfx) - i0]
    place(0.0, boom())
    pts = [b for b in beats if b["kind"] == "point"]
    if pts: place(pts[0]["start"] - 1.0, riser())
    for b in beats:
        if b["kind"] != "hook": place(b["start"] + 0.35, pop())
        i0 = int(max(0, b["start"] - 0.25) * SR); w = whoosh(); sfx[i0:i0 + len(w)] += w[: len(sfx) - i0]
        if b["card"]:
            i1 = int((b["start"] + 0.35) * SR); dg = ding(1568 if b["kind"] == "hook" else 1320); sfx[i1:i1 + len(dg)] += dg[: len(sfx) - i1]
    n = min(len(v), len(bed)); vv = np.zeros(len(bed)); vv[:n] = v[:n]
    duck = np.convolve(np.abs(vv) > 0.02, np.ones(SR // 5) / (SR // 5), mode="same")
    mix = vv * (0.0 if MUTE_VOICE else 1.0) + bed * (0.6 - 0.32 * duck * (0 if MUTE_VOICE else 1)) + sfx
    mix = mix / max(1e-6, np.max(np.abs(mix))) * 0.89
    write_wav(os.path.join(work, "mix.wav"), mix)
    # 4. frames via headless Chromium
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=HERE)
    handler.log_message = lambda *a: None
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler); port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        pg = br.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("console", lambda m: print("[page]", m.text) if m.type in ("error","warning") else None); pg.on("pageerror", lambda e: print("[pageerror]", e))
        pg.goto(f"http://127.0.0.1:{port}/scene.html"); pg.wait_for_function("window.setup !== undefined")
        pg.evaluate("tl => window.setup(tl)", tl)
        if preview:
            for f in preview:
                url = pg.evaluate(f"window.renderFrame({f})")
                open(os.path.join(work, f"preview_{f}.jpg"), "wb").write(base64.b64decode(url.split(",")[1]))
            br.close(); httpd.shutdown(); return work
        tmp = os.path.join(work, "video.tmp.mp4")
        ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
        nf_r = min(nf, int(MAX_SEC * FPS)) if MAX_SEC else nf
        for f in range(nf_r):
            url = pg.evaluate(f"window.renderFrame({f})")
            ff.stdin.write(base64.b64decode(url.split(",")[1]))
            if f % 150 == 0: print(f"frame {f}/{nf_r}", flush=True)
        ff.stdin.close(); assert ff.wait() == 0
        br.close()
    httpd.shutdown()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmpo = out_path[:-4] + ".tmp.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-i", os.path.join(work, "mix.wav"), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", tmpo], check=True)
    os.replace(tmpo, out_path)
    print("done", out_path, f"{total:.1f}s")
    return out_path


if __name__ == "__main__":
    prev = None
    if "--preview-frames" in sys.argv:
        prev = [int(x) for x in sys.argv[sys.argv.index("--preview-frames") + 1].split(",")]
    build(sys.argv[1], sys.argv[2], prev)
