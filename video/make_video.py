"""Assemble the demo video: slides + ElevenLabs narration -> demo.mp4 (1920x1080, H.264/AAC).

  pip install imageio-ffmpeg pillow
  python make_slides.py ../eval/band_run.txt      # rebuild slides with the real BAND transcript
  python make_video.py                            # needs ELEVENLABS_API_KEY in ../.env or the environment

Optional: ELEVENLABS_VOICE_ID (default: first premade voice on the account), ELEVENLABS_MODEL (default eleven_multilingual_v2).
"""
import json, os, subprocess, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
for envf in (os.path.join(HERE, "..", ".env"), os.path.join(HERE, ".env")):
    if os.path.exists(envf):
        for line in open(envf, encoding="utf-8"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"'))
KEY = os.environ.get("ELEVENLABS_API_KEY") or sys.exit("Set ELEVENLABS_API_KEY in .env")
import imageio_ffmpeg
FF = imageio_ffmpeg.get_ffmpeg_exe()


def api(path, body=None):
    req = urllib.request.Request("https://api.elevenlabs.io" + path, data=json.dumps(body).encode() if body else None,
                                 headers={"xi-api-key": KEY, "Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=120)


def voice_id():
    if os.environ.get("ELEVENLABS_VOICE_ID"):
        return os.environ["ELEVENLABS_VOICE_ID"]
    vs = json.load(api("/v1/voices"))["voices"]
    pre = [v for v in vs if v.get("category") == "premade"] or vs
    print("voice:", pre[0]["name"])
    return pre[0]["voice_id"]


def main():
    os.chdir(HERE)
    scenes = json.load(open("scenes.json"))
    vid, model = voice_id(), os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")
    parts = []
    for i, s in enumerate(scenes):
        mp3 = f"narr_{i:02d}.mp3"
        if not os.path.exists(mp3):
            data = api(f"/v1/text-to-speech/{vid}?output_format=mp3_44100_128",
                       {"text": s["narration"], "model_id": model,
                        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}).read()
            open(mp3, "wb").write(data)
        seg = f"seg_{i:02d}.mp4"
        subprocess.run([FF, "-y", "-loop", "1", "-i", s["image"], "-i", mp3, "-af", "apad=pad_dur=0.7",
                        "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p", "-r", "30",
                        "-c:a", "aac", "-b:a", "192k", "-shortest", seg], check=True, capture_output=True)
        parts.append(seg); print("scene", i + 1, "done")
    open("list.txt", "w").write("".join(f"file '{p}'\n" for p in parts))
    subprocess.run([FF, "-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "demo.mp4"], check=True, capture_output=True)
    print("wrote", os.path.join(HERE, "demo.mp4"))


if __name__ == "__main__":
    main()
