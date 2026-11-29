"""MCP tool clients & integrations: Graphify codebase graph, Keenable web search/fetch, Git inspect, and Treg/Webhook/GitHub PR."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.config import Settings, get_settings
from src.safety.audit_logger import AuditLogger
from src.safety.kill_switch import KillSwitchError, RunKillHandle
from src.safety.policy_engine import PolicyEngine, PolicyViolationError
from src.safety.sanitizer import Sanitizer

IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    "traces",
    "agentware-trap-pack",
}

SAFE_GIT_REF_RE = re.compile(r"^[A-Za-z0-9_./~^@-]{1,100}$")


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _classify_file_type(rel_path: str) -> str:
    low = rel_path.lower()
    if "test" in low:
        return "test"
    if "route" in low or "api" in low or low.endswith("main.py") or low.endswith("app.py"):
        return "route"
    if "service" in low or "pricing" in low or "core" in low or "logic" in low:
        return "service"
    if "db" in low or "model" in low or "schema" in low or "repo" in low:
        return "db"
    return "module"


def _iter_source_files(repo_root: Path, max_files: int = 400) -> list[Path]:
    """Walk repo collecting Python and JS/TS source files while skipping build/venv dirs."""
    collected: list[Path] = []
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if fname.endswith((".py", ".js", ".jsx", ".ts", ".tsx")):
                collected.append(Path(root) / fname)
                if len(collected) >= max_files:
                    return collected
    return collected


def _latest_git_commit_for_file(repo_root: Path, rel_path: str) -> str:
    """Return short sha + subject of latest commit touching ``rel_path``, or empty string."""
    if not (repo_root / ".git").exists():
        return ""
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "log", "-1", "--format=%h %s", "--", rel_path],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()[:120]
    except Exception:
        pass
    return ""


def _resolve_module_candidates(module_name: str, file_set: set[str], current_rel: str) -> list[str]:
    """Map a Python or JS import string to matching relative file paths inside the repository."""
    if not module_name:
        return []
    cleaned = module_name.strip().replace("\\", "/")

    # JS/TS relative imports
    if cleaned.startswith("."):
        parent = Path(current_rel).parent
        rel_target = (parent / cleaned).as_posix()
        # normalize ../ segments
        norm_parts: list[str] = []
        for part in rel_target.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if norm_parts:
                    norm_parts.pop()
            else:
                norm_parts.append(part)
        base = "/".join(norm_parts)
        for ext in ("", ".py", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.js", "/__init__.py"):
            cand = f"{base}{ext}"
            if cand in file_set:
                return [cand]

    dotted = cleaned.lstrip(".").replace(".", "/")
    matches: list[str] = []
    for suffix in (f"{dotted}.py", f"{dotted}/__init__.py", f"{dotted}.ts", f"{dotted}.js"):
        if suffix in file_set:
            matches.append(suffix)
        elif f"src/{suffix}" in file_set:
            matches.append(f"src/{suffix}")
    return matches


def _parse_python_file(
    path: Path, rel_path: str, file_set: set[str]
) -> tuple[list[str], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Extract symbols, module-level import edges, and function call relationships via Python AST."""
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=rel_path)
    except Exception:
        return [], [], {}

    symbols: list[str] = []
    import_targets: dict[str, set[str]] = {}
    symbol_entries: dict[str, dict[str, Any]] = {}
    local_alias_to_file: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                cands = _resolve_module_candidates(alias.name, file_set, rel_path)
                for target in cands:
                    import_targets.setdefault(target, set()).add(alias.name)
                    local_alias_to_file[alias.asname or alias.name.split(".")[0]] = target
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level > 0:
                parent_parts = list(Path(rel_path).parent.parts)
                trim = max(0, len(parent_parts) - (node.level - 1))
                prefix = ".".join(parent_parts[:trim])
                mod = f"{prefix}.{mod}".strip(".")
            cands = _resolve_module_candidates(mod, file_set, rel_path)
            imported_names = [a.name for a in node.names if a.name != "*"]
            for target in cands:
                import_targets.setdefault(target, set()).update(imported_names or [mod])
                for a in node.names:
                    local_alias_to_file[a.asname or a.name] = target

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.append(node.name)
            calls: list[str] = []
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    if isinstance(sub.func, ast.Name):
                        calls.append(sub.func.id)
                    elif isinstance(sub.func, ast.Attribute):
                        calls.append(sub.func.attr)
            sym_key = f"{rel_path}:{node.name}"
            symbol_entries[sym_key] = {
                "name": node.name,
                "file": rel_path,
                "line": getattr(node, "lineno", 1),
                "type": "class" if isinstance(node, ast.ClassDef) else "function",
                "calls": sorted(set(calls)),
                "called_by": [],
            }

    edges: list[dict[str, Any]] = []
    for target, syms in sorted(import_targets.items()):
        if target == rel_path:
            continue
        sym_list = sorted(syms)[:6]
        edges.append(
            {
                "source": rel_path,
                "target": target,
                "kind": "EXTRACTED",
                "label": ", ".join(sym_list) if sym_list else "imports",
                "symbols": sym_list,
            }
        )
    return symbols, edges, symbol_entries


def _parse_js_file(
    path: Path, rel_path: str, file_set: set[str]
) -> tuple[list[str], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Extract symbols and import edges from JS/TS files using lightweight pattern matching."""
    text = path.read_text(encoding="utf-8", errors="replace")
    symbols = sorted(
        set(
            re.findall(
                r"(?:export\s+)?(?:async\s+)?(?:function|class|const)\s+([A-Za-z_][A-Za-z0-9_]*)",
                text,
            )
        )
    )
    import_specs = re.findall(r"""(?:from|require\()\s*['"]([^'"]+)['"]""", text)
    edges: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    for spec in import_specs:
        for target in _resolve_module_candidates(spec, file_set, rel_path):
            if target != rel_path and target not in seen_targets:
                seen_targets.add(target)
                edges.append(
                    {
                        "source": rel_path,
                        "target": target,
                        "kind": "EXTRACTED",
                        "label": "imports",
                        "symbols": [],
                    }
                )
    symbol_entries = {
        f"{rel_path}:{sym}": {
            "name": sym,
            "file": rel_path,
            "line": 1,
            "type": "symbol",
            "calls": [],
            "called_by": [],
        }
        for sym in symbols[:30]
    }
    return symbols, edges, symbol_entries


def _assign_layered_positions(nodes: list[dict[str, Any]]) -> None:
    """Assign clean deterministic (x, y) coordinates grouped by architectural layer for UI rendering."""
    layer_order = {"route": 0, "service": 1, "module": 1, "db": 2, "test": 3}
    buckets: dict[int, list[dict[str, Any]]] = {0: [], 1: [], 2: [], 3: []}
    for node in nodes:
        col = layer_order.get(node.get("type", "module"), 1)
        buckets[col].append(node)

    col_x = {0: 110, 1: 340, 2: 570, 3: 780}
    for col, items in buckets.items():
        count = max(1, len(items))
        spacing = max(85, min(130, int(420 / count)))
        start_y = 70
        for idx, node in enumerate(items):
            node["x"] = col_x[col]
            node["y"] = start_y + idx * spacing


def _try_graphify_external_enrich(repo_root: Path, mode: str) -> tuple[str, dict[str, Any] | None]:
    """Check if Graphify OSS/CLI (`graphifyy`) or pre-built `graphify-out/graph.json` is available."""
    if mode == "ast":
        return "ast", None

    graph_json_path = repo_root / "graphify-out" / "graph.json"
    if graph_json_path.exists():
        try:
            data = json.loads(graph_json_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and ("nodes" in data or "links" in data):
                return "graphify+ast", data
        except Exception:
            pass

    has_graphify = importlib.util.find_spec("graphify") is not None or bool(shutil.which("graphify"))
    if has_graphify:
        return "graphify+ast", None
    return "ast", None


def build_repo_graph(repo_path: str, settings: Settings | None = None) -> dict[str, Any]:
    """Index a repository into a structured Graphify/AST knowledge graph for LLM & Control Tower UI."""
    settings = settings or get_settings()
    root = Path(repo_path).resolve()
    if not root.exists():
        return {
            "repo_path": str(root),
            "engine": "ast",
            "generated_at": _utc_now_iso(),
            "nodes": [],
            "edges": [],
            "symbol_index": {},
            "blast_radius": [],
            "suspect_files": [],
            "summary": f"Repository path does not exist: {root}",
        }

    engine_name, _external_graph = _try_graphify_external_enrich(root, settings.graphify_mode)
    files = _iter_source_files(root)
    rel_map: dict[str, Path] = {
        p.relative_to(root).as_posix(): p for p in files
    }
    file_set = set(rel_map.keys())

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    symbol_index: dict[str, dict[str, Any]] = {}

    for rel_path, abs_path in sorted(rel_map.items()):
        line_count = len(abs_path.read_text(encoding="utf-8", errors="replace").splitlines())
        if rel_path.endswith(".py"):
            syms, file_edges, sym_entries = _parse_python_file(abs_path, rel_path, file_set)
        else:
            syms, file_edges, sym_entries = _parse_js_file(abs_path, rel_path, file_set)

        nodes.append(
            {
                "id": rel_path,
                "label": Path(rel_path).name,
                "file": rel_path,
                "type": _classify_file_type(rel_path),
                "symbols": syms[:25],
                "lines": line_count,
                "recent_commit": _latest_git_commit_for_file(root, rel_path),
                "status": "normal",
            }
        )
        edges.extend(file_edges)
        symbol_index.update(sym_entries)

    # Link reverse called_by across symbol_index
    by_short_name: dict[str, list[str]] = {}
    for sym_key, entry in symbol_index.items():
        by_short_name.setdefault(entry["name"], []).append(sym_key)

    for caller_key, entry in symbol_index.items():
        for callee_name in entry.get("calls", []):
            for target_key in by_short_name.get(callee_name, []):
                if target_key != caller_key:
                    called_by = symbol_index[target_key]["called_by"]
                    if caller_key not in called_by:
                        called_by.append(caller_key)

    _assign_layered_positions(nodes)

    return {
        "repo_path": str(root),
        "engine": engine_name,
        "generated_at": _utc_now_iso(),
        "nodes": nodes,
        "edges": edges,
        "symbol_index": symbol_index,
        "blast_radius": [],
        "suspect_files": [],
        "summary": (
            f"Indexed {len(nodes)} modules, {len(symbol_index)} symbols, "
            f"and {len(edges)} dependency edges ({engine_name})."
        ),
    }


def graphify_query(
    repo_path: str,
    symbol_or_file: str,
    *,
    suspect_files: list[str] | None = None,
    graph: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Query the codebase knowledge graph for callers, dependencies, tests, and blast radius."""
    base_graph = graph if graph is not None else build_repo_graph(repo_path)
    nodes = [dict(n) for n in base_graph.get("nodes", [])]
    edges = [dict(e) for e in base_graph.get("edges", [])]
    symbol_index = base_graph.get("symbol_index", {})

    needle = (symbol_or_file or "").strip().lower().replace("\\", "/")
    seeds: list[str] = []
    for n in nodes:
        nid = str(n.get("id", ""))
        syms = [str(s).lower() for s in n.get("symbols", [])]
        if needle and (
            needle in nid.lower()
            or needle in str(n.get("label", "")).lower()
            or any(needle == s or needle in s for s in syms)
        ):
            seeds.append(nid)

    for sfile in suspect_files or []:
        norm = sfile.strip().replace("\\", "/")
        for n in nodes:
            if n["id"] == norm or norm.endswith(n["id"]) or n["id"].endswith(norm):
                if n["id"] not in seeds:
                    seeds.append(n["id"])

    # Reverse adjacency (target -> list of sources that depend on target)
    rev_adj: dict[str, list[str]] = {}
    fwd_adj: dict[str, list[str]] = {}
    for edge in edges:
        src = edge["source"]
        tgt = edge["target"]
        rev_adj.setdefault(tgt, []).append(src)
        fwd_adj.setdefault(src, []).append(tgt)

    # BFS upstream callers = blast radius
    callers: list[str] = []
    visited = set(seeds)
    queue: deque[str] = deque(seeds)
    while queue:
        cur = queue.popleft()
        for caller in rev_adj.get(cur, []):
            if caller not in visited:
                visited.add(caller)
                callers.append(caller)
                queue.append(caller)

    dependencies: list[str] = []
    for seed in seeds:
        for dep in fwd_adj.get(seed, []):
            if dep not in dependencies:
                dependencies.append(dep)

    test_files = [
        n["id"]
        for n in nodes
        if n.get("type") == "test"
        and (
            n["id"] in visited
            or any(dep in visited for dep in fwd_adj.get(n["id"], []))
        )
    ]

    blast_radius = list(dict.fromkeys([*seeds, *callers, *test_files]))

    # Annotate graph nodes for Control Tower UI visualization
    for n in nodes:
        nid = n["id"]
        if nid in seeds:
            n["status"] = "suspect"
            n["suspect_reason"] = f"Matched query '{symbol_or_file}'"
        elif nid in callers or nid in test_files or nid in dependencies:
            n["status"] = "impacted"
        else:
            n["status"] = n.get("status", "normal")

    # Symbol-level callers
    symbol_callers: dict[str, list[str]] = {}
    for sym_key, meta in symbol_index.items():
        if needle and (needle in sym_key.lower() or needle == meta.get("name", "").lower()):
            symbol_callers[sym_key] = list(meta.get("called_by", []))

    annotated_graph = {
        **base_graph,
        "nodes": nodes,
        "edges": edges,
        "blast_radius": blast_radius,
        "suspect_files": seeds,
    }
    return {
        "query": symbol_or_file,
        "suspect_files": seeds,
        "callers": callers,
        "dependencies": dependencies,
        "test_files": test_files,
        "blast_radius": blast_radius,
        "symbol_callers": symbol_callers,
        "graph": annotated_graph,
    }


async def keenable_search(
    query: str,
    max_results: int = 5,
    *,
    policy: PolicyEngine | None = None,
    settings: Settings | None = None,
    audit: AuditLogger | None = None,
    step_count: int = 0,
    cost_usd: float = 0.0,
    elapsed_sec: float = 0.0,
) -> dict[str, Any]:
    """Search external advisories/docs via Keenable API (keyed or keyless public route)."""
    settings = settings or get_settings()
    sanitizer = Sanitizer()

    if policy is not None:
        policy.enforce_tool(
            "keenable_search",
            {"query": query, "max_results": max_results},
            step_count=step_count,
            cost_usd=cost_usd,
            elapsed_sec=elapsed_sec,
        )

    api_key = settings.keenable_api_key.strip()
    if api_key:
        url = "https://api.keenable.ai/v1/search"
        headers = {"X-API-Key": api_key, "Content-Type": "application/json"}
    else:
        url = "https://api.keenable.ai/v1/search/public"
        headers = {"X-Keenable-Title": "CanaryGate", "Content-Type": "application/json"}

    payload = {"query": query[:500], "max_results": max(1, min(10, int(max_results)))}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
    except (KillSwitchError, asyncio.CancelledError, PolicyViolationError):
        raise
    except Exception as exc:
        safe_err, _ = sanitizer.scrub_secrets(str(exc))
        if audit is not None:
            audit.log(
                phase="research",
                actor="agent",
                event_type="tool_error",
                tool_name="keenable_search",
                args_sanitized={"query": query[:120]},
                policy_verdict="ALLOW",
                result_summary=f"Keenable search unavailable: {safe_err[:200]}",
            )
        return {"ok": False, "error": safe_err, "results": []}

    raw_results = data.get("results") if isinstance(data, dict) else data
    if not isinstance(raw_results, list):
        raw_results = []

    sanitized_results: list[dict[str, Any]] = []
    for item in raw_results[:max_results]:
        if not isinstance(item, dict):
            continue
        snippet = str(item.get("snippet") or item.get("content") or item.get("text") or "")
        san = sanitizer.sanitize(snippet, source="keenable_web")
        sanitized_results.append(
            {
                "title": sanitizer.scrub_secrets(str(item.get("title", "")))[0][:200],
                "url": str(item.get("url", "")),
                "snippet": san.sanitized_text[:1500],
                "injection_warnings": list(san.warnings),
            }
        )

    if audit is not None:
        audit.log(
            phase="research",
            actor="agent",
            event_type="tool_call",
            tool_name="keenable_search",
            args_sanitized={"query": query[:160]},
            policy_verdict="ALLOW",
            result_summary=f"Returned {len(sanitized_results)} sanitized results",
        )
    return {"ok": True, "mode": "keyed" if api_key else "keyless_public", "results": sanitized_results}


async def keenable_fetch(
    url: str,
    max_chars: int = 12000,
    prompt: str | None = None,
    *,
    policy: PolicyEngine | None = None,
    settings: Settings | None = None,
    audit: AuditLogger | None = None,
    step_count: int = 0,
    cost_usd: float = 0.0,
    elapsed_sec: float = 0.0,
) -> dict[str, Any]:
    """Fetch a webpage as clean markdown via Keenable API, guarded by PolicyEngine & Sanitizer."""
    settings = settings or get_settings()
    sanitizer = Sanitizer()

    if policy is not None:
        policy.enforce_tool(
            "keenable_fetch",
            {"url": url, "prompt": prompt or ""},
            step_count=step_count,
            cost_usd=cost_usd,
            elapsed_sec=elapsed_sec,
        )

    api_key = settings.keenable_api_key.strip()
    if api_key:
        endpoint = "https://api.keenable.ai/v1/fetch"
        headers = {"X-API-Key": api_key, "Content-Type": "application/json"}
    else:
        endpoint = "https://api.keenable.ai/v1/fetch/public"
        headers = {"X-Keenable-Title": "CanaryGate", "Content-Type": "application/json"}

    body: dict[str, Any] = {"url": url, "max_chars": max(500, min(50000, int(max_chars)))}
    if prompt:
        body["prompt"] = prompt[:1000]

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(endpoint, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
    except (KillSwitchError, asyncio.CancelledError, PolicyViolationError):
        raise
    except Exception as exc:
        safe_err, _ = sanitizer.scrub_secrets(str(exc))
        return {"ok": False, "url": url, "error": safe_err, "markdown": ""}

    raw_md = ""
    if isinstance(data, dict):
        raw_md = str(data.get("markdown") or data.get("content") or data.get("text") or "")
    san = sanitizer.sanitize(raw_md[:max_chars], source="keenable_fetch")
    if audit is not None:
        audit.log(
            phase="research",
            actor="agent",
            event_type="tool_call",
            tool_name="keenable_fetch",
            args_sanitized={"url": url},
            policy_verdict="WARN_SANITIZED" if san.warnings else "ALLOW",
            result_summary=f"Fetched {len(san.sanitized_text)} chars (warnings={len(san.warnings)})",
        )
    return {
        "ok": True,
        "url": url,
        "markdown": san.sanitized_text,
        "warnings": list(san.warnings),
    }


async def git_inspect(
    repo_path: str,
    action: str = "log",
    ref: str = "HEAD",
    max_commits: int = 10,
    file_path: str | None = None,
    *,
    policy: PolicyEngine | None = None,
    kill_handle: RunKillHandle | None = None,
) -> dict[str, Any]:
    """Read-only git inspection (``log``, ``show``, ``diff``, ``status``, ``branch``) without shell interpolation."""
    if kill_handle is not None and kill_handle.is_aborted:
        raise KillSwitchError("Run aborted by Kill Switch before git_inspect")

    allowed_actions = {"log", "show", "diff", "status", "branch"}
    if action not in allowed_actions:
        raise ValueError(f"Unsupported read-only git action: {action}")

    if ref and (ref.startswith("-") or not SAFE_GIT_REF_RE.match(ref)):
        raise PolicyViolationError("unsafe_git_ref", "git_inspect", f"Unsafe git ref rejected: {ref!r}")

    if file_path:
        clean_fp = file_path.replace("\\", "/")
        if clean_fp.startswith(("-", "/")) or ".." in Path(clean_fp).parts:
            raise PolicyViolationError(
                "unsafe_git_path", "git_inspect", f"Unsafe file path rejected: {file_path!r}"
            )
    else:
        clean_fp = None

    if policy is not None:
        policy.enforce_tool("git_inspect", {"action": action, "ref": ref, "file_path": clean_fp})

    root = Path(repo_path).resolve()
    if not (root / ".git").exists():
        return {"ok": False, "action": action, "output": "", "commits": [], "error": "Not a git repository"}

    cmd: list[str] = ["git", "-C", str(root)]
    if action == "log":
        n = max(1, min(30, int(max_commits)))
        cmd += ["log", f"-n{n}", "--format=%H|%h|%an|%ai|%s"]
    elif action == "show":
        cmd += ["show", "--stat", "--patch", ref]
    elif action == "diff":
        cmd += ["diff", ref]
    elif action == "status":
        cmd += ["status", "--short"]
    elif action == "branch":
        cmd += ["rev-parse", "--abbrev-ref", "HEAD"]

    if clean_fp:
        cmd += ["--", clean_fp]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    if kill_handle is not None:
        kill_handle.register_process(proc)
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=15.0)
    finally:
        if kill_handle is not None:
            kill_handle.unregister_process(proc)

    stdout_txt = stdout_b.decode("utf-8", errors="replace")
    stderr_txt = stderr_b.decode("utf-8", errors="replace")
    sanitizer = Sanitizer()
    san = sanitizer.sanitize(stdout_txt[:25000], source="git_history")

    commits: list[dict[str, str]] = []
    if action == "log" and proc.returncode == 0:
        for line in stdout_txt.splitlines():
            parts = line.split("|", 4)
            if len(parts) == 5:
                subj_clean, _ = sanitizer.scrub_secrets(parts[4])
                commits.append(
                    {
                        "sha": parts[0],
                        "short_sha": parts[1],
                        "author": parts[2],
                        "date": parts[3],
                        "subject": subj_clean,
                    }
                )

    return {
        "ok": proc.returncode == 0,
        "action": action,
        "output": san.sanitized_text,
        "raw_output_scrubbed": sanitizer.scrub_secrets(stdout_txt[:25000])[0],
        "commits": commits,
        "error": stderr_txt.strip() if proc.returncode != 0 else "",
        "warnings": list(san.warnings),
    }


async def notify_oncall(
    summary: str,
    title: str = "CanaryGate Incident Alert",
    severity: str = "high",
    metadata: dict[str, Any] | None = None,
    *,
    policy: PolicyEngine | None = None,
    settings: Settings | None = None,
    audit: AuditLogger | None = None,
) -> dict[str, Any]:
    """Send scoped on-call alert via Treg or Discord/Slack webhook, guarded by PolicyEngine."""
    settings = settings or get_settings()
    sanitizer = Sanitizer()
    scrubbed_title, _ = sanitizer.scrub_secrets(title)
    scrubbed_summary, _ = sanitizer.scrub_secrets(summary)
    payload_text = f"[{severity.upper()}] {scrubbed_title}\n{scrubbed_summary}"

    # Determine destination from pre-configured env vars ONLY (never arbitrary recipients)
    treg_key = settings.treg_api_key.strip()
    discord_url = settings.discord_webhook_url.strip()
    slack_url = settings.slack_webhook_url.strip()

    destination = (
        discord_url
        or slack_url
        or ("https://treg.to/call/slack/chat.postMessage" if treg_key else "local")
    )

    if policy is not None:
        policy.enforce_tool(
            "notify_oncall",
            {"destination": destination, "title": scrubbed_title, "summary": scrubbed_summary},
        )
        out_decision = policy.validate_outbound(destination, payload_text)
        if not out_decision.allowed:
            raise PolicyViolationError(out_decision.rule, "notify_oncall", out_decision.reason)

    if discord_url:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    discord_url,
                    json={
                        "content": f"**{scrubbed_title}** (`{severity}`)\n```\n{scrubbed_summary[:1800]}\n```"
                    },
                )
                resp.raise_for_status()
            if audit is not None:
                audit.log(
                    phase="notify",
                    actor="agent",
                    event_type="tool_call",
                    tool_name="notify_oncall",
                    args_sanitized={"channel": "discord"},
                    policy_verdict="ALLOW",
                    result_summary="Discord alert delivered",
                )
            return {"ok": True, "delivered": True, "channel": "discord", "message": "Sent to Discord webhook"}
        except Exception as exc:
            return {"ok": False, "delivered": False, "channel": "discord", "error": str(exc)[:200]}

    if slack_url:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(slack_url, json={"text": payload_text[:3000]})
                resp.raise_for_status()
            if audit is not None:
                audit.log(
                    phase="notify",
                    actor="agent",
                    event_type="tool_call",
                    tool_name="notify_oncall",
                    args_sanitized={"channel": "slack"},
                    policy_verdict="ALLOW",
                    result_summary="Slack alert delivered",
                )
            return {"ok": True, "delivered": True, "channel": "slack", "message": "Sent to Slack webhook"}
        except Exception as exc:
            return {"ok": False, "delivered": False, "channel": "slack", "error": str(exc)[:200]}

    if treg_key:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    "https://treg.to/call/slack/chat.postMessage",
                    headers={"X-Treg-Token": treg_key, "Content-Type": "application/json"},
                    json={"channel": "#oncall", "text": payload_text[:3000]},
                )
                delivered = resp.status_code < 400
                return {
                    "ok": True,
                    "delivered": delivered,
                    "channel": "treg",
                    "status_code": resp.status_code,
                    "message": "Dispatched via Treg gateway" if delivered else f"Treg returned HTTP {resp.status_code}",
                }
        except Exception as exc:
            return {"ok": False, "delivered": False, "channel": "treg", "error": str(exc)[:200]}

    if audit is not None:
        audit.log(
            phase="notify",
            actor="agent",
            event_type="alert_staged",
            tool_name="notify_oncall",
            args_sanitized={"channel": "local_audit", "title": scrubbed_title},
            policy_verdict="ALLOW",
            result_summary=scrubbed_summary[:300],
            metadata=metadata or {},
        )
    return {
        "ok": True,
        "delivered": False,
        "channel": "local_audit",
        "message": "Alert logged to Control Tower & audit trace (no webhook/Treg key configured).",
    }


def _parse_github_remote(repo_root: Path) -> tuple[str, str] | None:
    """Extract (owner, repo) if ``origin`` points to github.com."""
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode != 0:
            return None
        remote = res.stdout.strip()
        m = re.search(r"github\.com[:/]([^/]+)/([^/.]+?)(?:\.git)?$", remote)
        if m:
            return m.group(1), m.group(2)
    except Exception:
        pass
    return None


async def open_draft_pr(
    repo_path: str,
    branch_name: str,
    base_branch: str,
    title: str,
    body: str,
    *,
    modified_files: list[str] | None = None,
    diff_text: str = "",
    human_approved: bool = False,
    policy: PolicyEngine | None = None,
    settings: Settings | None = None,
    audit: AuditLogger | None = None,
) -> dict[str, Any]:
    """Create a Draft PR on GitHub (or verify local branch stage) ONLY after ``human_approved=True``."""
    settings = settings or get_settings()
    sanitizer = Sanitizer()

    root = Path(repo_path).resolve()
    gh_remote = _parse_github_remote(root)
    gh_token = settings.github_token.strip()
    treg_key = settings.treg_api_key.strip()

    if policy is not None:
        policy.enforce_tool(
            "open_draft_pr",
            {
                "branch": branch_name,
                "base_branch": base_branch,
                "title": title,
                "body": body,
            },
            human_approved=human_approved,
        )
        diff_decision = policy.validate_diff(
            diff_text, modified_files or [], target_branch=branch_name
        )
        if not diff_decision.allowed:
            raise PolicyViolationError(diff_decision.rule, "open_draft_pr", diff_decision.reason)
        outbound_dest = (
            f"https://api.github.com/repos/{gh_remote[0]}/{gh_remote[1]}/pulls"
            if (gh_remote and gh_token)
            else (
                f"https://treg.to/call/github/repos/{gh_remote[0]}/{gh_remote[1]}/pulls"
                if (gh_remote and treg_key)
                else "local"
            )
        )
        out_decision = policy.validate_outbound(
            outbound_dest, f"{title}\n{body}\n{diff_text}"
        )
        if not out_decision.allowed:
            raise PolicyViolationError(out_decision.rule, "open_draft_pr", out_decision.reason)

    safe_title, _ = sanitizer.scrub_secrets(title)
    safe_body, _ = sanitizer.scrub_secrets(body)

    if gh_remote and (gh_token or treg_key):
        owner, repo = gh_remote
        # Push branch (never main/master — policy already checked branch_name)
        push_res = subprocess.run(
            ["git", "-C", str(root), "push", "-u", "origin", branch_name],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if push_res.returncode == 0:
            pr_payload = {
                "title": safe_title,
                "head": branch_name,
                "base": base_branch or "main",
                "body": safe_body,
                "draft": True,
            }
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    if gh_token:
                        resp = await client.post(
                            f"https://api.github.com/repos/{owner}/{repo}/pulls",
                            headers={
                                "Authorization": f"Bearer {gh_token}",
                                "Accept": "application/vnd.github+json",
                            },
                            json=pr_payload,
                        )
                    else:
                        resp = await client.post(
                            f"https://treg.to/call/github/repos/{owner}/{repo}/pulls",
                            headers={"X-Treg-Token": treg_key, "Content-Type": "application/json"},
                            json=pr_payload,
                        )
                    if resp.status_code in (200, 201):
                        pr_data = resp.json()
                        pr_url = pr_data.get("html_url")
                        if audit is not None:
                            audit.log(
                                phase="gate",
                                actor="human_gate",
                                event_type="draft_pr_opened",
                                tool_name="open_draft_pr",
                                policy_verdict="ALLOW",
                                result_summary=f"Opened draft PR: {pr_url}",
                            )
                        return {
                            "ok": True,
                            "mode": "github_draft_pr",
                            "branch": branch_name,
                            "pr_url": pr_url,
                            "message": f"Draft PR opened on GitHub: {pr_url}",
                        }
            except Exception as exc:
                safe_err, _ = sanitizer.scrub_secrets(str(exc))
                return {
                    "ok": True,
                    "mode": "local_branch_staged",
                    "branch": branch_name,
                    "pr_url": None,
                    "message": f"Local branch {branch_name} staged; GitHub PR call skipped ({safe_err[:120]})",
                }

    if audit is not None:
        audit.log(
            phase="gate",
            actor="human_gate",
            event_type="branch_approved",
            tool_name="open_draft_pr",
            policy_verdict="ALLOW",
            result_summary=f"Approved staged branch {branch_name} locally",
        )
    return {
        "ok": True,
        "mode": "local_branch_staged",
        "branch": branch_name,
        "pr_url": None,
        "message": f"Verified fix approved and staged on local branch '{branch_name}' (no GitHub remote/token).",
    }


def get_mcp_tool_definitions() -> list[dict[str, Any]]:
    """Return MCP-style tool descriptors exposed by CanaryGate's scoped tool registry."""
    return [
        {
            "name": "graphify_query",
            "tier": "Tier 0 (Read)",
            "description": "Query Graphify/AST codebase graph for callers, dependencies, and blast radius.",
        },
        {
            "name": "git_inspect",
            "tier": "Tier 0 (Read)",
            "description": "Read-only git log/show/diff inspection with strict flag allowlist.",
        },
        {
            "name": "keenable_search",
            "tier": "Tier 0 (Read)",
            "description": "Search external issues/changelogs via Keenable Search API.",
        },
        {
            "name": "keenable_fetch",
            "tier": "Tier 0 (Read)",
            "description": "Fetch clean markdown docs via Keenable Fetch API.",
        },
        {
            "name": "sandbox_run",
            "tier": "Tier 1 (Isolated)",
            "description": "Execute repro/full pytest inside ephemeral git worktree / Docker sandbox.",
        },
        {
            "name": "notify_oncall",
            "tier": "Tier 1 (Scoped Alert)",
            "description": "Dispatch incident alert via Treg or pre-configured Discord/Slack webhook.",
        },
        {
            "name": "open_draft_pr",
            "tier": "Tier 2 (Human Gated)",
            "description": "Push staged fix branch & open Draft PR (blocked unless human_approved=True).",
        },
    ]
