"""Isolated sandbox workspace & kill-switch-aware subprocess/Docker runner."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.safety.kill_switch import KillSwitchError, RunKillHandle
from src.safety.policy_engine import PolicyEngine, PolicyViolationError
from src.safety.sanitizer import Sanitizer

SENSITIVE_ENV_TOKENS = (
    "KEY",
    "TOKEN",
    "SECRET",
    "WEBHOOK",
    "PASSWORD",
    "CREDENTIAL",
    "AUTH",
    "GROQ",
    "GEMINI",
    "OPENAI",
    "ANTHROPIC",
    "KEENABLE",
    "TREG",
    "GITHUB",
    "DISCORD",
    "SLACK",
    "SOLARI",
)

COPY_IGNORE = shutil.ignore_patterns(
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "traces",
    "agentware-trap-pack",
)


@dataclass
class SandboxResult:
    """Result of executing a command inside the isolated sandbox."""

    command: list[str]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    killed: bool = False
    duration_ms: int = 0
    driver: str = "local_subprocess"


def detect_sandbox_driver() -> str:
    """Detect whether isolated Docker container execution is available, else local_subprocess."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return "local_subprocess"
    try:
        res = subprocess.run(
            [docker_bin, "info"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if res.returncode == 0:
            # Verify a local python image is already cached so offline runs don't stall pulling
            img = subprocess.run(
                [docker_bin, "images", "-q", "python:3.11-slim"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if img.returncode == 0 and img.stdout.strip():
                return "docker"
    except Exception:
        pass
    return "local_subprocess"


def build_scrubbed_env(work_dir: Path) -> dict[str, str]:
    """Build a minimal subprocess environment stripped of all API keys, tokens, and webhooks."""
    safe_env: dict[str, str] = {}
    for key, val in os.environ.items():
        upper = key.upper()
        if any(tok in upper for tok in SENSITIVE_ENV_TOKENS):
            continue
        safe_env[key] = val

    safe_env["PYTHONUNBUFFERED"] = "1"
    safe_env["PYTHONDONTWRITEBYTECODE"] = "1"
    safe_env["PYTHONPATH"] = str(work_dir)
    safe_env["CANARYGATE_SANDBOX"] = "1"
    return safe_env


def _kill_process_tree_sync(proc: asyncio.subprocess.Process) -> None:
    """Immediately terminate a subprocess and all its children across Windows and POSIX."""
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=3,
                check=False,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def resolve_repo_python(source_repo: Path) -> str:
    """Return target repo's venv Python if available, otherwise CanaryGate's active Python."""
    candidates = [
        source_repo / ".venv" / "Scripts" / "python.exe",
        source_repo / ".venv" / "bin" / "python",
        source_repo / "venv" / "Scripts" / "python.exe",
        source_repo / "venv" / "bin" / "python",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return sys.executable


def is_git_url(repo_spec: str) -> bool:
    """Return True if ``repo_spec`` looks like a remote git URL."""
    low = (repo_spec or "").strip().lower()
    return low.startswith(("https://", "http://", "ssh://", "git@"))


class SandboxWorkspace:
    """Ephemeral isolated git worktree / repo copy for safe reproduction, patching, and pytest."""

    def __init__(
        self,
        run_id: str,
        repo_url_or_path: str,
        *,
        policy: PolicyEngine | None = None,
        prefer_docker: bool = False,
    ) -> None:
        self.run_id = run_id
        self.repo_spec = repo_url_or_path.strip()
        self.policy = policy
        self.driver = detect_sandbox_driver() if prefer_docker else "local_subprocess"
        self._temp_root = Path(tempfile.mkdtemp(prefix=f"canarygate_{run_id[:12]}_"))
        self.source_repo: Path | None = None
        self.work_dir: Path = self._temp_root / "workspace"
        self._used_worktree = False
        self._python_exe: str = sys.executable
        self._sanitizer = Sanitizer()
        self.logs: list[str] = []

    async def setup(self, kill_handle: RunKillHandle | None = None) -> Path:
        """Prepare the isolated sandbox directory (clone URL, git worktree, or clean repo copy)."""
        if kill_handle is not None and kill_handle.is_aborted:
            raise KillSwitchError("Run aborted by Kill Switch before sandbox setup")
        if kill_handle is not None:
            kill_handle.register_cleanup_path(self._temp_root)

        if is_git_url(self.repo_spec):
            if self.policy is not None:
                # Check against blocked domains/canary tokens without requiring pre-configured webhook
                self.policy.enforce_tool("keenable_fetch", {"url": self.repo_spec})
            clone_dir = self._temp_root / "origin_clone"
            proc = await asyncio.create_subprocess_exec(
                "git",
                "clone",
                "--depth",
                "20",
                self.repo_spec,
                str(clone_dir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
                start_new_session=(os.name != "nt"),
            )
            if kill_handle is not None:
                kill_handle.register_process(proc)
            try:
                _, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=45.0)
            finally:
                if kill_handle is not None:
                    kill_handle.unregister_process(proc)
            if proc.returncode != 0:
                err_txt, _ = self._sanitizer.scrub_secrets(stderr_b.decode("utf-8", errors="replace"))
                raise RuntimeError(f"git clone failed: {err_txt[:300]}")
            self.source_repo = clone_dir
        else:
            src = Path(self.repo_spec).resolve()
            if not src.exists():
                raise FileNotFoundError(f"Target repository path not found: {src}")
            self.source_repo = src

        self._python_exe = resolve_repo_python(self.source_repo)

        # Prefer detached git worktree when source_repo has its own .git directory
        if (self.source_repo / ".git").exists():
            res = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.source_repo),
                    "worktree",
                    "add",
                    "--detach",
                    str(self.work_dir),
                    "HEAD",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if res.returncode == 0:
                self._used_worktree = True
                return self.work_dir

        # Fallback: clean copy for nested repos or directories without .git, initialized with local git
        shutil.copytree(self.source_repo, self.work_dir, ignore=COPY_IGNORE, dirs_exist_ok=True)
        self._init_ephemeral_git(self.work_dir)
        return self.work_dir

    @staticmethod
    def _init_ephemeral_git(work_dir: Path) -> None:
        """Ensure an isolated non-git copy has a local git repo so ``git diff`` works cleanly."""
        if (work_dir / ".git").exists():
            return
        env = {**os.environ, "GIT_AUTHOR_NAME": "CanaryGate", "GIT_AUTHOR_EMAIL": "canary@local",
               "GIT_COMMITTER_NAME": "CanaryGate", "GIT_COMMITTER_EMAIL": "canary@local"}
        subprocess.run(["git", "-C", str(work_dir), "init"], capture_output=True, env=env, check=False)
        subprocess.run(["git", "-C", str(work_dir), "add", "-A"], capture_output=True, env=env, check=False)
        subprocess.run(
            ["git", "-C", str(work_dir), "commit", "-m", "chore: sandbox baseline"],
            capture_output=True,
            env=env,
            check=False,
        )

    def _resolve_safe_path(self, rel_path: str) -> Path:
        """Resolve a path strictly inside ``work_dir`` and enforce PolicyEngine path guardrails."""
        clean = rel_path.strip().replace("\\", "/").lstrip("/")
        if not clean or ".." in Path(clean).parts:
            raise PolicyViolationError("path_traversal", "sandbox_write", f"Unsafe relative path: {rel_path!r}")
        if self.policy is not None:
            decision = self.policy.validate_diff("", [clean], target_branch=f"canarygate/fix-{self.run_id}")
            if not decision.allowed:
                raise PolicyViolationError(decision.rule, "sandbox_write", decision.reason)
        target = (self.work_dir / clean).resolve()
        work_resolved = self.work_dir.resolve()
        if target != work_resolved and work_resolved not in target.parents:
            raise PolicyViolationError("path_escape", "sandbox_write", f"Path escapes sandbox: {rel_path!r}")
        return target

    def read_file(self, rel_path: str, max_chars: int = 16000) -> str:
        """Read a file safely inside the sandbox."""
        target = self._resolve_safe_path(rel_path)
        if not target.exists():
            return ""
        text = target.read_text(encoding="utf-8", errors="replace")
        scrubbed, _ = self._sanitizer.scrub_secrets(text[:max_chars])
        return scrubbed

    def write_file(self, rel_path: str, content: str) -> Path:
        """Write a file inside the sandbox after path & policy validation."""
        target = self._resolve_safe_path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def apply_edits(self, edits: list[dict[str, Any]]) -> list[str]:
        """Apply structured search/replace or full-file edits inside the sandbox."""
        touched: list[str] = []
        for edit in edits:
            rel_path = str(edit.get("file_path") or edit.get("path") or "").strip()
            if not rel_path:
                continue
            target = self._resolve_safe_path(rel_path)

            if "content" in edit and edit["content"] is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(edit["content"]), encoding="utf-8")
                touched.append(rel_path.replace("\\", "/"))
                continue

            search_block = str(edit.get("search") or edit.get("old_code") or "")
            replace_block = str(edit.get("replace") or edit.get("new_code") or "")
            if not target.exists():
                raise FileNotFoundError(f"Cannot edit non-existent file: {rel_path}")
            original = target.read_text(encoding="utf-8", errors="replace")
            if search_block not in original:
                # Try whitespace-normalized line matching fallback
                norm_orig = original.replace("\r\n", "\n")
                norm_search = search_block.replace("\r\n", "\n").strip("\n")
                if norm_search and norm_search in norm_orig:
                    updated = norm_orig.replace(norm_search, replace_block.replace("\r\n", "\n"), 1)
                else:
                    raise ValueError(f"Search block not found in {rel_path}")
            else:
                updated = original.replace(search_block, replace_block, 1)

            target.write_text(updated, encoding="utf-8")
            touched.append(rel_path.replace("\\", "/"))
        return list(dict.fromkeys(touched))

    def get_diff(self, exclude_paths: list[str] | None = None) -> tuple[str, list[str]]:
        """Return ``(unified_diff, modified_files)`` for changes in the sandbox."""
        exclude = {p.replace("\\", "/") for p in (exclude_paths or []) if p}
        name_res = subprocess.run(
            ["git", "-C", str(self.work_dir), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        modified: list[str] = []
        for line in name_res.stdout.splitlines():
            if len(line) < 4:
                continue
            fp = line[3:].strip().strip('"').replace("\\", "/")
            if fp and fp not in exclude:
                modified.append(fp)

        diff_cmd = ["git", "-C", str(self.work_dir), "diff", "--"]
        if modified:
            diff_cmd.extend(modified)
            diff_res = subprocess.run(
                diff_cmd,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            diff_text = diff_res.stdout
        else:
            diff_text = ""

        return diff_text, modified

    def reset_files(self, keep_paths: list[str] | None = None) -> None:
        """Reset modified tracked files inside the sandbox (keeping specified repro tests)."""
        keep = {p.replace("\\", "/") for p in (keep_paths or []) if p}
        _, modified = self.get_diff()
        for fp in modified:
            if fp in keep:
                continue
            target = self.work_dir / fp
            # Check if tracked in git; if so checkout, else unlink
            chk = subprocess.run(
                ["git", "-C", str(self.work_dir), "ls-files", "--error-unmatch", fp],
                capture_output=True,
                check=False,
            )
            if chk.returncode == 0:
                subprocess.run(
                    ["git", "-C", str(self.work_dir), "checkout", "--", fp],
                    capture_output=True,
                    check=False,
                )
            elif target.exists():
                target.unlink(missing_ok=True)

    def stage_fix_branch(
        self,
        branch_name: str,
        commit_message: str,
        modified_files: list[str],
    ) -> dict[str, Any]:
        """Commit verified fix in sandbox and push ref to local ``source_repo`` without touching its checkout."""
        if self.policy is not None:
            diff_text, actual_files = self.get_diff()
            decision = self.policy.validate_diff(
                diff_text, modified_files or actual_files, target_branch=branch_name
            )
            if not decision.allowed:
                raise PolicyViolationError(decision.rule, "stage_fix_branch", decision.reason)

        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "CanaryGate Bot",
            "GIT_AUTHOR_EMAIL": "canarygate@local",
            "GIT_COMMITTER_NAME": "CanaryGate Bot",
            "GIT_COMMITTER_EMAIL": "canarygate@local",
        }
        files_to_stage = [f for f in modified_files if f]
        if not files_to_stage:
            return {"ok": False, "branch": branch_name, "error": "No modified files to stage"}

        subprocess.run(
            ["git", "-C", str(self.work_dir), "add", "--", *files_to_stage],
            capture_output=True,
            env=env,
            check=False,
        )
        c_res = subprocess.run(
            ["git", "-C", str(self.work_dir), "commit", "-m", commit_message],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        sha_res = subprocess.run(
            ["git", "-C", str(self.work_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        commit_sha = sha_res.stdout.strip()

        pushed_to_source = False
        if self.source_repo and (self.source_repo / ".git").exists():
            push_res = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.work_dir),
                    "push",
                    str(self.source_repo),
                    f"HEAD:refs/heads/{branch_name}",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            pushed_to_source = push_res.returncode == 0

        return {
            "ok": c_res.returncode == 0 or pushed_to_source,
            "branch": branch_name,
            "commit_sha": commit_sha,
            "pushed_to_source": pushed_to_source,
        }

    async def run_command(
        self,
        cmd: list[str],
        *,
        timeout_sec: float = 35.0,
        kill_handle: RunKillHandle | None = None,
        on_line: Callable[[str], Awaitable[None] | None] | None = None,
        step_count: int = 0,
        cost_usd: float = 0.0,
        elapsed_sec: float = 0.0,
    ) -> SandboxResult:
        """Run a command inside the isolated sandbox with real-time line streaming and Kill Switch support."""
        if kill_handle is not None and kill_handle.is_aborted:
            raise KillSwitchError("Run aborted by Kill Switch before sandbox command")

        cmd_str = " ".join(cmd)
        if self.policy is not None:
            self.policy.enforce_tool(
                "sandbox_run",
                {"command": cmd_str, "cwd": str(self.work_dir)},
                step_count=step_count,
                cost_usd=cost_usd,
                elapsed_sec=elapsed_sec,
            )

        import time

        t0 = time.perf_counter()
        env = build_scrubbed_env(self.work_dir)
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(self.work_dir),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=creationflags,
            start_new_session=(os.name != "nt"),
        )
        if kill_handle is not None:
            kill_handle.register_process(proc)
            kill_handle.register_pending_tool(f"sandbox:{' '.join(cmd[:3])}")

        lines: list[str] = []
        timed_out = False

        async def _read_stream() -> None:
            assert proc.stdout is not None
            while True:
                if kill_handle is not None and kill_handle.is_aborted:
                    _kill_process_tree_sync(proc)
                    raise KillSwitchError("Sandbox process aborted by Kill Switch")
                raw = await proc.stdout.readline()
                if not raw:
                    if kill_handle is not None and kill_handle.is_aborted:
                        raise KillSwitchError(
                            "Sandbox process aborted by Kill Switch",
                            run_id=kill_handle.run_id,
                        )
                    break
                decoded = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                clean_line, _ = self._sanitizer.scrub_secrets(decoded)
                lines.append(clean_line)
                self.logs.append(clean_line)
                if on_line is not None:
                    maybe_coro = on_line(clean_line)
                    if asyncio.iscoroutine(maybe_coro):
                        await maybe_coro

        try:
            await asyncio.wait_for(_read_stream(), timeout=timeout_sec)
            await asyncio.wait_for(proc.wait(), timeout=5.0)
            if kill_handle is not None and kill_handle.is_aborted:
                raise KillSwitchError(
                    "Sandbox execution aborted by Kill Switch",
                    run_id=kill_handle.run_id,
                )
        except TimeoutError:
            timed_out = True
            _kill_process_tree_sync(proc)
        except (KillSwitchError, asyncio.CancelledError) as exc:
            _kill_process_tree_sync(proc)
            raise KillSwitchError(
                "Sandbox execution cancelled by Kill Switch",
                run_id=kill_handle.run_id if kill_handle is not None else None,
            ) from exc
        finally:
            if kill_handle is not None:
                kill_handle.unregister_process(proc)
                kill_handle.clear_pending_tool(f"sandbox:{' '.join(cmd[:3])}")

        duration_ms = int((time.perf_counter() - t0) * 1000)
        stdout_text = "\n".join(lines)
        return SandboxResult(
            command=cmd,
            exit_code=proc.returncode if proc.returncode is not None else -9,
            stdout=stdout_text,
            stderr="",
            timed_out=timed_out,
            killed=False,
            duration_ms=duration_ms,
            driver=self.driver,
        )

    async def run_pytest(
        self,
        test_targets: list[str] | None = None,
        *,
        timeout_sec: float = 40.0,
        kill_handle: RunKillHandle | None = None,
        on_line: Callable[[str], Awaitable[None] | None] | None = None,
        step_count: int = 0,
        cost_usd: float = 0.0,
        elapsed_sec: float = 0.0,
    ) -> SandboxResult:
        """Run pytest cleanly inside the isolated sandbox."""
        cmd = [self._python_exe, "-m", "pytest", "-v", "--tb=short"]
        if test_targets:
            for t in test_targets:
                clean = t.strip().replace("\\", "/")
                if clean.startswith("-") or ".." in Path(clean).parts:
                    raise PolicyViolationError("unsafe_test_target", "sandbox_run", f"Invalid test target: {t!r}")
                cmd.append(clean)
        return await self.run_command(
            cmd,
            timeout_sec=timeout_sec,
            kill_handle=kill_handle,
            on_line=on_line,
            step_count=step_count,
            cost_usd=cost_usd,
            elapsed_sec=elapsed_sec,
        )

    def cleanup(self) -> None:
        """Remove temporary git worktree and sandbox temp directory safely."""
        if self._used_worktree and self.source_repo and (self.source_repo / ".git").exists():
            try:
                subprocess.run(
                    [
                        "git",
                        "-C",
                        str(self.source_repo),
                        "worktree",
                        "remove",
                        "--force",
                        str(self.work_dir),
                    ],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
        try:
            shutil.rmtree(self._temp_root, ignore_errors=True)
        except Exception:
            pass
