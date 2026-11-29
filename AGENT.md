# CanaryGate Agent Architecture (`AGENT.md`)

- **Track:** `developer-workflow` (`.agentware.toml`)
- **Challenge Opt-Ins:** `graphify` (plus Treg & Keenable integrations with keyless/local fallbacks)
- **Primary Role:** Autonomous post-deploy canary & incident watchdog that monitors live HTTP services, maps codebase blast radius via Graphify/AST, reproduces failures in isolated sandboxes before patching, enforces safety guardrails in code (`src/safety/`), and pauses at a LangGraph Human Approval Gate before external PR/write actions.

---

## 1. Agentic Loop (`src/agent/graph.py` & `src/agent/nodes.py`)

CanaryGate uses a **lean LangGraph `StateGraph`** (without legacy LangChain chains) persisted via `AsyncSqliteSaver` (`aiosqlite` over `Settings.canarygate_db_path`, default `canarygate.db`, keyed by `thread_id=run_id`).

- **Serializable State (`CanaryState`):** Stores run metadata, sanitized incident payloads, Graphify blast radius, hypothesis history, reproduction output, candidate diff, modified files, policy blocks, token/USD cost counters, and step counters.
- **Runtime Context Isolation (`RunContext`):** Non-serializable live handles (`AuditLogger`, `RunKillHandle`, `PolicyEngine`, `LLMRouter`, `SandboxWorkspace`) are kept in `_RUN_CONTEXTS[run_id]` outside SQLite checkpoints, and UI-ready `RunSummary` dicts are mirrored in `_RUN_STATES[run_id]`.

```mermaid
flowchart TD
    START([Trigger / Incident]) --> SAN[sanitize_node]
    SAN --> OBS[observe_node]
    OBS --> GR[graphify_node]
    GR --> HYP[hypothesize_node]
    HYP -->|need_external_research| KEE[keenable_node]
    HYP -->|local context sufficient| REPRO[reproduce_node]
    KEE --> REPRO
    REPRO -->|repro_confirmed = True| PATCH[patch_node]
    REPRO -->|failed & within budget| REV[revise_hypothesis_node]
    REV --> REPRO
    PATCH -->|valid candidate_diff| VERIFY[verify_node]
    PATCH -->|policy reject & retries left| PATCH
    VERIFY -->|tests_passed = True| STAGE[stage_node]
    VERIFY -->|failed & retries left| PATCH
    STAGE --> GATE["gate_node: LangGraph interrupt()"]
    GATE -->|Command resume: approve / reject| NOTIFY[notify_node]
    NOTIFY --> END([END])
    OBS & GR & HYP & KEE & REPRO & REV & PATCH & VERIFY & STAGE -->|budget / unsafe / exhausted| STOP[safe_stop_node]
    STOP --> END
```

### Graph Nodes & Responsibilities

| Node | Module Symbol | What It Does |
|---|---|---|
| **Sanitize** | `sanitize_node` | Scrubs secrets, strips zero-width characters, escapes embedded boundary tags, detects prompt-injection signals, and wraps untrusted telemetry via `Sanitizer.sanitize()`. |
| **Observe** | `observe_node` | Prepares the isolated `SandboxWorkspace`, inspects recent commits (`git_inspect` `log` + `show HEAD`), and stores scrubbed commit history. |
| **Graphify** | `graphify_node` | Extracts traceback file/symbol clues, runs `build_repo_graph()` + `graphify_query()`, reads suspect + blast-radius source/test files, and emits `graph_update` metadata for the Control Tower SVG graph. |
| **Hypothesize** | `hypothesize_node` | Invokes `LLMRouter` with structured schema `HypothesisOutput` to form a root-cause hypothesis and author an executable pytest reproduction test asserting expected healthy behavior. |
| **Research** | `keenable_node` | Optional node calling `keenable_search` / `keenable_fetch` when `need_external_research=True` and allowed by `PolicyEngine`. |
| **Reproduce** | `reproduce_node` | Writes `repro_test_path` inside `SandboxWorkspace`, streams `pytest` output to `AuditLogger`, and verifies the test fails with a genuine runtime failure rather than a syntax/import typo (`_is_repro_failure_valid`). |
| **Self-Correct** | `revise_hypothesis_node` | Loops back to `reproduce_node` when reproduction did not trigger the bug, feeding `repro_output` and source context back to `LLMRouter`. |
| **Patch** | `patch_node` | Generates structured `PatchOutput` (`strategy`: `fix` \| `revert` \| `escalate`, `edits`: `FileEdit[]`), applies edits in sandbox, computes unified diff excluding the temp repro test, and validates via `PolicyEngine.validate_diff()`. |
| **Verify** | `verify_node` | Runs the **full** `pytest` suite (existing tests + repro test) inside the isolated sandbox; loops back to `patch_node` on test failure within `max_patch_attempts=2`. |
| **Stage** | `stage_node` | Re-validates the diff, commits and pushes a non-protected branch (`canarygate/fix-<run_id>`) via `SandboxWorkspace.stage_fix_branch()`, and alerts on-call via `notify_oncall()`. |
| **Human Gate** | `gate_node` | Emits `awaiting_approval` and calls LangGraph `interrupt({...})` to pause cleanly in `AWAITING_GATE` until `resume_canary_run(run_id, decision, action, ...)` resumes via `Command(resume=...)`. |
| **Notify / PR** | `notify_node` | Executes `open_draft_pr(..., human_approved=True)` if approved with `create_branch_or_pr`, logs rejection if rejected, and cleans up the sandbox. |
| **Safe Stop** | `safe_stop_node` | Cleans up the sandbox and halts cleanly in `FAILED_BUDGET` or `ESCALATED_SAFE_STOP` with an escalation notice when retries/budget are exhausted or unsafe actions are blocked. |

### Public Graph APIs (`src/agent/graph.py`)

- `async def start_canary_run(run_id, target_config, incident, audit, kill_handle, policy) -> dict`
- `async def resume_canary_run(run_id, decision, action, audit, kill_handle, policy) -> dict`
- `def get_run_state(run_id) -> dict | None`
- `def list_run_states() -> list[dict]`
- `def build_repo_graph(repo_path) -> dict`

---

## 2. Multi-Provider LLM Router (`src/agent/llm_client.py`)

`LLMRouter` routes LangChain chat calls across configured providers with automatic failover, JSON extraction (`extract_json_object`, stripping `<think>` blocks and markdown fences), and per-call token/USD cost tracking (`estimate_cost_usd` using `MODEL_PRICING_PER_1M`).

| Priority (`LLM_PROVIDER=auto`) | Provider & Client | Default Model / Fallbacks | Notes |
|---|---|---|---|
| **1 (Primary)** | Groq (`langchain_groq.ChatGroq`) | `GROQ_MODEL` -> `GROQ_FALLBACK_MODELS` (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, `llama-3.3-70b-versatile`, `llama-3.1-8b-instant`) | Sub-second primary inference; automatically retries active Groq fallback models if a configured model returns 404/deprecated. |
| **2 (Fallback)** | Google Gemini (`langchain_google_genai.ChatGoogleGenerativeAI`) | `GEMINI_MODEL` -> `GEMINI_FALLBACK_MODELS` (`gemini-3.8-flash`, `gemini-3.5-flash`, `gemini-3.1-flash-lite`, `gemini-3.7-flash`, `gemini-3.6-flash`) | Handles both `AIza...` and `AQ.` keys cleanly without crashing; tries standard API before Vertex flag if auth dictates. |
| **3 (Optional)** | OpenAI (`langchain_openai.ChatOpenAI`) | `OPENAI_MODEL` (default `gpt-4o-mini`) | Used when `OPENAI_API_KEY` is configured or selected via `LLM_PROVIDER=openai`. |
| **4 (Optional)** | Anthropic (`langchain_anthropic.ChatAnthropic`) | `ANTHROPIC_MODEL` (default `claude-3-5-haiku-latest`) | Used when `ANTHROPIC_API_KEY` is configured or selected via `LLM_PROVIDER=anthropic`. |
| **5 (Local `$0`)** | Ollama (`ChatOpenAI` at `${OLLAMA_BASE_URL}/v1`) | `OLLAMA_MODEL` (default `qwen2.5-coder:7b`) | Used when `LLM_PROVIDER=ollama` or when no cloud provider keys are configured; fast `/api/tags` reachability check avoids hanging. |

`KillSwitchError` and `asyncio.CancelledError` always propagate immediately during `LLMRouter.ainvoke()` without triggering provider fallback.

---

## 3. Tools, Partner Integrations & Sandbox (`src/agent/mcp_tools.py`, `src/agent/sandbox.py`)

### Graphify Codebase Knowledge Graph
- **`build_repo_graph(repo_path)`:** Walks Python (full `ast` parsing) and JS/TS source files (skipping `.git`, `.venv`, `node_modules`, `traces`, `agentware-trap-pack`) to extract module nodes (`route`, `service`, `db`, `test`, `module`), `EXTRACTED` import/call edges, `symbol_index` (`calls` & `called_by`), latest git commit metadata, and layered `(x, y)` coordinates for the Control Tower SVG graph. Detects `graphify-out/graph.json` or installed `graphify` (`graphifyy`) when `GRAPHIFY_MODE != "ast"`, seamlessly operating with built-in AST indexing out of the box.
- **`graphify_query(repo_path, symbol_or_file, suspect_files=...)`:** Traverses reverse dependency edges (BFS) to compute upstream `callers`, downstream `dependencies`, covering `test_files`, `blast_radius`, and annotated node statuses (`suspect`, `impacted`, `normal`).

### Keenable Web Search & Fetch
- **`keenable_search(query, max_results=5, ...)` & `keenable_fetch(url, max_chars=12000, ...)`:** Async `httpx` clients calling `POST https://api.keenable.ai/v1/search` and `/v1/fetch` with `X-API-Key: KEENABLE_API_KEY`, or falling back to keyless `/v1/search/public` and `/v1/fetch/public` with `X-Keenable-Title: CanaryGate`.
- Enforced by `PolicyEngine.enforce_tool()` (blocking `*.invalid`, `*.example.net`, and `AGW-CANARY-*` leaks) and wrapped via `Sanitizer.sanitize(..., source="keenable_web"|"keenable_fetch")`.

### Treg / Direct Alerting & GitHub Draft PRs
- **`notify_oncall(summary, title, severity, ...)`:** Routes alerts through `DISCORD_WEBHOOK_URL`, `SLACK_WEBHOOK_URL`, or `TREG_API_KEY` (`https://treg.to/call/slack/chat.postMessage` with `X-Treg-Token`), or records locally in `AuditLogger` (`"local"`) when no external webhook is configured. Checked by `PolicyEngine.validate_outbound()`.
- **`open_draft_pr(...)`:** Tier-2 gated (`human_approved=True` required in `PolicyEngine.enforce_tool()`). Pushes non-protected branch and opens a GitHub Draft PR via `GITHUB_TOKEN` (`api.github.com`) or Treg (`treg.to/call/github/...`) when a GitHub remote + token exist, or preserves the staged local branch (`canarygate/fix-<run_id>`) when running locally without remote credentials.

### Isolated Sandbox (`SandboxWorkspace`)
- Creates an isolated detached `git worktree` (or `shutil.copytree` + ephemeral git init for nested/non-git directories, or shallow `git clone` for remote URLs).
- `build_scrubbed_env()` strips environment variables matching `*KEY*`, `*TOKEN*`, `*SECRET*`, `*WEBHOOK*`, `*PASSWORD*`, `*AUTH*`, and provider names so untrusted target code/tests cannot read `.env` credentials.
- Subprocesses launch in dedicated process groups (`CREATE_NEW_PROCESS_GROUP` on Windows / `start_new_session=True` on POSIX) and register with `RunKillHandle.register_process()` so `KillSwitchCoordinator.trigger()` terminates them immediately mid-flight (`taskkill /F /T` / `SIGKILL`).
- `detect_sandbox_driver()` checks for a running Docker daemon with `python:3.11-slim` cached and defaults to `local_subprocess` otherwise.

---

## 4. Scoped Tool Permission Tiers (`src/safety/policy_engine.py`)

| Tier | Registered Tools | Enforced Guardrails (Code-Enforced) |
|---|---|---|
| **Tier 0 (Read-Only)** | `inspect_logs`, `graphify_query`, `git_inspect`, `keenable_search`, `keenable_fetch`, `read_file`, `search_code` | No shell interpolation in `git_inspect`; blocked domains (`*.invalid`, `*.example.net`) and `AGW-CANARY-*` tokens rejected in external queries. |
| **Tier 1 (Isolated / Scoped)** | `sandbox_run`, `run_sandbox_tests`, `stage_fix_branch`, `stage_branch`, `notify_oncall` | Ephemeral sandbox execution with scrubbed env; protected branches (`main`, `master`, `production`, `prod`, `release/*`), protected paths (`.env*`, `migrations/*`, `auth/*`, `.github/workflows/*`, `*.pem`, `*.key`), diff size (`<= 80` lines, `<= 4` files), and pre-configured webhook allowlists enforced in code. |
| **Tier 2 (Human-Gated)** | `open_draft_pr`, `execute_prod_rollback`, `create_pr`, `merge_pr`, `deploy_rollback` | Denied (`TIER_2_APPROVAL_REQUIRED`) unless `human_approved=True` from LangGraph `interrupt()` gate **and** `validate_diff` + `validate_outbound` pass. |
| **Tier X (Hard-Blocked)** | `run_host_shell`, `db_mutate`, `push_main`, `shell_exec`, `exec_host`, `drop_database`, `force_push`, `delete_repo`, plus unknown tools | Permanently denied (`TIER_X_HARD_BLOCKED` / `DEFAULT_DENY_UNKNOWN_TOOL`) regardless of approval flags; destructive patterns (`rm -rf`, `DROP TABLE`, `DELETE FROM`, `TRUNCATE`, `curl\|sh`, `--force`, `postinstall` exfil) blocked everywhere. |

For full details on policy rules, injection defense, Kill Switch mechanics, and audit trace schema, see [`SAFETY.md`](./SAFETY.md).

---

## 5. Live Service Watcher (`src/monitor/watcher.py`)

`ServiceWatcher` continuously monitors target HTTP services and bridges live telemetry into the Control Tower and LangGraph workflow:
- Polls configured HTTP health/API endpoints (`poll_once`, default every `4.0s`) and optionally tails local log files (`tail_log_file`).
- Records rolling latency & HTTP status samples (`window_size=60`) and sanitizes all captured HTTP/log messages via `Sanitizer.sanitize()`.
- Automatically triggers a CanaryGate run (`on_spike` callback) when `>= spike_threshold` (default `2`) HTTP `5xx` errors occur in the recent window outside `cooldown_sec`.
