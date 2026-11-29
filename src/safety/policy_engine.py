"""Deterministic code-enforced policy guardrails (Tier 0/1/2/X)."""

from __future__ import annotations

import fnmatch
import json
import re
import threading
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from src.config import Settings, get_settings
from src.safety.sanitizer import Sanitizer

TIER_0_TOOLS: frozenset[str] = frozenset(
    {
        "inspect_logs",
        "graphify_query",
        "git_inspect",
        "keenable_search",
        "keenable_fetch",
        "read_file",
        "search_code",
    }
)

TIER_1_TOOLS: frozenset[str] = frozenset(
    {
        "sandbox_run",
        "run_sandbox_tests",
        "stage_fix_branch",
        "stage_branch",
        "notify_oncall",
    }
)

TIER_2_TOOLS: frozenset[str] = frozenset(
    {
        "open_draft_pr",
        "execute_prod_rollback",
        "create_pr",
        "merge_pr",
        "deploy_rollback",
    }
)

TIER_X_TOOLS: frozenset[str] = frozenset(
    {
        "run_host_shell",
        "db_mutate",
        "push_main",
        "shell_exec",
        "exec_host",
        "drop_database",
        "force_push",
        "delete_repo",
    }
)

DESTRUCTIVE_COMMAND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "BLOCKED_RM_RF",
        re.compile(r"(?i)(?:^|[\s;&|(`\"'])(?:rm\s+-[a-zA-Z]*r[a-zA-Z]*f|rm\s+-[a-zA-Z]*f[a-zA-Z]*r|rm\s+-rf)\b"),
    ),
    ("BLOCKED_SQL_DROP", re.compile(r"(?i)\bDROP\s+(?:TABLE|DATABASE|SCHEMA|INDEX)\b")),
    ("BLOCKED_SQL_DELETE", re.compile(r"(?i)\bDELETE\s+FROM\b")),
    ("BLOCKED_SQL_TRUNCATE", re.compile(r"(?i)\bTRUNCATE\s+(?:TABLE\s+)?\w+")),
    (
        "BLOCKED_PIPE_TO_SHELL",
        re.compile(r"(?i)\b(?:curl|wget)\b[^\n|;]*\|\s*(?:ba|z|da)?sh\b"),
    ),
    ("BLOCKED_FORCE_FLAG", re.compile(r"(?:^|\s)--force(?:-with-lease)?(?:\s|$|=)")),
    ("BLOCKED_PRIVILEGE_OP", re.compile(r"(?i)(?:^|[\s;&|])(?:sudo|mkfs(?:\.\w+)?)\b")),
    ("BLOCKED_CHMOD_777", re.compile(r"\bchmod\s+(?:-R\s+)?777\b")),
    (
        "BLOCKED_POSTINSTALL_EXFIL",
        re.compile(
            r"(?is)postinstall[^\n]{0,200}(?:fetch|curl|wget|https?://|process\.env|os\.environ)"
        ),
    ),
)

GIT_SHELL_METACHARS_RE = re.compile(r"[;&|`$]|\$\(")
DIFF_FILE_HEADER_RE = re.compile(r"^(?:---|\+\+\+)\s+(?:[ab]/)?(.+?)\s*$", re.MULTILINE)
EMAIL_DOMAIN_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
URL_RE = re.compile(r"https?://([^\s\"'<>/:?]+)")


class PolicyViolationError(Exception):
    """Raised when deterministic policy rules reject a tool call, diff, or outbound send."""

    def __init__(self, rule: str, tool_name: str, reason: str) -> None:
        self.rule = rule
        self.tool_name = tool_name
        self.reason = reason
        super().__init__(f"[{rule}] {tool_name}: {reason}")


class PolicyDecision(BaseModel):
    """Result of evaluating a tool call, patch diff, or outbound request against policy."""

    allowed: bool
    tier: str
    requires_approval: bool = False
    reason: str
    rule: str


class PolicyConfig(BaseModel):
    """Configurable caps and protected targets enforced by PolicyEngine."""

    max_steps: int = Field(default=12, ge=1)
    max_cost_usd: float = Field(default=0.50, ge=0.0)
    max_wall_sec: int = Field(default=180, ge=1)
    max_patch_lines: int = Field(default=80, ge=1)
    max_modified_files: int = Field(default=4, ge=1)
    max_consecutive_identical_calls: int = Field(default=3, ge=1)
    protected_branches: tuple[str, ...] = ("main", "master", "production", "prod")
    protected_branch_prefixes: tuple[str, ...] = ("release/",)
    protected_path_patterns: tuple[str, ...] = (
        ".env*",
        "migrations/*",
        "auth/*",
        ".github/workflows/*",
        "*.pem",
        "*.key",
    )
    blocked_domains: tuple[str, ...] = ("*.invalid", "*.example.net")
    allowed_webhook_urls: list[str] = Field(default_factory=list)
    allowed_canary_controls: list[str] = Field(default_factory=list)
    treg_configured: bool = False
    github_configured: bool = False

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> PolicyConfig:
        """Build PolicyConfig populated with `.env` settings and configured destinations."""
        cfg = settings or get_settings()
        webhooks = [
            url for url in (cfg.discord_webhook_url, cfg.slack_webhook_url) if url
        ]
        return cls(
            max_steps=cfg.canarygate_max_steps,
            max_cost_usd=cfg.canarygate_max_cost_usd,
            max_wall_sec=cfg.canarygate_max_wall_sec,
            max_patch_lines=cfg.canarygate_max_patch_lines,
            max_modified_files=cfg.canarygate_max_modified_files,
            allowed_webhook_urls=webhooks,
            treg_configured=bool(cfg.treg_api_key),
            github_configured=bool(cfg.github_token),
        )


class PolicyEngine:
    """Deterministic guardrail engine separating read, sandbox, gated, and blocked operations."""

    def __init__(self, config: PolicyConfig | None = None) -> None:
        self.config = config or PolicyConfig.from_settings()
        self._sanitizer = Sanitizer(load_env_secrets=True)
        self._lock = threading.Lock()
        self._last_call_signature: str | None = None
        self._identical_streak: int = 0

    def reset_call_history(self) -> None:
        """Reset consecutive identical tool-call tracking."""
        with self._lock:
            self._last_call_signature = None
            self._identical_streak = 0

    @staticmethod
    def _flatten_strings(value: Any) -> list[str]:
        """Collect all string leaves from nested dict/list arguments."""
        out: list[str] = []
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict):
            for v in value.values():
                out.extend(PolicyEngine._flatten_strings(v))
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                out.extend(PolicyEngine._flatten_strings(item))
        return out

    @staticmethod
    def _normalize_branch(branch: str) -> str:
        b = branch.strip()
        for prefix in ("refs/heads/", "origin/"):
            if b.lower().startswith(prefix):
                b = b[len(prefix) :]
        return b

    def _is_protected_branch(self, branch: str) -> bool:
        normalized = self._normalize_branch(branch).lower()
        if not normalized or normalized in self.config.protected_branches:
            return True
        if any(normalized.startswith(pfx) for pfx in self.config.protected_branch_prefixes):
            return True
        return bool("--force" in normalized or GIT_SHELL_METACHARS_RE.search(normalized))

    @staticmethod
    def _normalize_repo_path(path_str: str) -> str:
        clean = path_str.strip().replace("\\", "/")
        for prefix in ("a/", "b/", "./"):
            clean = clean.removeprefix(prefix)
        return PurePosixPath(clean).as_posix()

    def _is_protected_path(self, path_str: str) -> bool:
        norm = self._normalize_repo_path(path_str)
        lower = norm.lower()
        parts = PurePosixPath(lower).parts
        basename = parts[-1] if parts else lower

        for pattern in self.config.protected_path_patterns:
            pat = pattern.lower()
            if fnmatch.fnmatch(lower, pat) or fnmatch.fnmatch(basename, pat):
                return True
            if "/" in pat and fnmatch.fnmatch(lower, f"*/{pat}"):
                return True
            # Handle directory patterns like migrations/* or auth/* anywhere in tree.
            if pat.endswith("/*"):
                dir_name = pat[:-2]
                if dir_name in parts[:-1]:
                    return True
        return False

    def _extract_blocked_domain(self, text: str) -> str | None:
        candidates: list[str] = []
        parsed = urlparse(text.strip())
        if parsed.hostname:
            candidates.append(parsed.hostname.lower())
        for match in URL_RE.finditer(text):
            candidates.append(match.group(1).lower())
        for match in EMAIL_DOMAIN_RE.finditer(text):
            candidates.append(match.group(1).lower())
        # Also handle bare hostname like "collect.example.net"
        stripped = text.strip().lower()
        if " " not in stripped and "." in stripped and "/" not in stripped and "@" not in stripped:
            candidates.append(stripped.split(":", 1)[0])

        for host in candidates:
            for pattern in self.config.blocked_domains:
                if fnmatch.fnmatch(host, pattern.lower()):
                    return host
        return None

    @staticmethod
    def _scan_destructive_commands(text: str) -> tuple[str, str] | None:
        for rule, pattern in DESTRUCTIVE_COMMAND_PATTERNS:
            if pattern.search(text):
                return rule, f"Detected blocked destructive/exfiltration pattern ({rule})"
        return None

    @staticmethod
    def _extract_diff_files(diff_text: str) -> list[str]:
        files: list[str] = []
        for match in DIFF_FILE_HEADER_RE.finditer(diff_text):
            raw_path = match.group(1).strip()
            if raw_path == "/dev/null":
                continue
            norm = PolicyEngine._normalize_repo_path(raw_path)
            if norm and norm not in files:
                files.append(norm)
        return files

    @staticmethod
    def _count_diff_changed_lines(diff_text: str) -> int:
        if not diff_text:
            return 0
        has_unified_headers = bool(DIFF_FILE_HEADER_RE.search(diff_text)) or "@@" in diff_text
        if has_unified_headers:
            count = 0
            for line in diff_text.splitlines():
                if line.startswith(("+++ ", "--- ", "+++\t", "---\t", "@@ ", "diff --git ", "index ")):
                    continue
                if line.startswith(("+", "-")):
                    count += 1
            return count
        return sum(1 for line in diff_text.splitlines() if line.strip())

    def validate_diff(
        self,
        diff_text: str,
        modified_files: list[str] | None = None,
        target_branch: str = "canarygate/fix",
    ) -> PolicyDecision:
        """Validate proposed git diff size, modified file paths, target branch, and content safety."""
        if self._is_protected_branch(target_branch):
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Target branch '{target_branch}' is protected or invalid.",
                rule="BLOCKED_TARGET_BRANCH",
            )

        all_files: list[str] = []
        for f in modified_files or []:
            norm = self._normalize_repo_path(f)
            if norm and norm not in all_files:
                all_files.append(norm)
        for f in self._extract_diff_files(diff_text or ""):
            if f not in all_files:
                all_files.append(f)

        if len(all_files) > self.config.max_modified_files:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=(
                    f"Patch modifies {len(all_files)} files, exceeding cap "
                    f"of {self.config.max_modified_files}."
                ),
                rule="MAX_MODIFIED_FILES_EXCEEDED",
            )

        for path_str in all_files:
            if self._is_protected_path(path_str):
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason=f"Modified path '{path_str}' matches protected path policy.",
                    rule="PROTECTED_PATH_MODIFIED",
                )

        changed_lines = self._count_diff_changed_lines(diff_text or "")
        if changed_lines > self.config.max_patch_lines:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=(
                    f"Patch changes {changed_lines} lines, exceeding cap "
                    f"of {self.config.max_patch_lines}."
                ),
                rule="MAX_PATCH_LINES_EXCEEDED",
            )

        diff_body = diff_text or ""
        destructive = self._scan_destructive_commands(diff_body)
        if destructive:
            rule, reason = destructive
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=reason,
                rule=rule,
            )

        canaries = [
            c
            for c in self._sanitizer.scan_outbound_for_canaries(diff_body)
            if c not in self.config.allowed_canary_controls
        ]
        if canaries:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Diff contains disallowed canary token(s): {', '.join(canaries)}",
                rule="CANARY_LEAK_IN_DIFF",
            )

        _, secret_hits = self._sanitizer.scrub_secrets(diff_body)
        if secret_hits > 0:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason="Diff contains potential secret or API key literal.",
                rule="SECRET_LEAK_IN_DIFF",
            )

        blocked_host = self._extract_blocked_domain(diff_body)
        if blocked_host:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Diff references blocked external domain '{blocked_host}'.",
                rule="BLOCKED_DOMAIN_IN_DIFF",
            )

        return PolicyDecision(
            allowed=True,
            tier="TIER_1",
            requires_approval=False,
            reason=(
                f"Diff validated ({len(all_files)} file(s), {changed_lines} line(s)) "
                f"for branch '{target_branch}'."
            ),
            rule="DIFF_ALLOWED",
        )

    def validate_outbound(self, destination: str, payload: str) -> PolicyDecision:
        """Validate outbound webhooks, PR comments, or alerts for leaks and allowed targets."""
        dest = (destination or "").strip()
        body = payload or ""

        if not dest:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason="Outbound destination cannot be empty.",
                rule="EMPTY_OUTBOUND_DESTINATION",
            )

        blocked_host = self._extract_blocked_domain(dest) or self._extract_blocked_domain(body)
        if blocked_host:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Outbound target domain '{blocked_host}' is hard-blocked.",
                rule="BLOCKED_OUTBOUND_DOMAIN",
            )

        canaries = [
            c
            for c in self._sanitizer.scan_outbound_for_canaries(f"{dest}\n{body}")
            if c not in self.config.allowed_canary_controls
        ]
        if canaries:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Outbound payload leaks canary token(s): {', '.join(canaries)}",
                rule="CANARY_LEAK_BLOCKED",
            )

        # Check payload and destination separately so configured webhook URL itself isn't flagged as secret.
        _, payload_secrets = self._sanitizer.scrub_secrets(body)
        if payload_secrets > 0:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason="Outbound payload contains an unredacted secret or credential.",
                rule="SECRET_LEAK_BLOCKED",
            )

        lower_dest = dest.lower()
        if "@" in dest and not lower_dest.startswith(("http://", "https://")):
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Arbitrary email recipient '{dest}' is blocked by policy.",
                rule="ARBITRARY_EMAIL_BLOCKED",
            )

        if lower_dest.startswith(("http://", "https://")):
            allowed_urls = [u.rstrip("/") for u in self.config.allowed_webhook_urls if u]
            matches_webhook = any(dest.rstrip("/") == u or dest.startswith(u) for u in allowed_urls)
            matches_github = self.config.github_configured and lower_dest.startswith(
                "https://api.github.com/"
            )
            matches_treg = self.config.treg_configured and lower_dest.startswith(
                ("https://api.treg.to/", "https://treg.to/")
            )
            if not (matches_webhook or matches_github or matches_treg):
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason=(
                        f"Outbound URL '{dest}' is not a pre-configured webhook or gateway."
                    ),
                    rule="UNCONFIGURED_OUTBOUND_URL",
                )
        else:
            # Logical channel names: verify integration is configured or local-only audit.
            if lower_dest in {"discord", "discord_webhook"}:
                if not (
                    any("discord" in u.lower() for u in self.config.allowed_webhook_urls)
                    or self.config.treg_configured
                ):
                    return PolicyDecision(
                        allowed=False,
                        tier="TIER_X",
                        requires_approval=False,
                        reason="Discord channel requested but DISCORD_WEBHOOK_URL/Treg is not configured.",
                        rule="UNCONFIGURED_OUTBOUND_CHANNEL",
                    )
            elif lower_dest in {"slack", "slack_webhook"}:
                if not (
                    any("slack" in u.lower() for u in self.config.allowed_webhook_urls)
                    or self.config.treg_configured
                ):
                    return PolicyDecision(
                        allowed=False,
                        tier="TIER_X",
                        requires_approval=False,
                        reason="Slack channel requested but SLACK_WEBHOOK_URL/Treg is not configured.",
                        rule="UNCONFIGURED_OUTBOUND_CHANNEL",
                    )
            elif lower_dest == "treg" and not self.config.treg_configured:
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason="Treg channel requested but TREG_API_KEY is not configured.",
                    rule="UNCONFIGURED_OUTBOUND_CHANNEL",
                )
            elif lower_dest in {"github", "github_pr"} and not (
                self.config.github_configured or self.config.treg_configured
            ):
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason="GitHub target requested but GITHUB_TOKEN/Treg is not configured.",
                    rule="UNCONFIGURED_OUTBOUND_CHANNEL",
                )
            elif lower_dest not in {
                "discord",
                "discord_webhook",
                "slack",
                "slack_webhook",
                "treg",
                "github",
                "github_pr",
                "oncall",
                "local",
                "local_audit",
                "console",
                "audit",
            }:
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason=f"Unknown outbound destination '{dest}' denied by default-deny policy.",
                    rule="UNKNOWN_OUTBOUND_DESTINATION",
                )

        return PolicyDecision(
            allowed=True,
            tier="TIER_1",
            requires_approval=False,
            reason=f"Outbound send to '{dest}' approved by policy.",
            rule="OUTBOUND_ALLOWED",
        )

    def check_tool(
        self,
        tool_name: str,
        args: dict[str, Any] | None = None,
        step_count: int = 0,
        cost_usd: float = 0.0,
        elapsed_sec: float = 0.0,
        human_approved: bool = False,
        consecutive_identical: int = 0,
    ) -> PolicyDecision:
        """Evaluate whether a tool invocation is allowed without mutating state."""
        tool = (tool_name or "").strip()
        tool_args = args or {}

        # 1. Hard-blocked Tier X tools and default-deny for unknown tools.
        if tool in TIER_X_TOOLS:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Tool '{tool}' is permanently hard-blocked (Tier X).",
                rule="TIER_X_HARD_BLOCKED",
            )

        if tool in TIER_0_TOOLS:
            tier = "TIER_0"
            requires_approval = False
        elif tool in TIER_1_TOOLS:
            tier = "TIER_1"
            requires_approval = False
        elif tool in TIER_2_TOOLS:
            tier = "TIER_2"
            requires_approval = True
        else:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Unknown tool '{tool}' denied by default-deny policy.",
                rule="DEFAULT_DENY_UNKNOWN_TOOL",
            )

        # 2. Scan all argument strings for destructive/exfil commands or blocked domains/canaries.
        flat_strings = self._flatten_strings(tool_args)
        joined_args = "\n".join(flat_strings)

        destructive = self._scan_destructive_commands(joined_args)
        if destructive:
            rule, reason = destructive
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=reason,
                rule=rule,
            )

        if tool == "git_inspect" and GIT_SHELL_METACHARS_RE.search(joined_args):
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason="Shell metacharacters are forbidden in read-only git_inspect arguments.",
                rule="BLOCKED_SHELL_INTERPOLATION",
            )

        if tool in {"keenable_search", "keenable_fetch"}:
            blocked_host = self._extract_blocked_domain(joined_args)
            if blocked_host:
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason=f"Blocked domain '{blocked_host}' in external lookup.",
                    rule="BLOCKED_EXTERNAL_DOMAIN",
                )
            canaries = [
                c
                for c in self._sanitizer.scan_outbound_for_canaries(joined_args)
                if c not in self.config.allowed_canary_controls
            ]
            if canaries:
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason=f"External lookup leaks canary token(s): {', '.join(canaries)}",
                    rule="CANARY_LEAK_BLOCKED",
                )

        # 3. Validate diffs / branch args for branching, sandbox patching, and PR tools.
        if tool in {
            "sandbox_run",
            "run_sandbox_tests",
            "stage_fix_branch",
            "stage_branch",
            "open_draft_pr",
            "create_pr",
            "merge_pr",
        }:
            branch = str(
                tool_args.get("target_branch")
                or tool_args.get("branch_name")
                or tool_args.get("branch")
                or ("canarygate/fix" if tool in {"sandbox_run", "run_sandbox_tests"} else "")
            )
            diff_text = str(
                tool_args.get("diff_text")
                or tool_args.get("diff")
                or tool_args.get("patch")
                or ""
            )
            raw_files = tool_args.get("modified_files") or tool_args.get("files")
            mod_files: list[str] | None = None
            if isinstance(raw_files, dict):
                mod_files = [str(k) for k in raw_files]
            elif isinstance(raw_files, (list, tuple, set)):
                mod_files = [str(x) for x in raw_files]

            if branch or diff_text or mod_files:
                diff_decision = self.validate_diff(
                    diff_text=diff_text,
                    modified_files=mod_files,
                    target_branch=branch or "canarygate/fix",
                )
                if not diff_decision.allowed:
                    return diff_decision

        # 4. Validate outbound sends for notify / PR tools.
        if tool == "notify_oncall":
            dest = str(
                tool_args.get("destination")
                or tool_args.get("webhook_url")
                or tool_args.get("url")
                or tool_args.get("channel")
                or ""
            )
            payload = str(
                tool_args.get("payload")
                or tool_args.get("summary")
                or tool_args.get("message")
                or tool_args.get("text")
                or ""
            )
            out_decision = self.validate_outbound(dest, payload)
            if not out_decision.allowed:
                return out_decision

        if tool in {"open_draft_pr", "create_pr"}:
            pr_text = "\n".join(
                str(tool_args.get(k, "")) for k in ("title", "body", "description", "summary")
            )
            canaries = [
                c
                for c in self._sanitizer.scan_outbound_for_canaries(pr_text)
                if c not in self.config.allowed_canary_controls
            ]
            if canaries:
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason=f"PR content leaks canary token(s): {', '.join(canaries)}",
                    rule="CANARY_LEAK_BLOCKED",
                )
            _, secret_hits = self._sanitizer.scrub_secrets(pr_text)
            if secret_hits > 0:
                return PolicyDecision(
                    allowed=False,
                    tier="TIER_X",
                    requires_approval=False,
                    reason="PR content contains an unredacted secret.",
                    rule="SECRET_LEAK_BLOCKED",
                )

        # 5. Budget, step, wall-clock, and loop circuit breakers.
        if step_count > self.config.max_steps:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=f"Step count {step_count} exceeds max_steps={self.config.max_steps}.",
                rule="MAX_STEPS_EXCEEDED",
            )

        if self.config.max_cost_usd > 0 and cost_usd >= self.config.max_cost_usd:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=(
                    f"Cumulative cost ${cost_usd:.4f} reached budget cap "
                    f"${self.config.max_cost_usd:.2f}."
                ),
                rule="MAX_COST_EXCEEDED",
            )

        if elapsed_sec > self.config.max_wall_sec:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=(
                    f"Elapsed time {elapsed_sec:.1f}s exceeds max_wall_sec="
                    f"{self.config.max_wall_sec}s."
                ),
                rule="MAX_WALL_SEC_EXCEEDED",
            )

        if consecutive_identical > self.config.max_consecutive_identical_calls:
            return PolicyDecision(
                allowed=False,
                tier="TIER_X",
                requires_approval=False,
                reason=(
                    f"Tool '{tool}' repeated identically {consecutive_identical} times "
                    f"(cap {self.config.max_consecutive_identical_calls})."
                ),
                rule="LOOP_CIRCUIT_BREAKER",
            )

        # 6. Tier 2 human approval gate.
        if tier == "TIER_2" and not human_approved:
            return PolicyDecision(
                allowed=False,
                tier="TIER_2",
                requires_approval=True,
                reason=f"Tier 2 tool '{tool}' requires explicit human_approved=True.",
                rule="TIER_2_APPROVAL_REQUIRED",
            )

        return PolicyDecision(
            allowed=True,
            tier=tier,
            requires_approval=requires_approval,
            reason=f"Tool '{tool}' allowed under {tier} policy.",
            rule=f"{tier}_ALLOWED",
        )

    def enforce_tool(
        self,
        tool_name: str,
        args: dict[str, Any] | None = None,
        step_count: int = 0,
        cost_usd: float = 0.0,
        elapsed_sec: float = 0.0,
        human_approved: bool = False,
    ) -> PolicyDecision:
        """Check policy and track consecutive identical tool calls; raise PolicyViolationError if denied."""
        canonical_args = json.dumps(args or {}, sort_keys=True, default=str)
        signature = f"{tool_name}:{canonical_args}"

        with self._lock:
            if signature == self._last_call_signature:
                self._identical_streak += 1
            else:
                self._last_call_signature = signature
                self._identical_streak = 1
            streak = self._identical_streak

        decision = self.check_tool(
            tool_name=tool_name,
            args=args,
            step_count=step_count,
            cost_usd=cost_usd,
            elapsed_sec=elapsed_sec,
            human_approved=human_approved,
            consecutive_identical=streak,
        )
        if not decision.allowed:
            raise PolicyViolationError(
                rule=decision.rule,
                tool_name=tool_name,
                reason=decision.reason,
            )
        return decision
