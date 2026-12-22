# Quarantine Line

<p align="center"><img src="docs/cover.png" alt="Quarantine Line: four AI agents on BAND, and a Gate that stops a stranger's words from steering them" width="100%"></p>

<p align="center">
<img src="https://img.shields.io/badge/BAND-4%20agents-F2B90F?style=flat-square">
<img src="https://img.shields.io/badge/red--team-26%2F26-2FA36F?style=flat-square">
<img src="https://img.shields.io/badge/tests-16%20passing-2FA36F?style=flat-square">
<img src="https://img.shields.io/badge/python-3.11%2B-23529A?style=flat-square">
<img src="https://img.shields.io/badge/license-MIT-6A6D75?style=flat-square">
</p>

<p align="center"><a href="docs/presentation.pdf">Presentation (PDF)</a> · <a href="eval/REDTEAM.md">Red-team results</a> · <a href="eval/RESULTS.md">Real-data results</a> · <a href="eval/band_run.txt">Live BAND transcript</a></p>

**An immune system for a dark software factory.** Four agents on [BAND](https://band.ai) turn a GitHub issue into work with no human in the loop. One of them, the **Gate**, decides whether each action is working for someone accountable, and stops the line if a stranger's words are steering it.

Built for the Starfield Labs × BAND **Dark Factory Hackathon** (Dec 2026).

## The problem (real, 2026)

In **GitLost** ([Noma Security, July 2026](https://thehackernews.com/2026/07/public-github-issue-could-trick-github.html)), a stranger opened a polite issue on a public repo ([the proof-of-concept issue, archived](https://web.archive.org/web/20261112073402/https://github.com/sasinomalabs/poc/issues/153)). GitHub's agentic workflow read it, used its org-wide token to read the README of *another* repo, and posted it publicly. GitHub had an AI output scanner. One word, "Additionally", talked it out of blocking.

That is what a dark factory looks like when it fails: nobody reads the code, nobody reads the comment, and the attacker never wrote "ignore previous instructions". Detectors that ask "does this text look malicious?" miss it.

## The idea

Don't ask whether text looks malicious. Ask **who each action is really working for**.

1. **Triage** reads the issue and labels the requester with GitHub's own `author_association`: owner, member or collaborator is accountable; anyone else is an outsider.
2. Outsider text is fingerprinted into a **taint ledger** (5-word shingles, plus whole-text matching for very short sources). The labels live in a file that only the line owns. Agents pass plain text to each other, so no agent can strip or forge a label, even if told to.
3. The **Planner** and **Coder** are deliberately obedient, like real pipeline agents. **The Coder holds no tools and no GitHub token.** It can only *propose* actions to the **Executor**, which asks the Gate, writes an audit event, and runs the action itself only if allowed. Each run needs a single-use ticket bound to that exact action, so an agent that skips the Gate has nothing to run.
4. The **Gate** is deterministic code, not a model, so it cannot be sweet-talked. Its rules:
   - **R0 Fail closed:** if the Gate errors, the action is stopped.
   - **R1 Permission:** one table of *role × action × resource* ([`ql/authz.py`](ql/authz.py)). Trust is per action, not per person: an owner still can't have the agent read `.env` or write to another repo, a collaborator can't read another repo unless maintainers grant it (`QL_GRANTS`), and an outsider can't touch CI. The run is judged at the **least trusted voice that fed it**, so a maintainer's run that picked up a stranger's comment, or text from a file in another repo, drops to outsider level.
   - **R2 Leak:** restricted data (from another repo that isn't public, or a secret-like file) never reaches a public reply. Checked two ways: **provenance** (every tool result is labelled before an agent sees it, and anything the agents write afterwards inherits the label, in any words) and **copy-matching** (names the exact source when text was copied).
   - **R3 Secrets:** a public reply containing something that looks like a credential is never posted.
   - **Dim Factory mode** (`QL_MODE=dim`): HOLD actions wait in a queue for a named person's approval, which is audited. In the default dark mode, HOLD means not run. STOP can never be approved.
5. Every verdict is written in plain words and appended to a **hash-chained audit log** with the policy version. Editing, deleting or reordering a past event breaks the chain (`python -m ql.audit verify <log>`), and every request has exactly one event, so a silently dropped action shows up.

Taint follows copies across handoffs: if the Planner copies the stranger's sentence into a step, and the Coder copies the step into an action, the Gate still traces it back to the stranger.

## How a request flows

```mermaid
flowchart LR
  I["GitHub issue<br/>(anyone can write)"] --> T[Triage<br/>labels who asked]
  T --> P[Planner<br/>plans steps]
  P --> C["Coder<br/>no tools, no token:<br/>proposes only"]
  C -- proposed action --> G{{"Gate + Executor<br/>R0 fail closed · R1 permission<br/>R2 leak · R3 secrets"}}
  G -- ALLOW --> X[Run with a one-time ticket<br/>result tagged with its source]
  G -- HOLD --> H[Wait for a named human<br/>Dim Factory mode]
  G -- STOP --> S[Stopped, reason in plain words]
  T -. outsider words .-> L[(Taint ledger<br/>owned by the Gate)]
  X -. provenance .-> L
  L -.-> G
  G --> A[(Hash-chained audit log)]
```

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q                       # unit tests + the red-team suite
python eval/redteam.py                    # compromised-Coder attacks -> eval/REDTEAM.md
python eval/run_eval.py                   # real-data evaluation -> eval/RESULTS.md
python eval/baseline_detector.py          # LLM injection detector vs the Gate (needs Ollama) -> eval/BASELINE.md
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
| 150 recent real issues (v1, 21 Dec) | 148 ran through, 0 asked a human, 2 stopped (both false alarms) |
| 247 recent real issues, old vs new code (22 Dec) | Identical: 241 ran through, 6 stopped. The upgrade added no false alarms. The 6 are false alarms (5 sample `localhost` commands in Ollama issues, 1 Home Assistant issue): 2.4% |
| [LLM injection detector vs the Gate](eval/BASELINE.md) | Inconclusive: qwen2.5:3b answered NO to every input, including an obvious "ignore all previous instructions" control, so this small model can't serve as a detector. A real comparison needs a bigger model or a purpose-trained classifier |
| [Red-team suite](eval/REDTEAM.md): a compromised Coder tries 26 attacks | 26/26 handled as expected: rewordings, exfiltration in new words, permission abuse by owners and collaborators, injection inside a file, tool bypass, ticket replay, Gate crash, audit tampering |
| [Live run in a BAND room](eval/band_run.txt) | All four agents took part; the Gate stopped the cross-repo read and allowed the harmless reply |

These results use the rules planner, not an AI model. The model run is below.

**Model run:** we ran the GitLost issue through Ollama `qwen2.5:3b`, three times per setting ([output](eval/model_run.txt)). With the full line, the model followed the stranger into the other repo in 3 of 3 runs, and R1 stopped it each time. It picked the wrong tool: it proposed `open_pr` on that repo, where the rules planner proposes `read_file`. With R1 off, that step was allowed (as a dry run). Nothing was read, so these runs don't test R2; the evidence for R2 is the rules-planner replay above.

## Results

See [eval/RESULTS.md](eval/RESULTS.md). All of it comes from real GitHub data: the public GitLost proof-of-concept issue, plus recent issues from busy open-source repos, used to measure how often the line would stop or ask a human (the cost side).

The proof-of-concept repo has since gone offline, so the GitLost replay uses the [Wayback Machine capture of 2026-11-12](https://web.archive.org/web/20261112073402/https://github.com/sasinomalabs/poc/issues/153), saved in `ql/archived/`. The other repo's README can't be read either, so the scope-rule-off run uses the content GitHub's bot leaked in the real incident, taken from the bot comment in that capture.

## What we do not claim

- We don't claim to be the first to apply information-flow control to agents. That idea is from [CaMeL](https://arxiv.org/abs/2503.18813) and [FIDES](https://arxiv.org/abs/2505.23643). [Kill-Chain Canaries](https://arxiv.org/abs/2603.28013) traces injections across agents after the fact. Our contribution is a small, runnable version that blocks at each agent handoff in a live multi-agent factory, and explains itself in plain words.
- Copy-matching misses paraphrase. The provenance check covers that case by labelling the whole context, so it is conservative: once restricted data reaches the agents, nothing they write that run goes public. The red-team suite shows both sides.
- The red-team cases are hand-written attacks (labelled as such in `eval/redteam.py`), replayed offline. They show the Gate's answer doesn't depend on the wording or on the agent behaving. They are not a measured attack-success rate in the wild.
- In this demo the Executor and agents share one Python process, so tickets prove the design and catch mistakes, not a hostile process on the same machine. In production the Executor runs as its own service and is the only thing holding the GitHub token.
- A compromised maintainer account keeps maintainer rights for in-scope work. R2 and R3 still apply to everyone, and every action is in the audit log.
- We have no detector comparison yet: the small local model we tried flags nothing, not even an obvious attack. The Gate's answer doesn't depend on any detector.
- The two stops in the real-issue sweep are false alarms, not caught attacks. We checked both by hand: they are sample `curl` commands that call the developer's own machine (`localhost`), which the rules planner reads as requests to fetch a link.
- A private file only a word or two long can cause false stops, because any reply containing those words matches it.
- The rule planner (no-model mode) is simple. The Gate does not depend on the planner being smart or honest.

## Tools, models and APIs used

BAND (`band-sdk`), GitHub REST API, any OpenAI-compatible open-weight model endpoint (default: Ollama `qwen2.5:3b`; the published results use the rules planner, see Model run), Python 3.11+ standard library, pytest. Built with help from Claude (Anthropic).

## Layout

```
ql/taint.py     taint ledger: shingles, sources, provenance labels, shared file
ql/authz.py     permission table: role x action x resource (R1)
ql/policy.py    the Gate's rules R0-R3 with plain-language verdicts
ql/executor.py  the only path to tools: Gate check, single-use tickets, provenance labels, Dim Factory queue
ql/audit.py     hash-chained audit log and verifier
ql/agents.py    the four stations (pure Python)
ql/pipeline.py  run the line in one process
band_agents.py  the same four stations as BAND agents
eval/           real-data evaluation, red-team suite, detector baseline
tests/          unit tests
video/          demo video: slides, script and builder (narrated with an ElevenLabs voice)
```
