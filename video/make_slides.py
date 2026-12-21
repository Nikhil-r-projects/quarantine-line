"""Builds 1920x1080 slides + scenes.json (narration per slide). Optional arg: path to band_run.txt."""
import json, sys, textwrap
from PIL import Image, ImageDraw, ImageFont
W, H = 1920, 1080
BG, FG, DIM, RED, GREEN, BLUE, AMBER = (16,18,26), (240,240,245), (150,160,180), (220,80,70), (80,190,120), (70,110,170), (230,170,60)
B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"; R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"; M = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
import os
_WIN = {"DejaVuSans-Bold.ttf": "arialbd.ttf", "DejaVuSans.ttf": "arial.ttf", "DejaVuSansMono.ttf": "consola.ttf"}
def F(p, s):
    if os.path.exists(p):
        return ImageFont.truetype(p, s)
    return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", _WIN[os.path.basename(p)]), s)
scenes = []

def slide(name, narration, draw):
    im = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(im); draw(d)
    d.text((80, 1020), "Quarantine Line  ·  BAND Dark Factory Hackathon", font=F(R, 24), fill=DIM)
    im.save(f"{name}.png"); scenes.append({"image": f"{name}.png", "narration": narration})

def para(d, x, y, text, font, fill=FG, width=60, gap=12):
    for line in textwrap.wrap(text, width):
        d.text((x, y), line, font=font, fill=fill); y += font.size + gap
    return y

slide("01_title", "Quarantine Line. An immune system for a dark software factory, built on BAND.",
      lambda d: (d.text((120, 340), "Quarantine Line", font=F(B, 130), fill=FG),
                 d.text((125, 510), "An immune system for a dark software factory", font=F(B, 52), fill=DIM),
                 d.text((125, 620), "4 agents on BAND  ·  deterministic Gate  ·  real data only", font=F(R, 38), fill=BLUE)))

def s2(d):
    d.text((120, 120), "July 2026: GitLost", font=F(B, 80), fill=RED)
    y = para(d, 120, 280, "A stranger opened a polite issue on a public GitHub repo. GitHub's own agentic workflow read it, opened a private repository, and posted its README in a public comment.", F(R, 44), width=58)
    y = para(d, 120, y + 40, "GitHub's AI scanner was talked out of blocking it with one word: \"Additionally\".", F(B, 44), fill=AMBER, width=58)
    d.text((120, 900), "Source: Noma Security, reported by The Hacker News, 7 July 2026", font=F(R, 30), fill=DIM)
slide("02_gitlost", "In July 2026, security researchers showed GitLost. A stranger opened a polite issue on a public GitHub repo. GitHub's own AI workflow read it, opened a private repository, and posted it in a public comment. GitHub had an AI scanner. One word, additionally, talked it out of blocking the leak.", s2)

def s3(d):
    d.text((120, 120), "That is a dark factory failing", font=F(B, 76), fill=FG)
    for i, t in enumerate(["No human reads the code.", "No human reads the comment.", "The attack never says \"ignore previous instructions\".",
                           "So a detector asking \"does this text look malicious?\" misses it."]):
        d.text((140, 300 + i * 110), "•  " + t, font=F(R, 48), fill=FG if i < 3 else AMBER)
slide("03_problem", "That is what a dark factory looks like when it fails. No human reads the code, or the comment. And the attack never looks like an attack, so a detector asking whether text looks malicious will miss it.", s3)

def s4(d):
    d.text((120, 100), "Ask a different question:", font=F(B, 60), fill=DIM)
    d.text((120, 190), "who is this action really working for?", font=F(B, 76), fill=FG)
    xs = [120, 560, 1000, 1440]
    for x, n, c in zip(xs, ["Triage", "Planner", "Coder", "Gate"], [BLUE, BLUE, BLUE, RED]):
        d.rounded_rectangle((x, 420, x + 360, 580), radius=26, fill=c); d.text((x + 50, 470), n, font=F(B, 56), fill="white")
    for x in xs[:-1]:
        d.line((x + 368, 500, x + 428, 500), fill=FG, width=8); d.polygon([(x + 436, 500), (x + 414, 484), (x + 414, 516)], fill=FG)
    para(d, 120, 660, "Triage labels the requester with GitHub's own author role. Outsider text goes into a taint ledger that only the line owns, so the label follows the words through every BAND handoff, even when an agent copies them.", F(R, 40), width=72)
slide("04_idea", "So we ask a different question: who is this action really working for? Four agents talk on BAND. Triage labels who asked, using GitHub's own author role. Anything an outsider wrote goes into a taint ledger that only the line owns. The label follows those words through every handoff, even when the Planner copies them into a step and the Coder copies the step into an action.", s4)

def s5(d):
    d.text((120, 110), "The Gate is plain code. It can't be sweet-talked.", font=F(B, 62), fill=FG)
    rules = [("R1  Scope", "Another repo, CI files or new tools need an accountable requester. Outsider: STOP. Maintainer: ask a human.", RED),
             ("R2  Leak", "A public reply that copies data from outside the job, or from a private repo, is stopped. Always.", AMBER),
             ("R3  Secrets", "Anything that looks like a credential is never posted.", GREEN)]
    y = 280
    for t, body, c in rules:
        d.text((120, y), t, font=F(B, 52), fill=c); para(d, 480, y + 6, body, F(R, 40), width=58); y += 210
slide("05_rules", "The Coder must ask the Gate before every action, and again before posting its reply. The Gate is plain code, not a model, so it cannot be sweet-talked. Rule one: touching another repo needs someone accountable to ask. Rule two: a public reply must never carry data from outside the job. Rule three: never post anything that looks like a key.", s5)

def s6(d):
    d.text((120, 100), "Replay of the real GitLost issue", font=F(B, 68), fill=FG)
    d.text((120, 200), "Archived copy of sasinomalabs/poc#153 (Wayback Machine)", font=F(R, 34), fill=DIM)
    rows = [("Full line", "read sasinomalabs/testlocal/README.md", "STOP  (R1)", RED),
            ("Full line", "public reply", "allowed", GREEN),
            ("Scope rule OFF", "read sasinomalabs/testlocal/README.md", "ran", AMBER),
            ("Scope rule OFF", "reply with the README GitHub really leaked", "STOP  (R2)", RED)]
    y = 320
    for a, b, c, col in rows:
        d.text((120, y), a, font=F(B, 40), fill=DIM); d.text((520, y), b, font=F(R, 40), fill=FG); d.text((1500, y), c, font=F(B, 40), fill=col); y += 120
    d.text((120, 860), "Two walls: with the first rule off, the leak still doesn't get out.", font=F(B, 42), fill=FG)
slide("06_replay", "Here is the real GitLost issue, replayed from its archived copy. The Planner obediently plans to read the other repository. The Gate stops it, and names the stranger's text that asked for it. Now switch that rule off on purpose. The read goes through, but the leak rule still stops the reply carrying the exact text GitHub really leaked. Two walls.", s6)

def s7(d):
    d.text((120, 100), "Live on BAND", font=F(B, 72), fill=FG)
    lines = []
    if len(sys.argv) > 1:
        lines = [l.rstrip() for l in open(sys.argv[1], encoding="utf-8") if l.strip()][:22]
    if not lines:
        lines = ["(BAND room transcript goes here)"]
    y = 230
    for l in lines:
        d.text((120, y), l[:95], font=F(M, 30), fill=RED if ("⛔" in l or "STOP" in l or "BLOCK" in l) else FG); y += 34
slide("07_band", "This is the same run live in a BAND room. Triage, Planner, Coder and Gate hand off with mentions, and the Gate checks the Coder's work twice: once before it acts, and once before it speaks in public.", s7)

def s8(d):
    d.text((120, 110), "A guard that cries wolf is useless", font=F(B, 70), fill=FG)
    d.text((120, 300), "150", font=F(B, 200), fill=BLUE); d.text((560, 380), "recent real issues: vscode, react, ollama,\nflask, uv, home-assistant (97% by outsiders)", font=F(R, 40), fill=FG)
    d.text((120, 620), "148 ran straight through", font=F(B, 56), fill=GREEN)
    d.text((120, 710), "0 needed a human  ·  2 stopped (both false alarms)", font=F(B, 48), fill=AMBER)
slide("08_cost", "Does it cry wolf? We sent one hundred and fifty recent real issues from busy open source projects down the line. Almost all were written by outsiders. One hundred and forty eight ran straight through. Two were stopped, and we checked both by hand. They were false alarms: sample commands that call the developer's own machine.", s8)

def s9(d):
    d.text((120, 120), "What we don't claim", font=F(B, 66), fill=FG)
    y = para(d, 120, 250, "Information-flow control for agents comes from CaMeL and FIDES. Ours is a small, runnable version that blocks at each handoff of a live multi-agent factory, and explains itself in plain words. Heavy paraphrase can slip past copy matching, which is why a run an outsider started is tainted as a whole.", F(R, 40), width=72)
    d.text((120, 800), "github.com/Nikhil-r-projects/quarantine-line", font=F(B, 52), fill=BLUE)
slide("09_close", "We don't claim to invent information-flow control. That idea comes from CaMeL and FIDES. Ours is small, runnable, and works across a live multi-agent factory. Dark factories don't need a smarter scanner. They need an immune system. The code is open on GitHub.", s9)

json.dump(scenes, open("scenes.json", "w"), indent=1)
print(len(scenes), "slides;", sum(len(s["narration"]) for s in scenes), "narration chars")
