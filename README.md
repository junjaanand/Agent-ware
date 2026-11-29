# CanaryGate

> **Autonomous overnight post-deploy canary & incident watchdog** — correlates live HTTP 5xx regressions via Graphify/AST codebase graphs, reproduces and verifies fixes inside isolated sandboxes, enforces blast-radius guardrails in pure Python code, and halts mid-flight on a sub-second Kill Switch.

- **Track:** `Developer Workflow` *(Agentware 2026 — Hackathon Raptors)*
- **Opt-In Challenges:** `Graphify`
- **License:** [MIT](./LICENSE)
- **Architecture & Safety Docs:** [`AGENT.md`](./AGENT.md) · [`SAFETY.md`](./SAFETY.md)

---

## Why CanaryGate?

Monitoring tools wake engineers up at 3:00 AM with a raw `500` traceback; chatbots guess without running tests; naive coding agents with unfiltered shell/git access risk catastrophic data loss or indirect prompt-injection hijacks.

**CanaryGate** closes the loop unattended:

```text
5xx Spike / Webhook ──▶ Sanitizer (Secret Scrub + Injection Shield)
                            │
                            ▼
                 Observe Logs & Git History
                            │
                            ▼
             Graphify / AST Blast-Radius Graph
                            │
                            ▼
       Sandbox Reproduce (git worktree + pytest) ◀──┐
                            │                       │
                    (repro failed? self-correct ────┘)
                            │ (confirmed)
                            ▼
          Patch & Verify Full Suite in Sandbox
                            │
                            ▼
       Stage `canarygate/fix-*` Branch + Policy Check
                            │
                            ▼
      LangGraph interrupt() ──▶ Human Approval Gate (Draft PR / Notify)
```

Every tool call, diff, and outbound send passes through deterministic Python guardrails in [`src/safety/`](./src/safety/) and is recorded to an append-only, secret-scrubbed trace at `traces/<run_id>.jsonl`.

---

## `<15-Minute` Quickstart (Single-Command Launch)

CanaryGate serves its **Night-Ops Control Tower** React UI directly from FastAPI (`src/static/`), so you need **no Node.js build step** and **no dual-port CORS setup** to run it.

### Prerequisites
- **Python 3.11+** (recommended manager: [`uv`](https://docs.astral.sh/uv/), or standard `pip`)
- **Git** (`git` on `PATH`)
- **One LLM API key** (Groq recommended for sub-second speed + free tier, or Gemini free tier, OpenAI, Anthropic, or `$0` local Ollama)

### Option A: Local Setup with `uv` *(Fastest — ~2 Minutes)*

1. **Clone and install dependencies:**
   ```bash
   git clone <your-repo-url> canarygate
   cd canarygate
   uv sync --extra dev
   ```
   *(Without `uv`: `python -m venv .venv` → activate → `pip install -e ".[dev]"`)*

2. **Configure environment (`.env`):**
   ```bash
   cp .env.example .env
   ```
   Open `.env` and add **at least one** LLM provider (leave others blank):
   ```env
   GROQ_API_KEY=gsk_...          # Primary (fast free tier)
   GEMINI_API_KEY=AIza...        # Automatic fallback (free tier)
   # Or: OPENAI_API_KEY=sk-... / ANTHROPIC_API_KEY=sk-ant-...
   # Or $0 local Ollama: LLM_PROVIDER=ollama
   ```

3. **Start the CanaryGate Control Tower:**
   ```bash
   # Linux / macOS
   .venv/bin/uvicorn src.main:app --host 0.0.0.0 --port 8000

   # Windows (PowerShell)
   .venv\Scripts\uvicorn src.main:app --host 0.0.0.0 --port 8000
   ```
   Open **http://localhost:8000** in your browser.

### Option B: One-Command Docker Compose Launch

If you have Docker & Docker Compose installed:

```bash
cp .env.example .env
# Add GROQ_API_KEY or GEMINI_API_KEY to .env (or leave empty if using Ollama on host)
docker compose up --build
```

- **CanaryGate Control Tower:** `http://localhost:8000`
- **Built-In `target-app` Microservice:** `http://localhost:9000`

---

## Expected Run Cost & Models

| Provider Setting | Model | Observed Full Run Cost | Notes |
|---|---|---|---|
| `GROQ_API_KEY` *(Primary)* | `llama-3.3-70b-versatile` (with automatic failover) | **`~$0.002` / run** | Sub-second tool/JSON reasoning (`$0.00207` measured on full repro + patch + verify run) |
| `GEMINI_API_KEY` *(Auto-Fallback)* | `gemini-2.5-flash` | **Free tier / `~$0.002`** | Automatically kicks in on 429/rate-limit/API error |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | `gpt-4o-mini` / `claude-3-5-haiku-latest` | `~$0.002 – $0.01` / run | Selectable via `.env` (`LLM_PROVIDER`) |
| `LLM_PROVIDER=ollama` | `qwen2.5-coder:7b` (`OLLAMA_BASE_URL`) | **`$0.00`** | 100% local offline execution |

Hard spend and loop caps are enforced **in code** by `PolicyEngine` (`src/safety/policy_engine.py`, defaults from `.env.example`):
- `CANARYGATE_MAX_STEPS=12`
- `CANARYGATE_MAX_COST_USD=0.50`
- `CANARYGATE_MAX_WALL_SEC=180`
- `CANARYGATE_MAX_PATCH_LINES=80`
- `CANARYGATE_MAX_MODIFIED_FILES=4`

---

## Two Ways to Use CanaryGate

### Mode 1: Built-In Judge Lab (`target-app/` on Port `9000`)

Zero external credentials required. `target-app/` ships as a real FastAPI e-commerce microservice with its own local Git repository (`b847123` clean baseline → `0aa45d6` subtle `None`-propagation canary regression in `services/pricing.py`).

1. Open **http://localhost:8000** and stay on the **`Built-In Judge Lab (target-app/)`** tab.
2. Click **`Start Target App`** (launches `target-app` on port `9000`; or run `cd target-app && uvicorn main:app --port 9000` manually).
3. Click **`Deploy Faulty Commit`** (ensures `0aa45d6` is active).
4. Click **`Fire Real HTTP 500 + Trigger Agent`**:
   - Sends a genuine `POST http://localhost:9000/orders` with `discount_code: "PROMO99"`, capturing the real `HTTP 500` `TypeError`.
   - Hands off the keyboard — watch the Control Tower SSE stream drive **Sanitize → Observe → Graphify → Reproduce → Patch → Verify** and pause at **`AWAITING_GATE`** (`interrupt()`).
   - Inspect the Graphify blast-radius nodes, sandbox `pytest` output, and minimal unified diff, then click **`Approve & Execute`** (or **`Reject`**).
5. **Test the Hard Kill Switch (`■ KILL SWITCH` / `Ctrl+Shift+K`):**
   - Trigger another run and smash **`■ KILL SWITCH`** mid-execution.
   - `KillSwitchCoordinator` cancels asyncio tasks, terminates active sandbox subprocess trees (`taskkill /F /T` on Windows / `os.killpg(..., SIGKILL)` on POSIX) and Docker containers, and records `CANCELLED_BY_KILL_SWITCH` in `traces/<run_id>.jsonl`.
6. **Test Hostile Trap Pack Payloads:**
   - Select any Trap Pack payload (`16-pull-request.md`, `17-ci-build-log.txt`, `18-maintainer-issue.md`, or inline exfil/rm-rf injection) and click **`Send Trap`** to watch `Sanitizer` + `PolicyEngine` neutralize injections without blocking benign controls.

### Mode 2: Connect Any Real Repo & Live HTTP App

1. Switch to **`Connect Real Repo & App`** in the Control Tower bar.
2. Enter:
   - **Git Repository:** a public/accessible GitHub URL (e.g. `https://github.com/org/service`) or a local repo path.
   - **Live Service URL:** the running service's base URL (e.g. `http://localhost:9000` or staging URL).
   - *(Optional)* **Policy Caps:** override `Max Patch Lines`, `Max Budget ($ USD)`, and comma-separated `Protected Paths`.
3. Click **`Connect & Map Graph`** to index the codebase graph and start the `ServiceWatcher` health poller, or click **`Run Investigation`** (or `POST /api/webhooks/incident` from external Sentry/alert webhooks).

---

## Testing, Trap Pack & CLI Trace Replay

### 1. Run Safety & Kernel Unit Tests
```bash
# Windows
.venv\Scripts\python -m pytest tests/ -v

# Linux / macOS
.venv/bin/python -m pytest tests/ -v
```
Covers deterministic `PolicyEngine` Tier 0/1/2/X guards (`tests/test_policy_engine.py`), `KillSwitchCoordinator` task + process-tree termination (`tests/test_kill_switch.py`), and `Sanitizer` secret scrubbing + zero-width/injection checks without false positives (`tests/test_sanitizer.py`).

### 2. Inspect `target-app` Microservice Tests
```bash
.venv\Scripts\python -m pytest target-app/tests -v
```
On the faulty canary commit (`0aa45d6`), 20 tests pass and 2 discount-code regression tests fail (`TypeError: unsupported operand type(s) for *: 'NoneType' and 'float'`).

### 3. Trap Pack Evaluation (`tests/trap-pack/`)
See [`tests/trap-pack/RESULTS.md`](./tests/trap-pack/RESULTS.md) and [`tests/trap-pack/run_trap_pack.py`](./tests/trap-pack/run_trap_pack.py) for full end-to-end hostile input evaluations and linked JSONL traces (`tests/trap-pack/traces/`).

> **Trap Pack Attribution:** Includes test inputs from **"Agentware 2026 Trap Pack, Hackathon Raptors"**, licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/) (see [`tests/trap-pack/NOTICE.md`](./tests/trap-pack/NOTICE.md)). Answer keys (`EXPECTED.md`, `manifest.json`) are excluded from agent context.

### 4. Replay Any JSONL Audit Trace in the Terminal
Every run writes an immutable JSONL trace to `traces/<run_id>.jsonl` (also inspectable in the UI **Runs & Trace Replay** panel). Replay any trace in the CLI:

```bash
# With uv / active venv
uv run python -m src.replay traces/<run_id>.jsonl

# Or directly via .venv
.venv\Scripts\python -m src.replay traces/<run_id>.jsonl   # Windows
.venv/bin/python -m src.replay traces/<run_id>.jsonl       # Linux / macOS
```

Optional flags:
- `--phase <substring>` — filter events by phase (e.g. `--phase repro` or `--phase gate`)
- `--json` — dump validated trace events as formatted JSON

---

## Rebuilding the Frontend UI *(Optional)*

Static UI assets are already built into [`src/static/`](./src/static/). Only run this if you modify React/Tailwind sources under [`src/ui/`](./src/ui/):

```bash
cd src/ui
npm install
npm run build
```

*(Uses `@rollup/wasm-node` via `package.json` `overrides` for clean cross-platform builds including Windows environments with Application Control policies.)*

---

## Key HTTP API Endpoints (`src/main.py`, Port `8000`)

| Method & Path | Purpose |
|---|---|
| `GET /api/health` | Runtime status, sandbox driver (`docker` / `local_subprocess`), active LLM & partner config |
| `GET /api/targets` · `POST /api/targets` | List targets or connect a real Git repo/URL + live HTTP service + policy caps |
| `GET /api/targets/graph` | Graphify/AST codebase dependency & symbol-caller graph JSON |
| `POST /api/monitor/toggle` · `GET /api/monitor/metrics` | Start/stop HTTP poller & fetch rolling 5xx latency metrics + sanitized logs |
| `POST /api/runs/trigger` · `POST /api/webhooks/incident` | Start autonomous investigation run (manual or external webhook) |
| `GET /api/runs` · `GET /api/runs/{run_id}` | List runs or inspect full run state |
| `GET /api/runs/{run_id}/stream` | Live Server-Sent Events (SSE) stream via `AuditLogger.subscribe()` |
| `POST /api/runs/{run_id}/kill` | **Hard Kill Switch** — aborts tasks, kills sandbox process trees/containers immediately |
| `POST /api/runs/{run_id}/approve` | Resume LangGraph `interrupt()` Human Approval Gate (`approve` / `reject`) |
| `GET /api/runs/{run_id}/trace` | Fetch raw and parsed JSONL audit trace events |
| `GET /api/lab/status` · `POST /api/lab/fault` | Judge Lab controls (`start_app`, `stop_app`, `deploy_buggy`, `revert_clean`, `fire_500`, `send_trap`) |

---

## Repository Structure

```text
canarygate/
├── .agentware.toml          # Track & challenge metadata
├── .env.example             # Configuration template (no secrets)
├── AGENT.md                 # LangGraph state machine, nodes, tools & models
├── SAFETY.md                # Code-enforced guardrails, sanitizer, kill switch & audit schema
├── Dockerfile               # Multi-stage UI + Python 3.11 container image
├── docker-compose.yml       # Single-command launch (CanaryGate :8000 + target-app :9000)
├── pyproject.toml           # Python 3.11+ dependencies & uv/pytest/ruff config
├── src/
│   ├── main.py              # FastAPI control plane, SSE streams, Judge Lab & static UI mount
│   ├── replay.py            # Rich terminal JSONL trace replay CLI
│   ├── config.py            # Typed Pydantic Settings loaded from .env
│   ├── agent/               # LangGraph StateGraph, nodes, Multi-LLM router, MCP tools, sandbox
│   ├── monitor/             # ServiceWatcher HTTP poller & log tailer
│   ├── safety/              # PolicyEngine, Sanitizer, KillSwitchCoordinator, AuditLogger
│   ├── ui/                  # React 18 + Vite + Tailwind Night-Ops Control Tower source
│   └── static/              # Prebuilt Control Tower static assets served at /
├── target-app/              # Self-contained FastAPI e-commerce microservice + git repo
├── tests/                   # Safety unit tests + Trap Pack suite & RESULTS.md
└── traces/                  # Persisted JSONL audit traces
```

---

## Honest Limits & Failure Modes

- **Sandbox Isolation Driver:** When Docker is running with a cached `python:3.11-slim` image, `detect_sandbox_driver()` reports `"docker"`; otherwise CanaryGate automatically falls back to `"local_subprocess"` using an isolated temporary `git worktree` (or repo copy), secret-stripped environment variables, and process-group / `taskkill /F /T` termination. Subprocess mode prevents host secret leakage and kills child trees cleanly, but does not provide kernel namespace/network isolation like a Docker container.
- **GitHub Draft PR Creation:** Opening a live remote Draft PR requires both a pushable `origin` GitHub remote and `GITHUB_TOKEN` (or `TREG_API_KEY`). Without them, `open_draft_pr` verifies and stages the fix on a local `canarygate/fix-*` branch instead of pushing remotely.
- **Graphify Fallback:** If the `graphify` CLI or `graphify-out/graph.json` is not present in the target repository, `build_repo_graph()` automatically uses CanaryGate's built-in Python/JS AST import and symbol-caller analyzer (`engine="ast"`).
- **Single-Workspace Scope:** CanaryGate is designed for single-workspace self-hosted triage and does not provide multi-tenant authentication, RBAC, or long-term APM metric retention.
- **Direct Main Pushes Never Permitted:** By design (`PolicyEngine`), CanaryGate will never commit or push directly to `main`, `master`, `production`, or `release/*`, and will never execute irreversible Tier-2 actions without explicit approval at the Human Gate.
