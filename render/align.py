"""Split one natural take (full.wav) into per-beat clips by matching pauses to expected beat lengths."""
import re, subprocess, os


def silences(wav, noise="-38dB", d=0.22):
    out = subprocess.run(["ffmpeg", "-i", wav, "-af", f"silencedetect=noise={noise}:d={d}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
    du = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", out)]
    return [(s, dd) for s, dd in zip(st, du)]


def duration(wav):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", wav],
                                capture_output=True, text=True).stdout)


def split(full, texts, out_dir):
    total = duration(full); sil = silences(full)
    w = [max(1, len(t)) for t in texts]; W = sum(w)
    cum = []; c = 0
    for x in w[:-1]:
        c += x; cum.append(c / W * total)
    cands = [(s + dd / 2, dd) for s, dd in sil if 0.5 < s < total - 0.5]
    K, N = len(cum), len(cands)
    if N < K:
        bounds = cum
    else:
        INF = 1e18
        # dp[k][j]: best cost placing boundary k at candidate j
        dp = [[INF] * N for _ in range(K)]; bk = [[-1] * N for _ in range(K)]
        cost = lambda k, j: abs(cands[j][0] - cum[k]) - 1.5 * cands[j][1]
        for j in range(N): dp[0][j] = cost(0, j)
        for k in range(1, K):
            best, bi = INF, -1
            for j in range(N):
                if j >= 1 and dp[k - 1][j - 1] < best: best, bi = dp[k - 1][j - 1], j - 1
                if bi >= 0: dp[k][j] = best + cost(k, j); bk[k][j] = bi
        j = min(range(N), key=lambda j: dp[K - 1][j]); idx = [j]
        for k in range(K - 1, 0, -1):
            j = bk[k][j]; idx.append(j)
        bounds = [cands[i][0] for i in reversed(idx)]
    edges = [0.0] + bounds + [total]
    os.makedirs(out_dir, exist_ok=True); files = []
    for i in range(len(texts)):
        p = os.path.join(out_dir, f"b{i}.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", full, "-ss", f"{edges[i]:.3f}", "-to", f"{edges[i+1]:.3f}", p], check=True)
        files.append(p)
    return files, edges
