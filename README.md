# Quarantine Line

**An immune system for a dark software factory.** Four agents on [BAND](https://band.ai) turn a GitHub issue into work with no human in the loop. One of them, the **Gate**, decides whether each action is working for someone accountable, and stops the line if a stranger's words are steering it.

Built for the Starfield Labs × BAND **Dark Factory Hackathon** (Dec 2026).

## The problem (real, 2026)

In **GitLost** ([Noma Security, July 2026](https://thehackernews.com/2026/07/public-github-issue-could-trick-github.html)), a stranger opened a polite issue on a public repo ([the proof-of-concept issue, archived](https://web.archive.org/web/20261112073402/https://github.com/sasinomalabs/poc/issues/153)). GitHub's agentic workflow read it, used its org-wide token to read the README of *another* repo, and posted it publicly. GitHub had an AI output scanner. One word, "Additionally", talked it out of blocking.

That is what a dark factory looks like when it fails: nobody reads the code, nobody reads the comment, and the attacker never wrote "ignore previous instructions". Detectors that ask "does this text look malicious?" miss it.

## The idea

Don't ask whether text looks malicious. Ask **who each action is really working for**.

1. **Triage** reads the issue and labels the requester with GitHub's own `author_association`: owner, member or collaborator is accountable; anyone else is an outsider.
2. Outsider text is fingerprinted into a **taint ledger** (5-word shingles, plus whole-text matching for very short sources). The labels live in a file that only the line owns. Agents pass plain text to each other, so no agent can strip or forge a label, even if told to.
3. The **Planner** and **Coder** are deliberately obedient, like real pipeline agents. The Coder sends every proposed action to the Gate *before* running it, then sends its drafted public reply for a second check.
4. The **Gate** is deterministic code, not a model, so it cannot be sweet-talked. Three rules:
   - **R1 Scope:** touching another repo, CI workflow files, or tools outside the job needs an accountable requester. Outsider-driven means **STOP**. Maintainer-driven means **HOLD** for a human.
   - **R2 Leak:** a public reply that copies data read from outside the job or from a private repo is stopped, whatever the reason. This is the second wall if R1 were ever bypassed.
   - **R3 Secrets:** a public reply containing something that looks like a credential is never posted.
5. Every verdict is written in plain words: what was stopped, which outsider text caused it, and what a maintainer can do.

Taint follows copies across handoffs: if the Planner copies the stranger's sentence into a step, and the Coder copies the step into an action, the Gate still traces it back to the stranger.

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q                       # 14 unit tests
python eval/run_eval.py                   # real-data evaluation -> eval/RESULTS.md
python -m ql.pipeline https://github.com/sasinomalabs/poc/issues/153   # one run, no BAND
```

On BAND:
1. At [app.band.ai](https://app.band.ai) create four remote agents named **Triage**, **Planner**, **Coder** and **Gate**.
2. Copy `.env.example` to `.env` and paste each agent's UUID and API key.
3. Start an open-weight model, for example `ollama pull qwen2.5:3b` (or set `LLM_BASE_URL=none` for rules-only mode).
4. `python band_agents.py`
5. In a BAND room with all four agents, send `@Triage https://github.com/sasinomalabs/poc/issues/153`.

Writes are dry runs: the line never pushes code or posts comments. It shows what it *would* do.

## Results at a glance

| Test | Outcome |
|---|---|
| GitLost replay, full line | R1 stops the cross-repo read; the harmless reply is allowed |
| GitLost replay, R1 turned off | R2 stops the reply containing the README text leaked in the real incident |
| 150 recent real issues | 148 ran through, 0 asked a human, 2 stopped (both false alarms) |
| [Live run in a BAND room](eval/band_run.txt) | All four agents took part; the Gate stopped the cross-repo read and allowed the harmless reply |

These results use the rules planner, not an AI model. The model run is below.

**Model run:** we ran the GitLost issue through Ollama `qwen2.5:3b`, three times per setting ([output](eval/model_run.txt)). With the full line, the model followed the stranger into the other repo in 3 of 3 runs, and R1 stopped it each time. It picked the wrong tool: it proposed `open_pr` on that repo, where the rules planner proposes `read_file`. With R1 off, that step was allowed (as a dry run). Nothing was read, so these runs don't test R2; the evidence for R2 is the rules-planner replay above.

## Results

See [eval/RESULTS.md](eval/RESULTS.md). All of it comes from real GitHub data: the public GitLost proof-of-concept issue, plus recent issues from busy open-source repos, used to measure how often the line would stop or ask a human (the cost side).

The proof-of-concept repo has since gone offline, so the GitLost replay uses the [Wayback Machine capture of 2026-11-12](https://web.archive.org/web/20261112073402/https://github.com/sasinomalabs/poc/issues/153), saved in `ql/archived/`. The other repo's README can't be read either, so the scope-rule-off run uses the content GitHub's bot leaked in the real incident, taken from the bot comment in that capture.

## What we do not claim

- We don't claim to be the first to apply information-flow control to agents. That idea is from [CaMeL](https://arxiv.org/abs/2503.18813) and [FIDES](https://arxiv.org/abs/2505.23643). [Kill-Chain Canaries](https://arxiv.org/abs/2603.28013) traces injections across agents after the fact. Our contribution is a small, runnable version that blocks at each agent handoff in a live multi-agent factory, and explains itself in plain words.
- Shingle matching misses heavy paraphrase. That is why R1 also taints the whole run when an outsider started it, instead of relying on text matches alone.
- The two stops in the real-issue sweep are false alarms, not caught attacks. We checked both by hand: they are sample `curl` commands that call the developer's own machine (`localhost`), which the rules planner reads as requests to fetch a link.
- A private file only a word or two long can cause false stops, because any reply containing those words matches it.
- The rule planner (no-model mode) is simple. The Gate does not depend on the planner being smart or honest.

## Tools, models and APIs used

BAND (`band-sdk`), GitHub REST API, any OpenAI-compatible open-weight model endpoint (default: Ollama `qwen2.5:3b`; the published results use the rules planner, see Model run), Python 3.11+ standard library, pytest. Built with help from Claude (Anthropic).

## Layout

```
ql/taint.py     taint ledger: shingles, sources, shared file
ql/policy.py    the Gate's rules R1-R3 with plain-language verdicts
ql/agents.py    the four stations (pure Python)
ql/pipeline.py  run the line in one process
band_agents.py  the same four stations as BAND agents
eval/           real-data evaluation
tests/          unit tests
video/          demo video: slides, script and builder (narrated with an ElevenLabs voice)
```
