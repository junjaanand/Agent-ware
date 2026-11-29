"""Multi-provider LangChain chat router with Groq primary, Gemini fallback, and cost metering."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from src.config import Settings, get_settings
from src.safety.audit_logger import AuditLogger
from src.safety.kill_switch import KillSwitchError, RunKillHandle
from src.safety.sanitizer import Sanitizer

# USD per 1M tokens: (input_per_1m, output_per_1m)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "qwen/qwen3.8-27b": (0.20, 0.60),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "llama3-70b-8192": (0.59, 0.79),
    "llama3-8b-8192": (0.05, 0.08),
    "mixtral-8x7b-32768": (0.24, 0.24),
    "gemini-3.8-flash": (0.15, 0.60),
    "gemini-3.7-flash": (0.15, 0.60),
    "gemini-3.6-flash": (0.15, 0.60),
    "gemini-3.5-flash": (0.15, 0.60),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-flash-lite": (0.08, 0.30),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "claude-3-5-haiku": (0.80, 4.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-7-sonnet": (3.00, 15.00),
}

GROQ_FALLBACK_MODELS: tuple[str, ...] = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
)

GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
)


class LLMUnavailableError(RuntimeError):
    """Raised when no configured LLM provider succeeds."""


@dataclass
class LLMResponse:
    """Normalized result returned by ``LLMRouter.ainvoke``."""

    content: str
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    duration_ms: int
    parsed: dict[str, Any] | None = None
    fallback_used: bool = False
    errors: list[str] = field(default_factory=list)


def estimate_cost_usd(model: str, tokens_in: int, tokens_out: int, provider: str = "") -> float:
    """Estimate USD cost for a single LLM call based on model pricing table."""
    if provider == "ollama":
        return 0.0

    normalized = (model or "").lower().strip()
    in_rate, out_rate = (0.20, 0.60)
    for prefix, rates in MODEL_PRICING_PER_1M.items():
        if prefix in normalized:
            in_rate, out_rate = rates
            break

    cost = (max(0, tokens_in) / 1_000_000.0) * in_rate + (
        max(0, tokens_out) / 1_000_000.0
    ) * out_rate
    return round(cost, 6)


def extract_json_object(text: str) -> dict[str, Any]:
    """Extract a JSON object from raw LLM output, stripping think blocks and markdown fences."""
    if not text:
        raise ValueError("Empty LLM response")

    # Strip reasoning <think>...</think> blocks emitted by reasoning models (e.g. Qwen3)
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()

    try:
        loaded = json.loads(cleaned)
        if isinstance(loaded, dict):
            return loaded
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence_match:
        candidate = fence_match.group(1).strip()
        loaded = json.loads(candidate)
        if isinstance(loaded, dict):
            return loaded

    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = cleaned[first_brace : last_brace + 1]
        loaded = json.loads(candidate)
        if isinstance(loaded, dict):
            return loaded

    raise ValueError("Could not parse a JSON object from LLM response")


def _coerce_messages(messages: Sequence[BaseMessage | dict[str, str]]) -> list[BaseMessage]:
    """Convert dict messages into LangChain ``BaseMessage`` instances."""
    out: list[BaseMessage] = []
    for msg in messages:
        if isinstance(msg, BaseMessage):
            out.append(msg)
            continue
        role = str(msg.get("role", "user")).lower()
        content = str(msg.get("content", ""))
        if role == "system":
            out.append(SystemMessage(content=content))
        elif role in ("assistant", "ai"):
            out.append(AIMessage(content=content))
        else:
            out.append(HumanMessage(content=content))
    return out


def _extract_content_text(message: Any) -> str:
    """Normalize LangChain AIMessage content (string or structured content blocks)."""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content)


def _extract_usage_tokens(
    message: Any, prompt_messages: Sequence[BaseMessage], response_text: str
) -> tuple[int, int]:
    """Extract input/output token counts from LangChain response metadata with char fallback."""
    usage_meta = getattr(message, "usage_metadata", None)
    if isinstance(usage_meta, dict):
        tin = int(usage_meta.get("input_tokens") or usage_meta.get("prompt_tokens") or 0)
        tout = int(usage_meta.get("output_tokens") or usage_meta.get("completion_tokens") or 0)
        if tin or tout:
            return tin, tout

    resp_meta = getattr(message, "response_metadata", None)
    if isinstance(resp_meta, dict):
        token_usage = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
        if isinstance(token_usage, dict):
            tin = int(token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0)
            tout = int(
                token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0
            )
            if tin or tout:
                return tin, tout

    in_chars = sum(len(_extract_content_text(m)) for m in prompt_messages)
    return max(1, in_chars // 4), max(1, len(response_text) // 4)


def _is_model_not_found_error(exc: Exception) -> bool:
    """Return True if an exception indicates a deprecated/missing model ID on the provider."""
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "model_not_found",
            "does not exist",
            "no longer available",
            "not_found",
            "404",
            "decommissioned",
        )
    )


def _is_rate_limit_or_transient(exc: Exception) -> bool:
    """Return True if an exception represents a rate limit, quota exhaustion, or provider API error."""
    msg = str(exc).lower()
    indicators = (
        "429",
        "rate limit",
        "rate_limit",
        "quota",
        "resourceexhausted",
        "resource_exhausted",
        "too many requests",
        "timeout",
        "timed out",
        "503",
        "502",
        "500",
        "api key",
        "invalid_api_key",
        "permission_denied",
        "unauthorized",
        "401",
        "403",
        "400",
        "404",
        "connect",
    )
    return any(tok in msg for tok in indicators)


class LLMRouter:
    """Multi-provider LangChain chat router with automatic model & provider failover.

    Default priority in ``LLM_PROVIDER=auto`` mode:
    1. Groq (``ChatGroq``) — primary for sub-second tool reasoning
    2. Google Gemini (``ChatGoogleGenerativeAI``) — automatic fallback on 429/API error
    3. OpenAI (``ChatOpenAI``)
    4. Anthropic (``ChatAnthropic``)
    5. Local Ollama (when ``LLM_PROVIDER=ollama`` or no cloud keys configured)
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._sanitizer = Sanitizer()
        self._resolved_models: dict[str, str] = {}
        self.total_tokens_in: int = 0
        self.total_tokens_out: int = 0
        self.total_cost_usd: float = 0.0
        self.calls_count: int = 0
        self.active_provider: str | None = None
        self.active_model: str | None = None

    def get_provider_chain(self) -> list[tuple[str, str]]:
        """Return ordered list of ``(provider_name, model_name)`` to attempt."""
        s = self.settings
        configured: dict[str, tuple[bool, str]] = {
            "groq": (bool(s.groq_api_key.strip()), self._resolved_models.get("groq", s.groq_model)),
            "gemini": (
                bool(s.gemini_api_key.strip()),
                self._resolved_models.get("gemini", s.gemini_model),
            ),
            "openai": (
                bool(s.openai_api_key.strip()),
                self._resolved_models.get("openai", s.openai_model),
            ),
            "anthropic": (
                bool(s.anthropic_api_key.strip()),
                self._resolved_models.get("anthropic", s.anthropic_model),
            ),
            "ollama": (bool(s.ollama_base_url.strip()), s.ollama_model),
        }

        mode = (s.llm_provider or "auto").strip().lower()
        if mode == "ollama":
            return [("ollama", s.ollama_model)]

        default_order = ["groq", "gemini", "openai", "anthropic"]
        if mode in configured and mode != "auto":
            ordered = [mode] + [p for p in default_order if p != mode]
        else:
            ordered = default_order

        chain: list[tuple[str, str]] = []
        for prov in ordered:
            has_key, model_name = configured[prov]
            if has_key:
                chain.append((prov, model_name))

        if not chain and configured["ollama"][0]:
            chain.append(("ollama", s.ollama_model))
        return chain

    def _candidate_models_for_provider(self, provider: str, primary_model: str) -> list[str]:
        """Return ordered model IDs to try for a provider if the primary model is unavailable."""
        candidates = [primary_model]
        if provider == "groq":
            for m in GROQ_FALLBACK_MODELS:
                if m not in candidates:
                    candidates.append(m)
        elif provider == "gemini":
            for m in GEMINI_FALLBACK_MODELS:
                if m not in candidates:
                    candidates.append(m)
        return candidates

    def get_configured_providers(self) -> list[dict[str, Any]]:
        """Return non-secret summary of configured LLM providers for health checks."""
        s = self.settings
        return [
            {
                "provider": "groq",
                "configured": bool(s.groq_api_key.strip()),
                "model": self._resolved_models.get("groq", s.groq_model),
            },
            {
                "provider": "gemini",
                "configured": bool(s.gemini_api_key.strip()),
                "model": self._resolved_models.get("gemini", s.gemini_model),
            },
            {"provider": "openai", "configured": bool(s.openai_api_key.strip()), "model": s.openai_model},
            {
                "provider": "anthropic",
                "configured": bool(s.anthropic_api_key.strip()),
                "model": s.anthropic_model,
            },
            {
                "provider": "ollama",
                "configured": (s.llm_provider or "").lower() == "ollama",
                "model": s.ollama_model,
            },
        ]

    def _build_chat_model(
        self,
        provider: str,
        model: str,
        *,
        temperature: float,
        max_tokens: int,
        gemini_vertexai: bool = False,
    ) -> Any:
        """Instantiate the requested LangChain chat model client."""
        s = self.settings
        if provider == "groq":
            from langchain_groq import ChatGroq

            return ChatGroq(
                model=model,
                api_key=s.groq_api_key.strip(),
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=35.0,
                max_retries=1,
            )

        if provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            key = s.gemini_api_key.strip()
            kwargs: dict[str, Any] = {
                "model": model,
                "api_key": key,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "request_timeout": 35.0,
                "retries": 1,
            }
            if gemini_vertexai:
                kwargs["vertexai"] = True
            return ChatGoogleGenerativeAI(**kwargs)

        if provider == "openai":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=model,
                api_key=s.openai_api_key.strip(),
                temperature=temperature,
                max_completion_tokens=max_tokens,
                timeout=35.0,
                max_retries=1,
            )

        if provider == "anthropic":
            from langchain_anthropic import ChatAnthropic

            return ChatAnthropic(
                model_name=model,
                api_key=s.anthropic_api_key.strip(),
                temperature=temperature,
                max_tokens_to_sample=max_tokens,
                timeout=35.0,
                max_retries=1,
            )

        if provider == "ollama":
            from langchain_openai import ChatOpenAI

            base = s.ollama_base_url.rstrip("/")
            return ChatOpenAI(
                model=model,
                api_key="ollama",
                base_url=f"{base}/v1",
                temperature=temperature,
                max_completion_tokens=max_tokens,
                timeout=45.0,
                max_retries=0,
            )

        raise ValueError(f"Unsupported LLM provider: {provider}")

    async def _invoke_single_provider(
        self,
        provider: str,
        model: str,
        lc_messages: list[BaseMessage],
        *,
        temperature: float,
        max_tokens: int,
        timeout_sec: float,
    ) -> tuple[str, str, int, int]:
        """Invoke a provider, trying fallback models cleanly if the configured model returns 404."""
        if provider == "ollama":
            base = self.settings.ollama_base_url.rstrip("/")
            async with httpx.AsyncClient(timeout=1.5) as client:
                resp = await client.get(f"{base}/api/tags")
                resp.raise_for_status()

        candidate_models = self._candidate_models_for_provider(provider, model)
        last_exc: Exception | None = None

        for cand_model in candidate_models:
            # Standard API mode first (works for both AIza... and AQ... Google GenAI keys);
            # retry with vertexai=True only if needed.
            vertex_modes = (
                [False, True]
                if (provider == "gemini" and self.settings.gemini_api_key.strip().startswith("AQ."))
                else [False]
            )
            for vertex_flag in vertex_modes:
                try:
                    chat_model = self._build_chat_model(
                        provider,
                        cand_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        gemini_vertexai=vertex_flag,
                    )
                    msg = await asyncio.wait_for(
                        chat_model.ainvoke(lc_messages),
                        timeout=max(timeout_sec, 50.0) if provider == "gemini" else timeout_sec,
                    )
                    text = _extract_content_text(msg)
                    tin, tout = _extract_usage_tokens(msg, lc_messages, text)
                    self._resolved_models[provider] = cand_model
                    return cand_model, text, tin, tout
                except (KillSwitchError, asyncio.CancelledError):
                    raise
                except Exception as exc:
                    last_exc = exc
                    if _is_model_not_found_error(exc):
                        break  # try next model ID in candidate_models
                    if vertex_flag is False and len(vertex_modes) > 1:
                        # Only try vertexai=True if standard mode failed with auth error
                        if "401" in str(exc) or "api key" in str(exc).lower():
                            continue
                    raise

        assert last_exc is not None
        raise last_exc

    async def ainvoke(
        self,
        messages: Sequence[BaseMessage | dict[str, str]],
        *,
        structured_schema: type[BaseModel] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
        timeout_sec: float = 40.0,
        kill_handle: RunKillHandle | None = None,
        audit: AuditLogger | None = None,
        phase: str = "llm",
    ) -> LLMResponse:
        """Invoke primary LLM and automatically fail over on 429/rate-limit/API errors."""
        if kill_handle is not None and kill_handle.is_aborted:
            raise KillSwitchError("Run aborted by Kill Switch before LLM call")

        lc_messages = _coerce_messages(messages)
        if structured_schema is not None:
            schema_json = json.dumps(structured_schema.model_json_schema(), indent=2)
            schema_hint = SystemMessage(
                content=(
                    "You MUST reply with a single valid JSON object matching this JSON Schema "
                    "(no markdown prose outside JSON):\n"
                    f"{schema_json}"
                )
            )
            lc_messages = [schema_hint, *lc_messages]

        chain = self.get_provider_chain()
        if not chain:
            raise LLMUnavailableError(
                "No LLM provider key configured. Set GROQ_API_KEY, GEMINI_API_KEY, "
                "OPENAI_API_KEY, ANTHROPIC_API_KEY, or LLM_PROVIDER=ollama in .env."
            )

        errors: list[str] = []
        t0 = time.perf_counter()

        for idx, (provider, primary_model) in enumerate(chain):
            if kill_handle is not None and kill_handle.is_aborted:
                raise KillSwitchError("Run aborted by Kill Switch during LLM failover")

            try:
                used_model, text, tin, tout = await self._invoke_single_provider(
                    provider,
                    primary_model,
                    lc_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_sec=timeout_sec,
                )
                parsed: dict[str, Any] | None = None
                if structured_schema is not None:
                    raw_dict = extract_json_object(text)
                    validated = structured_schema.model_validate(raw_dict)
                    parsed = validated.model_dump()

                duration_ms = int((time.perf_counter() - t0) * 1000)
                cost = estimate_cost_usd(used_model, tin, tout, provider=provider)
                self.total_tokens_in += tin
                self.total_tokens_out += tout
                self.total_cost_usd = round(self.total_cost_usd + cost, 6)
                self.calls_count += 1
                self.active_provider = provider
                self.active_model = used_model
                fallback_used = idx > 0 or used_model != primary_model

                if audit is not None:
                    audit.log(
                        phase=phase,
                        actor="agent",
                        event_type="llm_call",
                        tool_name=f"llm:{provider}/{used_model}",
                        args_sanitized={"fallback_used": fallback_used, "prior_errors": errors},
                        policy_verdict="ALLOW",
                        result_summary=f"{provider}/{used_model} responded ({tin} in / {tout} out, ${cost:.5f})",
                        tokens_in=tin,
                        tokens_out=tout,
                        cost_usd=cost,
                        duration_ms=duration_ms,
                    )

                return LLMResponse(
                    content=text,
                    provider=provider,
                    model=used_model,
                    tokens_in=tin,
                    tokens_out=tout,
                    cost_usd=cost,
                    duration_ms=duration_ms,
                    parsed=parsed,
                    fallback_used=fallback_used,
                    errors=errors,
                )
            except (KillSwitchError, asyncio.CancelledError):
                raise
            except Exception as exc:
                safe_err, _ = self._sanitizer.scrub_secrets(str(exc))
                err_msg = f"{provider}/{primary_model}: {type(exc).__name__}: {safe_err[:240]}"
                errors.append(err_msg)
                if audit is not None:
                    audit.log(
                        phase=phase,
                        actor="agent",
                        event_type="llm_fallback" if idx + 1 < len(chain) else "llm_error",
                        tool_name=f"llm:{provider}/{primary_model}",
                        policy_verdict="FALLBACK" if _is_rate_limit_or_transient(exc) else "ERROR",
                        result_summary=err_msg,
                    )
                continue

        raise LLMUnavailableError("All configured LLM providers failed: " + " | ".join(errors))
