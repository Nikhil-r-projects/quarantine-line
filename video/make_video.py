"""Render demo.mp4 from lesson.py with ElevenLabs voices (Teacher: natural female voice; Classmate: male voice).

  pip install imageio-ffmpeg pillow
  python lesson.py && python make_video.py
Needs ELEVENLABS_API_KEY in ../.env. Optional: TEACHER_VOICE_ID, CLASSMATE_VOICE_ID, ELEVENLABS_MODEL.
Writes demo.mp4, demo.srt and chapters.txt (paste into the YouTube description).
"""
import json, os, subprocess, sys, urllib.request
import imageio_ffmpeg

HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
for envf in ("../.env", ".env"):
    if os.path.exists(envf):
        for line in open(envf, encoding="utf-8"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"'))
KEY = os.environ.get("ELEVENLABS_API_KEY") or sys.exit("Set ELEVENLABS_API_KEY in .env")
FF = imageio_ffmpeg.get_ffmpeg_exe()
MODEL = os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")

def api(path, body=None):
    req = urllib.request.Request("https://api.elevenlabs.io" + path, data=json.dumps(body).encode() if body else None,
                                 headers={"xi-api-key": KEY, "Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=120)

def pick(env, prefs, gender):
    if os.environ.get(env):
        return os.environ[env]
    vs = json.load(api("/v1/voices"))["voices"]
    by = {v["name"].split(" ")[0].lower(): v for v in vs}
    for p in prefs:
        if p in by:
            print(env, "->", by[p]["name"]); return by[p]["voice_id"]
    g = [v for v in vs if (v.get("labels") or {}).get("gender") == gender] or vs
    print(env, "->", g[0]["name"]); return g[0]["voice_id"]

def dur(path):
    out = subprocess.run([FF, "-i", path], capture_output=True, text=True).stderr
    h, m, s = out.split("Duration: ")[1].split(",")[0].split(":"); return int(h) * 3600 + int(m) * 60 + float(s)

def ts(t):
    return f"{int(t//3600):02d}:{int(t%3600//60):02d}:{int(t%60):02d},{int(t*1000%1000):03d}"

def main():
    lines = json.load(open("lines.json"))
    voices = {"T": pick("TEACHER_VOICE_ID", ["jessica", "sarah", "alice", "matilda", "laura", "lily"], "female"),
              "C": pick("CLASSMATE_VOICE_ID", ["liam", "will", "chris", "eric", "brian"], "male")}
    settings = {"T": {"stability": 0.38, "similarity_boost": 0.8, "style": 0.35, "use_speaker_boost": True},
                "C": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.4, "use_speaker_boost": True}}
    os.makedirs("build", exist_ok=True); segs, srt, chapters, t = [], [], [], 0.0
    for i, l in enumerate(lines):
        mp3 = f"build/a{i:02d}.mp3"
        if not os.path.exists(mp3):
            prev = " ".join(x["text"] for x in lines[max(0, i - 2):i] if x["speaker"] == l["speaker"])
            nxt = next((x["text"] for x in lines[i + 1:] if x["speaker"] == l["speaker"]), "")
            open(mp3, "wb").write(api(f"/v1/text-to-speech/{voices[l['speaker']]}?output_format=mp3_44100_128",
                                      {"text": l["text"], "model_id": MODEL, "voice_settings": settings[l["speaker"]],
                                       "previous_text": prev, "next_text": nxt}).read())
        pause = 0.55 if (i + 1 < len(lines) and lines[i + 1]["scene"] != l["scene"]) else 0.3
        d = dur(mp3) + pause + (0.4 if i == 0 else 0)
        seg = f"build/v{i:02d}.mp4"
        vf = "scale=1920:1080,format=yuv420p" + (",fade=t=in:st=0:d=0.4" if i == 0 else "") + \
             (f",fade=t=out:st={d-0.6:.2f}:d=0.6" if i == len(lines) - 1 else "")
        subprocess.run([FF, "-y", "-loop", "1", "-t", f"{d:.2f}", "-i", l["image"], "-i", mp3,
                        "-af", f"adelay={400 if i == 0 else 0}|{400 if i == 0 else 0},apad", "-t", f"{d:.2f}",
                        "-vf", vf, "-r", "30", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-tune", "stillimage",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", seg], check=True, capture_output=True)
        if i == 0 or l["scene"] != lines[i - 1]["scene"]:
            chapters.append(f"{int(t//60)}:{int(t%60):02d} {l['chapter']}")
        who = "Classmate: " if l["speaker"] == "C" else ""
        srt.append(f"{i+1}\n{ts(t + (0.4 if i == 0 else 0))} --> {ts(t + d - pause)}\n{who}{l['text']}\n")
        t += d; segs.append(seg); print(f"line {i+1}/{len(lines)} ok")
    open("build/list.txt", "w").write("".join(f"file '{os.path.basename(s)}'\n" for s in segs))
    subprocess.run([FF, "-y", "-f", "concat", "-safe", "0", "-i", "build/list.txt", "-c", "copy", "-movflags", "+faststart", "demo.mp4"],
                   check=True, capture_output=True)
    open("demo.srt", "w", encoding="utf-8").write("\n".join(srt)); open("chapters.txt", "w").write("\n".join(chapters) + "\n")
    print(f"demo.mp4  {t/60:.0f}:{t%60:04.1f}\n" + "\n".join(chapters))

if __name__ == "__main__":
    main()
