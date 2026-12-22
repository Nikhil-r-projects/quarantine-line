"""Builds demo.mp4 + demo.srt from slides.html and script.json.  python build_video.py [--stills]
Each line in script.json is spoken as step N of its slide; ElevenLabs timestamps decide when that step appears.
Needs ELEVENLABS_API_KEY in ../.env, Chrome, and: pip install playwright imageio-ffmpeg"""
import base64, json, os, subprocess, sys, urllib.request
from playwright.sync_api import sync_playwright
import imageio_ffmpeg
HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
FF, FPS, ANIM, LEAD, TAIL = imageio_ffmpeg.get_ffmpeg_exe(), 30, 12, 0.45, 0.55
VOICE = os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")  # Sarah
script = json.load(open("script.json", encoding="utf-8"))
texts = [" ".join(l for l in s if l) for s in script]
os.makedirs("build", exist_ok=True)


def speak(i):
    path = f"build/{i:02d}.json"
    if os.path.exists(path) and json.load(open(path, encoding="utf-8"))["text"] == texts[i]:
        return json.load(open(path, encoding="utf-8"))
    key = next(l.split("=", 1)[1].strip() for l in open("../.env", encoding="utf-8") if l.startswith("ELEVENLABS_API_KEY="))
    body = {"text": texts[i], "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.42, "similarity_boost": 0.8, "style": 0.2, "use_speaker_boost": True}}
    if i: body["previous_text"] = texts[i - 1]
    if i + 1 < len(texts): body["next_text"] = texts[i + 1]
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE}/with-timestamps?output_format=mp3_44100_128",
                                 json.dumps(body).encode(), {"xi-api-key": key, "Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=120))
    d = {"text": texts[i], "audio": r["audio_base64"], "starts": r["alignment"]["character_start_times_seconds"],
         "ends": r["alignment"]["character_end_times_seconds"]}
    json.dump(d, open(path, "w", encoding="utf-8"))
    return d


def stamp(t):
    ms = round(t * 1000); return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"


with sync_playwright() as p:
    page = p.chromium.launch(channel="chrome").new_page(viewport={"width": 1920, "height": 1080})
    page.goto("file:///" + HERE.replace("\\", "/") + "/slides.html"); page.evaluate("document.fonts.ready")
    assert page.evaluate("steps") == [len(s) - 1 for s in script], page.evaluate("steps")
    print("overflow:", page.evaluate("overflow()"))
    if "--stills" in sys.argv:
        for i in range(len(script)):
            page.evaluate("([i])=>show(i,9,1)", [i]); page.screenshot(path=f"build/still_{i:02d}.png")
        sys.exit()
    frames, srt, t0, wavs = [], [], 0.0, []
    for i, lines in enumerate(script):
        a = speak(i); mp3 = f"build/{i:02d}.mp3"; open(mp3, "wb").write(base64.b64decode(a["audio"]))
        total = round((LEAD + a["ends"][-1] + TAIL) * FPS); at, pos = [0], 0
        for k, l in enumerate(lines):
            if l:
                s = LEAD + a["starts"][pos]; e = LEAD + a["ends"][pos + len(l) - 1]; pos += len(l) + 1
                srt.append((t0 + s, t0 + e, l.replace("Band", "BAND").replace("Camel", "CaMeL").replace("Fides", "FIDES").replace("dot env file", ".env file")))
                if k: at.append(max(round((s - 0.12) * FPS), at[-1] + ANIM))
        for k, f in enumerate(at):
            end = at[k + 1] if k + 1 < len(at) else total
            for n in range(ANIM):
                name = f"build/f_{i:02d}_{k}_{n:02d}.jpg"
                if not os.path.exists(name):  # frames are reused between builds; delete a scene's f_NN_* after changing its slide
                    page.evaluate("([i,k,p])=>show(i,k,p)", [i, k, (n + 1) / ANIM]); page.screenshot(path=name, type="jpeg", quality=95)
                frames.append((name, 1 if n < ANIM - 1 else end - f - ANIM + 1))
        wav = f"build/{i:02d}.wav"; wavs.append(wav)
        subprocess.run([FF, "-v", "error", "-y", "-i", mp3, "-af", f"adelay={int(LEAD*1000)}:all=1,apad", "-t", f"{total/FPS:.5f}", "-ar", "44100", "-ac", "2", wav], check=True)
        t0 += total / FPS
open("build/frames.txt", "w").write("".join(f"file '{n[6:]}'\nduration {c/FPS:.6f}\n" for n, c in frames) + f"file '{frames[-1][0][6:]}'\n")
open("build/wavs.txt", "w").write("".join(f"file '{w[6:]}'\n" for w in wavs))
open("demo.srt", "w", encoding="utf-8").write("".join(f"{n}\n{stamp(a)} --> {stamp(b)}\n{l}\n\n" for n, (a, b, l) in enumerate(srt, 1)))
subprocess.run([FF, "-v", "error", "-y", "-f", "concat", "-i", "build/frames.txt", "-f", "concat", "-i", "build/wavs.txt", "-vf", f"fps={FPS},format=yuv420p",
                "-af", "loudnorm=I=-15:TP=-1.5", "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-t", f"{t0:.3f}", "-movflags", "+faststart", "demo.mp4"], check=True)
print(f"demo.mp4 {t0:.1f}s, {sum(map(len, texts))} characters spoken")
