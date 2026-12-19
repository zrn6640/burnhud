#!/usr/bin/env python3
"""
BurnHUD Local Prototype — Zero-dependency, privacy-safe AI token & spend HUD.

Reads ONLY local usage telemetry metadata (timestamps, model names, token counts,
and rate limit status) from:
  - OpenAI Codex CLI: ~/.codex/sessions/**/*.jsonl
  - Claude Code:      ~/.claude/projects/**/*.jsonl
  - Gemini CLI:       ~/.gemini/tmp/**/chats/*.json and *.jsonl

NEVER reads, stores, or exposes prompts, code, repo names, or file paths.
Pure Python 3 standard library. Zero pip dependencies.
"""

from __future__ import annotations

import argparse
import glob
import http.server
import json
import math
import os
import re
import signal
import socketserver
import sys
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


VERSION = "0.1.0-local"

# ---------------------------------------------------------------------------
# Pricing Table (USD per 1,000,000 tokens — API-Equivalent Reference Rates)
# ---------------------------------------------------------------------------
# Tuple / dict keys: input, cached_input, cache_write, output
MODEL_PRICING_RULES: List[Tuple[str, Dict[str, float]]] = [
    # OpenAI / Codex next-gen & current models (more specific prefixes first)
    ("gpt-6.3-astra", {"input": 2.50, "cached_input": 0.25, "cache_write": 2.50, "output": 15.00}),
    ("gpt-6.2-astra", {"input": 2.00, "cached_input": 0.20, "cache_write": 2.00, "output": 12.00}),
    ("gpt-6.2-sol", {"input": 1.50, "cached_input": 0.15, "cache_write": 1.50, "output": 10.00}),
    ("gpt-6", {"input": 2.00, "cached_input": 0.20, "cache_write": 2.00, "output": 12.00}),
    ("gpt-5.2-pro", {"input": 15.00, "cached_input": 1.50, "cache_write": 15.00, "output": 120.00}),
    ("gpt-5-pro", {"input": 15.00, "cached_input": 1.50, "cache_write": 15.00, "output": 120.00}),
    ("gpt-5-nano", {"input": 0.05, "cached_input": 0.005, "cache_write": 0.05, "output": 0.40}),
    ("gpt-5-mini", {"input": 0.25, "cached_input": 0.025, "cache_write": 0.25, "output": 2.00}),
    ("gpt-5.1-codex-mini", {"input": 0.25, "cached_input": 0.025, "cache_write": 0.25, "output": 2.00}),
    ("gpt-5", {"input": 1.25, "cached_input": 0.125, "cache_write": 1.25, "output": 10.00}),
    ("codex-mini", {"input": 1.50, "cached_input": 0.375, "cache_write": 1.50, "output": 6.00}),
    ("o3-pro", {"input": 20.00, "cached_input": 5.00, "cache_write": 20.00, "output": 80.00}),
    ("o3-mini", {"input": 1.10, "cached_input": 0.275, "cache_write": 1.10, "output": 4.40}),
    ("o4-mini", {"input": 1.10, "cached_input": 0.275, "cache_write": 1.10, "output": 4.40}),
    ("o3", {"input": 2.00, "cached_input": 0.50, "cache_write": 2.00, "output": 8.00}),
    ("o1-mini", {"input": 1.10, "cached_input": 0.55, "cache_write": 1.10, "output": 4.40}),
    ("o1", {"input": 15.00, "cached_input": 7.50, "cache_write": 15.00, "output": 60.00}),
    ("gpt-4.1-nano", {"input": 0.10, "cached_input": 0.025, "cache_write": 0.10, "output": 0.40}),
    ("gpt-4.1-mini", {"input": 0.40, "cached_input": 0.10, "cache_write": 0.40, "output": 1.60}),
    ("gpt-4.1", {"input": 2.00, "cached_input": 0.50, "cache_write": 2.00, "output": 8.00}),
    ("gpt-4o-mini", {"input": 0.15, "cached_input": 0.075, "cache_write": 0.15, "output": 0.60}),
    ("gpt-4o", {"input": 2.50, "cached_input": 1.25, "cache_write": 2.50, "output": 10.00}),
    # Anthropic / Claude Code models
    ("claude-opus-4-6", {"input": 5.00, "cached_input": 0.50, "cache_write": 6.25, "output": 25.00}),
    ("claude-opus-4-5", {"input": 5.00, "cached_input": 0.50, "cache_write": 6.25, "output": 25.00}),
    ("claude-opus-4", {"input": 15.00, "cached_input": 1.50, "cache_write": 18.75, "output": 75.00}),
    ("claude-sonnet-4", {"input": 3.00, "cached_input": 0.30, "cache_write": 3.75, "output": 15.00}),
    ("claude-3-7-sonnet", {"input": 3.00, "cached_input": 0.30, "cache_write": 3.75, "output": 15.00}),
    ("claude-3-5-sonnet", {"input": 3.00, "cached_input": 0.30, "cache_write": 3.75, "output": 15.00}),
    ("claude-haiku-4", {"input": 1.00, "cached_input": 0.10, "cache_write": 1.25, "output": 5.00}),
    ("claude-3-5-haiku", {"input": 0.80, "cached_input": 0.08, "cache_write": 1.00, "output": 4.00}),
    ("claude-3-opus", {"input": 15.00, "cached_input": 1.50, "cache_write": 18.75, "output": 75.00}),
    # Google / Gemini CLI models
    ("gemini-3.1-pro", {"input": 2.00, "cached_input": 0.20, "cache_write": 2.00, "output": 12.00}),
    ("gemini-3-pro", {"input": 2.00, "cached_input": 0.20, "cache_write": 2.00, "output": 12.00}),
    ("gemini-3-flash", {"input": 0.50, "cached_input": 0.05, "cache_write": 0.50, "output": 3.00}),
    ("gemini-2.5-pro", {"input": 1.25, "cached_input": 0.3125, "cache_write": 1.25, "output": 10.00}),
    ("gemini-2.5-flash-lite", {"input": 0.10, "cached_input": 0.025, "cache_write": 0.10, "output": 0.40}),
    ("gemini-2.5-flash", {"input": 0.30, "cached_input": 0.075, "cache_write": 0.30, "output": 2.50}),
    ("gemini-2.0-flash", {"input": 0.10, "cached_input": 0.025, "cache_write": 0.10, "output": 0.40}),
]

PROVIDER_FALLBACK_PRICING: Dict[str, Dict[str, float]] = {
    "codex": {"input": 1.50, "cached_input": 0.15, "cache_write": 1.50, "output": 10.00},
    "claude": {"input": 3.00, "cached_input": 0.30, "cache_write": 3.75, "output": 15.00},
    "gemini": {"input": 1.25, "cached_input": 0.3125, "cache_write": 1.25, "output": 10.00},
}

PROVIDER_LABELS: Dict[str, str] = {
    "codex": "OpenAI Codex",
    "claude": "Claude Code",
    "gemini": "Gemini CLI",
}

_MODEL_SAFE_RE = re.compile(r"[^A-Za-z0-9._:/-]+")


def sanitize_model_name(raw: Any, fallback: str = "unknown") -> str:
    """Allow only clean model identifier characters; never expose arbitrary text or paths."""
    if not isinstance(raw, str):
        return fallback
    s = raw.strip()
    if not s or "/" in s and s.startswith("/"):
        return fallback
    # Strip provider prefix like "models/gemini-2.5-pro" or "anthropic/claude-..."
    if "/" in s:
        s = s.split("/")[-1]
    s = _MODEL_SAFE_RE.sub("", s)[:64]
    return s or fallback


def resolve_model_pricing(model: str, provider: str = "codex") -> Dict[str, float]:
    """Match a model identifier to its USD per-1M token API-equivalent pricing."""
    norm = sanitize_model_name(model, "").lower().replace(".", ".").replace("_", "-")
    # Handle dot/dash normalization for Claude names like claude-opus-4.5 -> claude-opus-4-5
    norm_claude = norm.replace("4.6", "4-6").replace("4.5", "4-5").replace("3.7", "3-7").replace("3.5", "3-5")
    for prefix, rates in MODEL_PRICING_RULES:
        if norm.startswith(prefix) or norm_claude.startswith(prefix):
            return rates
    # Substring fallback for version-prefixed or vendor-tagged names
    for prefix, rates in MODEL_PRICING_RULES:
        if prefix in norm or prefix in norm_claude:
            return rates
    return PROVIDER_FALLBACK_PRICING.get(provider, PROVIDER_FALLBACK_PRICING["codex"])


def calculate_cost_usd(
    model: str,
    provider: str,
    uncached_input: int,
    cached_input: int,
    cache_write: int,
    output_tokens: int,
) -> Tuple[float, float]:
    """
    Compute (actual_api_equiv_cost_usd, uncached_baseline_cost_usd).
    All token counts are non-negative integers; rates are USD per 1M tokens.
    """
    rates = resolve_model_pricing(model, provider)
    u_in = max(0, int(uncached_input))
    c_in = max(0, int(cached_input))
    cw = max(0, int(cache_write))
    out = max(0, int(output_tokens))

    actual = (
        u_in * rates["input"]
        + c_in * rates["cached_input"]
        + cw * rates["cache_write"]
        + out * rates["output"]
    ) / 1_000_000.0

    # Baseline if cached reads had been billed at standard input price
    baseline = (
        (u_in + c_in + cw) * rates["input"]
        + out * rates["output"]
    ) / 1_000_000.0
    return actual, baseline


def parse_timestamp(ts: Any, fallback_epoch: float = 0.0) -> float:
    """Parse ISO-8601 string or numeric timestamp into UTC epoch seconds."""
    if isinstance(ts, (int, float)):
        val = float(ts)
        # Convert milliseconds to seconds if needed
        if val > 1e12:
            val /= 1000.0
        return val if val > 0 else fallback_epoch
    if isinstance(ts, str) and ts.strip():
        s = ts.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            pass
    return fallback_epoch


def safe_int(v: Any) -> int:
    try:
        iv = int(v)
        return iv if iv > 0 else 0
    except (TypeError, ValueError):
        return 0


def format_duration_human(seconds: float) -> str:
    if seconds <= 0:
        return "now"
    total_mins = int(seconds // 60)
    days, rem = divmod(total_mins, 1440)
    hours, mins = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{max(1, mins)}m"


# ---------------------------------------------------------------------------
# Privacy-Safe Parsed Event & Session Structures
# ---------------------------------------------------------------------------

@dataclass
class UsageEvent:
    __slots__ = (
        "ts",
        "provider",
        "model",
        "uncached_input",
        "cached_input",
        "cache_write",
        "output_tokens",
        "reasoning_tokens",
    )
    ts: float
    provider: str
    model: str
    uncached_input: int
    cached_input: int
    cache_write: int
    output_tokens: int
    reasoning_tokens: int

    @property
    def total_input(self) -> int:
        return self.uncached_input + self.cached_input + self.cache_write

    @property
    def total_tokens(self) -> int:
        return self.total_input + self.output_tokens


@dataclass
class QuotaSnapshot:
    provider: str
    plan_type: str
    limit_id: str
    used_percent: float
    window_minutes: int
    resets_at: Optional[int]
    observed_ts: float


@dataclass
class ParsedSession:
    provider: str
    events: List[UsageEvent] = field(default_factory=list)
    # Optional final session total (for Codex final total_token_usage verification)
    final_total_input: int = 0
    final_cached_input: int = 0
    final_cache_write: int = 0
    final_output: int = 0
    final_reasoning: int = 0
    final_model: str = "unknown"
    latest_ts: float = 0.0
    latest_quota: Optional[QuotaSnapshot] = None


# ---------------------------------------------------------------------------
# Read-Only, Privacy-Safe Log Parsers
# ---------------------------------------------------------------------------

def parse_codex_file(path: str, file_mtime: float = 0.0) -> ParsedSession:
    """
    Parse a single Codex CLI session JSONL file.
    Fast-filters lines by substring ('"token_count"' / '"turn_context"') before json.loads
    so 80MB+ rollout files scan in milliseconds without touching prompts or tool payloads.
    """
    session = ParsedSession(provider="codex")
    current_model = "gpt-5"
    prev_total_sig: Optional[Tuple[int, int, int, int, int]] = None

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                has_tc = '"turn_context"' in line
                has_tok = '"token_count"' in line
                if not (has_tc or has_tok):
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(obj, dict):
                    continue

                ev_type = obj.get("type")
                payload = obj.get("payload")
                if not isinstance(payload, dict):
                    continue

                if ev_type == "turn_context":
                    m = payload.get("model")
                    if m:
                        current_model = sanitize_model_name(m, current_model)
                    continue

                if ev_type != "event_msg" or payload.get("type") != "token_count":
                    continue

                ts = parse_timestamp(obj.get("timestamp"), file_mtime)
                if ts > session.latest_ts:
                    session.latest_ts = ts

                # Rate limits extraction (numeric/plan metadata only)
                rl = payload.get("rate_limits")
                if isinstance(rl, dict):
                    primary = rl.get("primary")
                    if isinstance(primary, dict) and primary.get("used_percent") is not None:
                        try:
                            used_pct = float(primary.get("used_percent"))
                            win_mins = int(primary.get("window_minutes") or 0)
                            resets_raw = primary.get("resets_at")
                            resets_at = int(resets_raw) if resets_raw is not None else None
                            plan_type = sanitize_model_name(rl.get("plan_type"), "standard").lower()
                            limit_id = sanitize_model_name(rl.get("limit_id"), "codex").lower()
                            if session.latest_quota is None or ts >= session.latest_quota.observed_ts:
                                session.latest_quota = QuotaSnapshot(
                                    provider="codex",
                                    plan_type=plan_type,
                                    limit_id=limit_id,
                                    used_percent=max(0.0, min(100.0, used_pct)),
                                    window_minutes=max(0, win_mins),
                                    resets_at=resets_at,
                                    observed_ts=ts,
                                )
                        except (TypeError, ValueError):
                            pass

                info = payload.get("info")
                if not isinstance(info, dict):
                    continue

                tot = info.get("total_token_usage")
                last = info.get("last_token_usage")
                tot_sig: Optional[Tuple[int, int, int, int, int]] = None

                if isinstance(tot, dict):
                    t_in = safe_int(tot.get("input_tokens"))
                    t_cached = min(t_in, safe_int(tot.get("cached_input_tokens")))
                    t_cw = min(max(0, t_in - t_cached), safe_int(tot.get("cache_write_input_tokens")))
                    t_out = safe_int(tot.get("output_tokens"))
                    t_reas = safe_int(tot.get("reasoning_output_tokens"))
                    t_all = safe_int(tot.get("total_tokens"))
                    tot_sig = (t_in, t_cached, t_cw, t_out, t_all)

                    # Always keep final cumulative snapshot for session all-time verification
                    if t_in + t_out >= session.final_total_input + session.final_output:
                        session.final_total_input = t_in
                        session.final_cached_input = t_cached
                        session.final_cache_write = t_cw
                        session.final_output = t_out
                        session.final_reasoning = t_reas
                        session.final_model = current_model

                # Deduplicate consecutive identical total_token_usage snapshots
                if tot_sig is not None and tot_sig == prev_total_sig:
                    continue
                if tot_sig is not None:
                    prev_total_sig = tot_sig

                if isinstance(last, dict):
                    l_in = safe_int(last.get("input_tokens"))
                    l_cached = min(l_in, safe_int(last.get("cached_input_tokens")))
                    l_cw = min(max(0, l_in - l_cached), safe_int(last.get("cache_write_input_tokens")))
                    l_uncached = max(0, l_in - l_cached - l_cw)
                    l_out = safe_int(last.get("output_tokens"))
                    l_reas = safe_int(last.get("reasoning_output_tokens"))
                    if l_in > 0 or l_out > 0:
                        session.events.append(
                            UsageEvent(
                                ts=ts,
                                provider="codex",
                                model=current_model,
                                uncached_input=l_uncached,
                                cached_input=l_cached,
                                cache_write=l_cw,
                                output_tokens=l_out,
                                reasoning_tokens=l_reas,
                            )
                        )
    except OSError:
        return session

    # If a file only had total_token_usage (or residual tokens not covered by last_token_usage),
    # add a synthetic residual event so all-time totals always equal sum of final total_token_usage.
    ev_in = sum(e.total_input for e in session.events)
    ev_cached = sum(e.cached_input for e in session.events)
    ev_cw = sum(e.cache_write for e in session.events)
    ev_out = sum(e.output_tokens for e in session.events)
    ev_reas = sum(e.reasoning_tokens for e in session.events)

    rem_in = max(0, session.final_total_input - ev_in)
    rem_cached = min(rem_in, max(0, session.final_cached_input - ev_cached))
    rem_cw = min(max(0, rem_in - rem_cached), max(0, session.final_cache_write - ev_cw))
    rem_uncached = max(0, rem_in - rem_cached - rem_cw)
    rem_out = max(0, session.final_output - ev_out)
    rem_reas = max(0, session.final_reasoning - ev_reas)
    if rem_in > 0 or rem_out > 0:
        session.events.append(
            UsageEvent(
                ts=session.latest_ts or file_mtime,
                provider="codex",
                model=session.final_model,
                uncached_input=rem_uncached,
                cached_input=rem_cached,
                cache_write=rem_cw,
                output_tokens=rem_out,
                reasoning_tokens=rem_reas,
            )
        )

    return session


def parse_claude_file(path: str, file_mtime: float = 0.0) -> ParsedSession:
    """
    Parse a Claude Code session JSONL file (~/.claude/projects/**/*.jsonl).
    Extracts assistant message.usage entries and deduplicates by requestId / message.id,
    retaining the final (highest-token / latest) chunk for streamed responses.
    """
    session = ParsedSession(provider="claude")
    # Deduplicated event storage: index -> UsageEvent
    ordered_events: List[Optional[UsageEvent]] = []
    req_index: Dict[str, int] = {}
    msg_index: Dict[str, int] = {}

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(obj, dict):
                    continue

                msg = obj.get("message")
                if not isinstance(msg, dict):
                    continue
                is_assistant = obj.get("type") == "assistant" or msg.get("role") == "assistant"
                if not is_assistant:
                    continue

                usage = msg.get("usage")
                if not isinstance(usage, dict):
                    continue

                # Anthropic schema: input_tokens is NON-cached input; cache_creation & cache_read are additive
                u_in = safe_int(usage.get("input_tokens"))
                c_write = safe_int(usage.get("cache_creation_input_tokens"))
                c_read = safe_int(usage.get("cache_read_input_tokens"))
                out = safe_int(usage.get("output_tokens"))
                if u_in == 0 and c_write == 0 and c_read == 0 and out == 0:
                    continue

                model = sanitize_model_name(msg.get("model") or obj.get("model"), "claude-sonnet-4")
                ts = parse_timestamp(obj.get("timestamp"), file_mtime)
                if ts > session.latest_ts:
                    session.latest_ts = ts

                ev = UsageEvent(
                    ts=ts,
                    provider="claude",
                    model=model,
                    uncached_input=u_in,
                    cached_input=c_read,
                    cache_write=c_write,
                    output_tokens=out,
                    reasoning_tokens=0,
                )

                req_id = obj.get("requestId")
                msg_id = msg.get("id")
                req_key = str(req_id).strip() if isinstance(req_id, str) and req_id.strip() else None
                msg_key = str(msg_id).strip() if isinstance(msg_id, str) and msg_id.strip() else None

                existing_idx: Optional[int] = None
                if req_key and req_key in req_index:
                    existing_idx = req_index[req_key]
                elif msg_key and msg_key in msg_index:
                    existing_idx = msg_index[msg_key]

                if existing_idx is not None:
                    prev = ordered_events[existing_idx]
                    # Keep the chunk with higher total tokens (or latest timestamp if equal)
                    if prev is None or ev.total_tokens >= prev.total_tokens:
                        ordered_events[existing_idx] = ev
                    if req_key:
                        req_index[req_key] = existing_idx
                    if msg_key:
                        msg_index[msg_key] = existing_idx
                else:
                    idx = len(ordered_events)
                    ordered_events.append(ev)
                    if req_key:
                        req_index[req_key] = idx
                    if msg_key:
                        msg_index[msg_key] = idx
    except OSError:
        return session

    session.events = [e for e in ordered_events if e is not None]
    session.final_total_input = sum(e.total_input for e in session.events)
    session.final_cached_input = sum(e.cached_input for e in session.events)
    session.final_cache_write = sum(e.cache_write for e in session.events)
    session.final_output = sum(e.output_tokens for e in session.events)
    return session


def _extract_gemini_event(item: Dict[str, Any], default_model: str, fallback_ts: float) -> Optional[Tuple[Optional[str], UsageEvent]]:
    """Extract a single privacy-safe UsageEvent from a Gemini CLI message or log object."""
    model = sanitize_model_name(
        item.get("model") or item.get("modelVersion") or default_model,
        default_model,
    )
    ts = parse_timestamp(item.get("timestamp") or item.get("createTime"), fallback_ts)
    msg_id = item.get("id")
    dedup_id = str(msg_id).strip() if isinstance(msg_id, str) and msg_id.strip() else None

    tokens = item.get("tokens")
    if isinstance(tokens, dict):
        inp = safe_int(tokens.get("input"))
        cached = min(inp, safe_int(tokens.get("cached")))
        uncached = max(0, inp - cached)
        out = safe_int(tokens.get("output"))
        thoughts = safe_int(tokens.get("thoughts"))
        tool_toks = safe_int(tokens.get("tool"))
        total_out = out + thoughts + tool_toks
        if inp > 0 or total_out > 0:
            return dedup_id, UsageEvent(
                ts=ts,
                provider="gemini",
                model=model,
                uncached_input=uncached,
                cached_input=cached,
                cache_write=0,
                output_tokens=total_out,
                reasoning_tokens=thoughts,
            )

    um = item.get("usageMetadata") or item.get("usage_metadata")
    if isinstance(um, dict):
        prompt = safe_int(um.get("promptTokenCount"))
        cached = min(prompt, safe_int(um.get("cachedContentTokenCount")))
        uncached = max(0, prompt - cached)
        cand = safe_int(um.get("candidatesTokenCount"))
        thoughts = safe_int(um.get("thoughtsTokenCount"))
        total_out = cand + thoughts
        if prompt > 0 or total_out > 0:
            return dedup_id, UsageEvent(
                ts=ts,
                provider="gemini",
                model=model,
                uncached_input=uncached,
                cached_input=cached,
                cache_write=0,
                output_tokens=total_out,
                reasoning_tokens=thoughts,
            )

    usage = item.get("usage")
    if isinstance(usage, dict):
        inp = safe_int(usage.get("input_tokens") or usage.get("prompt_tokens"))
        cached = min(inp, safe_int(usage.get("cached_input_tokens") or usage.get("cached_tokens")))
        uncached = max(0, inp - cached)
        out = safe_int(usage.get("output_tokens") or usage.get("completion_tokens"))
        if inp > 0 or out > 0:
            return dedup_id, UsageEvent(
                ts=ts,
                provider="gemini",
                model=model,
                uncached_input=uncached,
                cached_input=cached,
                cache_write=0,
                output_tokens=out,
                reasoning_tokens=0,
            )

    return None


def parse_gemini_file(path: str, file_mtime: float = 0.0) -> ParsedSession:
    """Parse a Gemini CLI chat .json or .jsonl file (~/.gemini/tmp/**/chats/*.json[l])."""
    session = ParsedSession(provider="gemini")
    seen_ids: Dict[str, int] = {}
    ordered: List[UsageEvent] = []

    def add_item(item: Dict[str, Any], default_model: str, fallback_ts: float) -> None:
        extracted = _extract_gemini_event(item, default_model, fallback_ts)
        if not extracted:
            return
        dedup_id, ev = extracted
        if ev.ts > session.latest_ts:
            session.latest_ts = ev.ts
        if dedup_id and dedup_id in seen_ids:
            idx = seen_ids[dedup_id]
            if ev.total_tokens >= ordered[idx].total_tokens:
                ordered[idx] = ev
        else:
            if dedup_id:
                seen_ids[dedup_id] = len(ordered)
            ordered.append(ev)

    try:
        if path.endswith(".jsonl"):
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if not ('"tokens"' in line or '"usageMetadata"' in line or '"usage"' in line):
                        continue
                    try:
                        obj = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(obj, dict):
                        add_item(obj, "gemini-2.5-pro", file_mtime)
        else:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                raw = fh.read()
            if not ('"tokens"' in raw or '"usageMetadata"' in raw or '"usage"' in raw):
                return session
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                return session

            if isinstance(data, dict):
                default_model = sanitize_model_name(data.get("model"), "gemini-2.5-pro")
                fallback_ts = parse_timestamp(data.get("lastUpdated") or data.get("startTime"), file_mtime)
                messages = data.get("messages")
                if isinstance(messages, list):
                    for m in messages:
                        if isinstance(m, dict):
                            add_item(m, default_model, fallback_ts)
                else:
                    add_item(data, default_model, fallback_ts)
            elif isinstance(data, list):
                for m in data:
                    if isinstance(m, dict):
                        add_item(m, "gemini-2.5-pro", file_mtime)
    except OSError:
        return session

    session.events = ordered
    session.final_total_input = sum(e.total_input for e in ordered)
    session.final_cached_input = sum(e.cached_input for e in ordered)
    session.final_output = sum(e.output_tokens for e in ordered)
    session.final_reasoning = sum(e.reasoning_tokens for e in ordered)
    return session


# ---------------------------------------------------------------------------
# Cached Multi-Provider Aggregator
# ---------------------------------------------------------------------------

def _empty_bucket() -> Dict[str, Any]:
    return {
        "cost_usd": 0.0,
        "uncached_cost_usd": 0.0,
        "cache_savings_usd": 0.0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "cache_write_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "total_tokens": 0,
        "cache_hit_pct": 0.0,
        "events_count": 0,
    }


def _add_to_bucket(bucket: Dict[str, Any], ev: UsageEvent, cost: float, baseline: float) -> None:
    bucket["cost_usd"] += cost
    bucket["uncached_cost_usd"] += baseline
    bucket["input_tokens"] += ev.total_input
    bucket["cached_input_tokens"] += ev.cached_input
    bucket["cache_write_tokens"] += ev.cache_write
    bucket["output_tokens"] += ev.output_tokens
    bucket["reasoning_tokens"] += ev.reasoning_tokens
    bucket["total_tokens"] += ev.total_tokens
    bucket["events_count"] += 1


def _finalize_bucket(bucket: Dict[str, Any]) -> Dict[str, Any]:
    inp = bucket["input_tokens"]
    cached = bucket["cached_input_tokens"]
    hit_pct = (cached / inp * 100.0) if inp > 0 else 0.0
    cost = bucket["cost_usd"]
    uncached = bucket["uncached_cost_usd"]
    return {
        "cost_usd": round(cost, 4),
        "uncached_cost_usd": round(uncached, 4),
        "cache_savings_usd": round(max(0.0, uncached - cost), 4),
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "cache_write_tokens": bucket["cache_write_tokens"],
        "output_tokens": bucket["output_tokens"],
        "reasoning_tokens": bucket["reasoning_tokens"],
        "total_tokens": bucket["total_tokens"],
        "cache_hit_pct": round(hit_pct, 2),
        "events_count": bucket["events_count"],
    }


class TelemetryAggregator:
    """
    Aggregates local Codex, Claude Code, and Gemini CLI telemetry with (mtime_ns, size)
    file-level caching. Thread-safe and strictly privacy-safe.
    """

    def __init__(
        self,
        codex_dir: Optional[str] = None,
        claude_dir: Optional[str] = None,
        gemini_dir: Optional[str] = None,
    ) -> None:
        self.codex_dir = os.path.expanduser(codex_dir or "~/.codex/sessions")
        self.claude_dir = os.path.expanduser(claude_dir or "~/.claude/projects")
        self.gemini_dir = os.path.expanduser(gemini_dir or "~/.gemini/tmp")
        # Cache key: path -> (mtime_ns, size, ParsedSession)
        self._cache: Dict[str, Tuple[int, int, ParsedSession]] = {}
        self._lock = threading.Lock()
        self.cache_hits = 0
        self.cache_misses = 0

    def _discover_files(self) -> List[Tuple[str, str]]:
        found: List[Tuple[str, str]] = []
        if os.path.isdir(self.codex_dir):
            for p in glob.glob(os.path.join(self.codex_dir, "**", "*.jsonl"), recursive=True):
                found.append(("codex", p))
        if os.path.isdir(self.claude_dir):
            for p in glob.glob(os.path.join(self.claude_dir, "**", "*.jsonl"), recursive=True):
                found.append(("claude", p))
        if os.path.isdir(self.gemini_dir):
            for ext in ("*.json", "*.jsonl"):
                for p in glob.glob(os.path.join(self.gemini_dir, "**", "chats", ext), recursive=True):
                    found.append(("gemini", p))
        found.sort(key=lambda pair: pair[1])
        return found

    def _load_session(self, provider: str, path: str) -> Optional[ParsedSession]:
        try:
            st = os.stat(path)
        except OSError:
            return None
        sig_mtime = st.st_mtime_ns
        sig_size = st.st_size
        cached = self._cache.get(path)
        if cached is not None and cached[0] == sig_mtime and cached[1] == sig_size:
            self.cache_hits += 1
            return cached[2]

        self.cache_misses += 1
        file_mtime = st.st_mtime
        if provider == "codex":
            parsed = parse_codex_file(path, file_mtime)
        elif provider == "claude":
            parsed = parse_claude_file(path, file_mtime)
        else:
            parsed = parse_gemini_file(path, file_mtime)
        self._cache[path] = (sig_mtime, sig_size, parsed)
        return parsed

    def collect(self, now_epoch: Optional[float] = None) -> Dict[str, Any]:
        t0 = time.perf_counter()
        now_ts = time.time() if now_epoch is None else float(now_epoch)
        now_utc = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        local_now = now_utc.astimezone()
        start_of_today_ts = local_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        cutoff_24h = now_ts - 86400.0
        cutoff_7d = now_ts - 7 * 86400.0
        cutoff_live = now_ts - 900.0  # 15-minute live velocity window
        cutoff_active = now_ts - 600.0  # 10-minute active session threshold

        with self._lock:
            discovered = self._discover_files()
            live_paths = {p for _, p in discovered}
            # Prune removed files from cache
            for old_path in list(self._cache.keys()):
                if old_path not in live_paths:
                    del self._cache[old_path]

            sessions: List[ParsedSession] = []
            for provider, path in discovered:
                sess = self._load_session(provider, path)
                if sess is not None:
                    sessions.append(sess)

        all_bucket = _empty_bucket()
        today_bucket = _empty_bucket()
        last_24h_bucket = _empty_bucket()
        last_7d_bucket = _empty_bucket()

        provider_buckets: Dict[str, Dict[str, Any]] = {}
        for pk, pname in PROVIDER_LABELS.items():
            provider_buckets[pk] = {
                "id": pk,
                "name": pname,
                "sessions": 0,
                "active_sessions": 0,
                "all_time": _empty_bucket(),
                "last_7d": _empty_bucket(),
                "last_24h": _empty_bucket(),
                "today": _empty_bucket(),
            }

        model_buckets: Dict[Tuple[str, str], Dict[str, Any]] = {}
        latest_quota: Optional[QuotaSnapshot] = None

        live_cost_15m = 0.0
        live_tokens_15m = 0
        sessions_count = 0
        sessions_with_usage = 0
        active_sessions = 0

        # For sparkline & peak velocity calculations (15-min bins + daily/hourly bins)
        bin_15m_cost: Dict[int, float] = {}
        all_events_priced: List[Tuple[float, float, int]] = []  # (ts, cost, total_tokens)

        for sess in sessions:
            has_usage = bool(sess.events) or sess.final_total_input > 0 or sess.final_output > 0
            if sess.latest_quota is not None:
                if latest_quota is None or sess.latest_quota.observed_ts >= latest_quota.observed_ts:
                    latest_quota = sess.latest_quota

            sessions_count += 1
            pb = provider_buckets[sess.provider]
            pb["sessions"] += 1
            if not has_usage:
                continue

            sessions_with_usage += 1
            if sess.latest_ts >= cutoff_active:
                active_sessions += 1
                pb["active_sessions"] += 1

            for ev in sess.events:
                cost, baseline = calculate_cost_usd(
                    ev.model,
                    ev.provider,
                    ev.uncached_input,
                    ev.cached_input,
                    ev.cache_write,
                    ev.output_tokens,
                )
                _add_to_bucket(all_bucket, ev, cost, baseline)
                _add_to_bucket(pb["all_time"], ev, cost, baseline)

                mkey = (ev.provider, ev.model)
                mb = model_buckets.get(mkey)
                if mb is None:
                    mb = {
                        "model": ev.model,
                        "provider": ev.provider,
                        "all_time": _empty_bucket(),
                        "last_7d": _empty_bucket(),
                        "last_24h": _empty_bucket(),
                        "today": _empty_bucket(),
                    }
                    model_buckets[mkey] = mb
                _add_to_bucket(mb["all_time"], ev, cost, baseline)

                if ev.ts >= cutoff_7d:
                    _add_to_bucket(last_7d_bucket, ev, cost, baseline)
                    _add_to_bucket(pb["last_7d"], ev, cost, baseline)
                    _add_to_bucket(mb["last_7d"], ev, cost, baseline)

                if ev.ts >= cutoff_24h:
                    _add_to_bucket(last_24h_bucket, ev, cost, baseline)
                    _add_to_bucket(pb["last_24h"], ev, cost, baseline)
                    _add_to_bucket(mb["last_24h"], ev, cost, baseline)

                if ev.ts >= start_of_today_ts:
                    _add_to_bucket(today_bucket, ev, cost, baseline)
                    _add_to_bucket(pb["today"], ev, cost, baseline)
                    _add_to_bucket(mb["today"], ev, cost, baseline)

                if ev.ts >= cutoff_live:
                    live_cost_15m += cost
                    live_tokens_15m += ev.total_tokens

                if ev.ts > 0:
                    b15 = int(ev.ts // 900)
                    bin_15m_cost[b15] = bin_15m_cost.get(b15, 0.0) + cost
                    all_events_priced.append((ev.ts, cost, ev.total_tokens))

        live_rate_per_hr = round(live_cost_15m * 4.0, 2)
        live_tokens_per_sec = round(live_tokens_15m / 900.0, 1)
        peak_rate_per_hr = round(max(bin_15m_cost.values(), default=0.0) * 4.0, 2)

        # Build sparkline series for each range (all, 7d, today)
        series_by_range = self._build_series(all_events_priced, now_ts, start_of_today_ts)

        # Finalize buckets
        all_final = _finalize_bucket(all_bucket)
        today_final = _finalize_bucket(today_bucket)
        last_24h_final = _finalize_bucket(last_24h_bucket)
        last_7d_final = _finalize_bucket(last_7d_bucket)

        providers_out: Dict[str, Any] = {}
        for pk, pb in provider_buckets.items():
            providers_out[pk] = {
                "id": pk,
                "name": pb["name"],
                "sessions": pb["sessions"],
                "active_sessions": pb["active_sessions"],
                "all_time": _finalize_bucket(pb["all_time"]),
                "last_7d": _finalize_bucket(pb["last_7d"]),
                "last_24h": _finalize_bucket(pb["last_24h"]),
                "today": _finalize_bucket(pb["today"]),
            }

        models_out: List[Dict[str, Any]] = []
        for mb in model_buckets.values():
            models_out.append(
                {
                    "model": mb["model"],
                    "provider": mb["provider"],
                    "all_time": _finalize_bucket(mb["all_time"]),
                    "last_7d": _finalize_bucket(mb["last_7d"]),
                    "last_24h": _finalize_bucket(mb["last_24h"]),
                    "today": _finalize_bucket(mb["today"]),
                }
            )
        models_out.sort(key=lambda m: m["all_time"]["cost_usd"], reverse=True)

        quota_out: Optional[Dict[str, Any]] = None
        billing_label = "API-Equiv Value"
        if latest_quota is not None:
            resets_at_iso = None
            resets_in_human = None
            if latest_quota.resets_at is not None:
                resets_dt = datetime.fromtimestamp(latest_quota.resets_at, tz=timezone.utc)
                resets_at_iso = resets_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                resets_in_human = format_duration_human(latest_quota.resets_at - now_ts)
            quota_out = {
                "provider": latest_quota.provider,
                "plan_type": latest_quota.plan_type,
                "billing_label": "API-Equiv Value",
                "limit_id": latest_quota.limit_id,
                "used_percent": round(latest_quota.used_percent, 1),
                "window_minutes": latest_quota.window_minutes,
                "resets_at": latest_quota.resets_at,
                "resets_at_iso": resets_at_iso,
                "resets_in_human": resets_in_human,
            }

        scan_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        return {
            "version": VERSION,
            "privacy_safe": True,
            "billing_label": billing_label,
            "generated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scan_ms": scan_ms,
            "all_time": all_final,
            "today": today_final,
            "last_24h": last_24h_final,
            "last_7d": last_7d_final,
            "live_rate_per_hr": live_rate_per_hr,
            "peak_rate_per_hr": peak_rate_per_hr,
            "live_tokens_per_sec": live_tokens_per_sec,
            "cache_hit_pct": all_final["cache_hit_pct"],
            "sessions_count": sessions_count,
            "sessions_with_usage": sessions_with_usage,
            "active_sessions": active_sessions,
            "providers": providers_out,
            "models": models_out,
            "quota": quota_out,
            "series": series_by_range["all"],
            "series_by_range": series_by_range,
        }

    @staticmethod
    def _build_series(
        events: List[Tuple[float, float, int]],
        now_ts: float,
        start_of_today_ts: float,
    ) -> Dict[str, List[Dict[str, Any]]]:
        def make_bins(start_ts: float, end_ts: float, num_bins: int, label_fmt: str) -> List[Dict[str, Any]]:
            span = max(60.0, end_ts - start_ts)
            step = span / num_bins
            costs = [0.0] * num_bins
            toks = [0] * num_bins
            for ts, c, t in events:
                if ts < start_ts or ts > end_ts:
                    continue
                idx = min(num_bins - 1, max(0, int((ts - start_ts) / step)))
                costs[idx] += c
                toks[idx] += t
            out: List[Dict[str, Any]] = []
            for i in range(num_bins):
                bt = start_ts + (i + 0.5) * step
                lbl = datetime.fromtimestamp(bt, tz=timezone.utc).astimezone().strftime(label_fmt)
                out.append(
                    {
                        "label": lbl,
                        "cost_usd": round(costs[i], 4),
                        "tokens": toks[i],
                    }
                )
            return out

        min_ts = min((e[0] for e in events), default=now_ts - 14 * 86400.0)
        # Ensure sensible span for all-time sparkline
        all_start = min(min_ts, now_ts - 86400.0)
        series_all = make_bins(all_start, now_ts, 24, "%b %d")
        series_7d = make_bins(now_ts - 7 * 86400.0, now_ts, 24, "%a %H:%M")
        series_today = make_bins(start_of_today_ts, max(now_ts, start_of_today_ts + 3600.0), 24, "%H:%M")
        return {"all": series_all, "7d": series_7d, "today": series_today}


# ---------------------------------------------------------------------------
# Embedded Broadcast Overlay HTML (/overlay)
# ---------------------------------------------------------------------------

OVERLAY_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>BurnHUD — Live OBS Overlay</title>
<style>
  :root {
    --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Segoe UI", sans-serif;
    --font-mono: "SF Mono", "JetBrains Mono", ui-monospace, Menlo, Monaco, Consolas, monospace;
    --emerald: #10b981;
    --amber: #f59e0b;
    --crimson: #ef4444;
    --cyan: #22d3ee;
    --blue: #3b82f6;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 100%;
    height: 100%;
    overflow: hidden;
    font-family: var(--font-sans);
    -webkit-font-smoothing: antialiased;
    background: transparent;
    color: #f3f5f8;
  }
  body.bg-dark {
    background:
      radial-gradient(circle at 75% 20%, rgba(59, 130, 246, 0.14), transparent 48%),
      radial-gradient(circle at 20% 80%, rgba(239, 68, 68, 0.12), transparent 48%),
      #06080c;
  }
  .center-wrap {
    width: 100%;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }

  /* === HUD CARD === */
  .hud {
    width: 416px;
    max-width: 100%;
    border-radius: 16px;
    padding: 20px 22px;
    font-variant-numeric: tabular-nums;
    position: relative;
    transition: border-color 0.25s ease, box-shadow 0.25s ease, background 0.25s ease, border-radius 0.25s ease;
    overflow: hidden;
  }

  /* Skin 1: Streamer Dark (xQc-inspired) */
  .hud.theme-streamer {
    background: rgba(9, 11, 16, 0.94);
    border: 1.5px solid rgba(255, 255, 255, 0.18);
    box-shadow: 0 20px 55px rgba(0, 0, 0, 0.72), inset 0 1px 0 rgba(255, 255, 255, 0.09);
  }

  /* Skin 2: Cyber HUD */
  .hud.theme-cyber {
    background: linear-gradient(155deg, rgba(7, 17, 30, 0.95), rgba(18, 8, 34, 0.95));
    border: 1.5px solid rgba(34, 211, 238, 0.65);
    box-shadow: 0 0 38px rgba(34, 211, 238, 0.24), inset 0 0 28px rgba(34, 211, 238, 0.08);
    border-radius: 6px;
  }
  .hud.theme-cyber .hud-total {
    color: #22d3ee;
    text-shadow: 0 0 20px rgba(34, 211, 238, 0.55);
  }
  .hud.theme-cyber .plan-pill {
    color: #67e8f9;
    border-color: rgba(34, 211, 238, 0.45);
    background: rgba(34, 211, 238, 0.12);
  }

  /* Skin 3: CRT Terminal */
  .hud.theme-crt {
    background: rgba(3, 12, 5, 0.96);
    border: 1.5px solid #22c55e;
    border-radius: 4px;
    font-family: var(--font-mono);
    box-shadow: 0 0 32px rgba(34, 197, 94, 0.24), inset 0 0 34px rgba(34, 197, 94, 0.09);
  }
  .hud.theme-crt::after {
    content: "";
    position: absolute;
    inset: 0;
    background: repeating-linear-gradient(
      0deg,
      rgba(0, 0, 0, 0.16) 0px,
      rgba(0, 0, 0, 0.16) 1px,
      transparent 1px,
      transparent 3px
    );
    pointer-events: none;
  }
  .hud.theme-crt * { color: #4ade80 !important; font-family: var(--font-mono) !important; }
  .hud.theme-crt .bar-fill,
  .hud.theme-crt .quota-fill { background: #22c55e !important; }
  .hud.theme-crt .pdot { background: #4ade80 !important; box-shadow: 0 0 8px #22c55e !important; }

  /* Skin 4: Liquid Glass */
  .hud.theme-glass {
    background: linear-gradient(135deg, rgba(255, 255, 255, 0.17), rgba(15, 23, 42, 0.48));
    backdrop-filter: blur(24px) saturate(165%);
    -webkit-backdrop-filter: blur(24px) saturate(165%);
    border: 1.5px solid rgba(255, 255, 255, 0.30);
    border-radius: 22px;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.50), inset 0 1px 1px rgba(255, 255, 255, 0.35);
  }

  /* Red Spike Flash Alert */
  .hud.alerting {
    border-color: #ef4444 !important;
    box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.42), 0 0 48px rgba(239, 68, 68, 0.65) !important;
    animation: hud-shake 0.42s ease;
  }
  @keyframes hud-shake {
    0%, 100% { transform: translateX(0) scale(1); }
    20% { transform: translateX(-5px) scale(1.015); }
    45% { transform: translateX(5px) scale(1.015); }
    70% { transform: translateX(-3px) scale(1.008); }
  }

  /* Header */
  .hud-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 10px;
  }
  .hud-title {
    display: flex;
    align-items: center;
    gap: 7px;
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    color: #94a3b8;
    text-transform: uppercase;
  }
  .live-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #ef4444;
    box-shadow: 0 0 10px #ef4444;
    animation: pulse 1.3s infinite;
    flex-shrink: 0;
  }
  @keyframes pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.3; transform: scale(0.8); }
  }
  .plan-pill {
    font-family: var(--font-mono);
    font-size: 10px;
    font-weight: 700;
    color: #34d399;
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(16, 185, 129, 0.36);
    padding: 2px 8px;
    border-radius: 999px;
    white-space: nowrap;
  }

  /* Total Spend Row */
  .hud-total-row {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 10px;
    margin-bottom: 10px;
  }
  .total-meta {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .hud-total-label {
    font-family: var(--font-mono);
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.07em;
    color: #94a3b8;
    text-transform: uppercase;
  }
  .hud-tok-sub {
    font-family: var(--font-mono);
    font-size: 11px;
    color: #cbd5e1;
    font-weight: 600;
  }
  .hud-total {
    font-family: var(--font-mono);
    font-size: 36px;
    line-height: 1.0;
    font-weight: 800;
    letter-spacing: -0.03em;
    color: #ffffff;
  }

  /* Velocity + Cache Strip */
  .hud-rate-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    font-family: var(--font-mono);
    font-size: 11px;
    padding: 7px 10px;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 8px;
    margin-bottom: 11px;
  }
  .rate-hot {
    color: #fbbf24;
    font-weight: 700;
    white-space: nowrap;
  }
  .cache-badge {
    font-size: 10.5px;
    font-weight: 700;
    color: #34d399;
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(16, 185, 129, 0.34);
    padding: 2px 7px;
    border-radius: 6px;
    white-space: nowrap;
  }

  /* Sparkline */
  .spark-wrap {
    height: 36px;
    margin-bottom: 12px;
  }
  .spark-wrap svg {
    width: 100%;
    height: 100%;
    display: block;
  }

  /* Providers */
  .prov-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-bottom: 12px;
  }
  .prov-item {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .prov-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 12px;
  }
  .prov-name {
    display: flex;
    align-items: center;
    gap: 7px;
    font-weight: 600;
    color: #e2e8f0;
  }
  .prov-sub {
    font-family: var(--font-mono);
    font-size: 10px;
    color: #64748b;
    font-weight: 500;
  }
  .pdot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    flex-shrink: 0;
  }
  .dot-codex { background: #10b981; box-shadow: 0 0 8px rgba(16, 185, 129, 0.65); }
  .dot-claude { background: #f59e0b; box-shadow: 0 0 8px rgba(245, 158, 11, 0.65); }
  .dot-gemini { background: #3b82f6; box-shadow: 0 0 8px rgba(59, 130, 246, 0.65); }
  .prov-val {
    font-family: var(--font-mono);
    font-weight: 700;
    font-size: 12px;
    color: #f8fafc;
  }
  .bar-bg {
    height: 5px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.08);
    overflow: hidden;
  }
  .bar-fill {
    height: 100%;
    border-radius: 99px;
    transition: width 0.45s cubic-bezier(.2,.8,.2,1);
  }

  /* Real Weekly Quota Progress Bar */
  .quota-box {
    padding: 8px 10px;
    border-radius: 8px;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
  }
  .quota-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-family: var(--font-mono);
    font-size: 10.5px;
    margin-bottom: 5px;
    color: #cbd5e1;
  }
  .quota-pct {
    font-weight: 800;
    color: #34d399;
  }
  .quota-bar-bg {
    height: 6px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.09);
    overflow: hidden;
  }
  .quota-fill {
    height: 100%;
    border-radius: 99px;
    background: linear-gradient(90deg, #10b981, #34d399);
    transition: width 0.5s ease;
  }

  /* Spike Alert Banner */
  .alert-banner {
    margin-top: 10px;
    padding: 8px 11px;
    border-radius: 8px;
    background: rgba(239, 68, 68, 0.22);
    border: 1.5px solid rgba(239, 68, 68, 0.72);
    color: #fecaca;
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-weight: 800;
    display: none;
    justify-content: space-between;
    align-items: center;
  }
  .hud.alerting .alert-banner { display: flex; }
</style>
</head>
<body>
<div class="center-wrap">
  <div class="hud theme-streamer" id="hudCard">
    <div class="hud-head">
      <div class="hud-title">
        <span class="live-dot"></span>
        <span id="hudHeaderTitle">AI USAGE · LIVE</span>
      </div>
      <span class="plan-pill" id="sessionPill">0 SESSIONS · LOCAL</span>
    </div>

    <div class="hud-total-row">
      <div class="total-meta">
        <span class="hud-total-label" id="rangeLabel">API-EQUIV · ALL-TIME</span>
        <span class="hud-tok-sub" id="tokSummary">0 tokens</span>
      </div>
      <span class="hud-total" id="totalCost">$0.00</span>
    </div>

    <div class="hud-rate-row">
      <span class="rate-hot" id="rateText">🔥 $0.00/hr LIVE</span>
      <span class="cache-badge" id="cacheBadge">0.0% CACHE HIT</span>
    </div>

    <div class="spark-wrap">
      <svg viewBox="0 0 368 36" preserveAspectRatio="none">
        <defs>
          <linearGradient id="sparkGrad" x1="0" y1="0" x2="0" y2="1">
            <stop id="gradTop" offset="0%" stop-color="#f59e0b" stop-opacity="0.45"/>
            <stop id="gradBot" offset="100%" stop-color="#f59e0b" stop-opacity="0"/>
          </linearGradient>
        </defs>
        <path id="sparkArea" d="" fill="url(#sparkGrad)"/>
        <path id="sparkLine" d="" fill="none" stroke="#fbbf24" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    </div>

    <div class="prov-list">
      <div class="prov-item">
        <div class="prov-top">
          <span class="prov-name"><span class="pdot dot-codex"></span>OpenAI Codex <span class="prov-sub" id="subCodex"></span></span>
          <span class="prov-val" id="valCodex">$0.00</span>
        </div>
        <div class="bar-bg"><div class="bar-fill" id="barCodex" style="width:4%;background:#10b981;"></div></div>
      </div>
      <div class="prov-item">
        <div class="prov-top">
          <span class="prov-name"><span class="pdot dot-claude"></span>Claude Code <span class="prov-sub" id="subClaude"></span></span>
          <span class="prov-val" id="valClaude">$0.00</span>
        </div>
        <div class="bar-bg"><div class="bar-fill" id="barClaude" style="width:4%;background:#f59e0b;"></div></div>
      </div>
      <div class="prov-item">
        <div class="prov-top">
          <span class="prov-name"><span class="pdot dot-gemini"></span>Gemini CLI <span class="prov-sub" id="subGemini"></span></span>
          <span class="prov-val" id="valGemini">$0.00</span>
        </div>
        <div class="bar-bg"><div class="bar-fill" id="barGemini" style="width:4%;background:#3b82f6;"></div></div>
      </div>
    </div>

    <div class="quota-box" id="quotaBox">
      <div class="quota-top">
        <span id="quotaLabel">WEEKLY QUOTA · API-EQUIV</span>
        <span class="quota-pct" id="quotaPct">--%</span>
      </div>
      <div class="quota-bar-bg">
        <div class="quota-fill" id="quotaFill" style="width:0%;"></div>
      </div>
    </div>

    <div class="alert-banner" id="alertBanner">
      <span id="alertText">🚨 BURN SPIKE! +$50.00 SURGE</span>
      <span id="alertDelta">+$50.00</span>
    </div>
  </div>
</div>

<script>
(function() {
  const qs = new URLSearchParams(window.location.search);
  let theme = (qs.get("theme") || "streamer").toLowerCase();
  if (theme === "xqc") theme = "streamer";
  if (!["streamer", "cyber", "crt", "glass"].includes(theme)) theme = "streamer";

  let bgMode = (qs.get("bg") || "transparent").toLowerCase();
  let rangeKey = (qs.get("range") || "all").toLowerCase();
  if (!["all", "7d", "today"].includes(rangeKey)) rangeKey = "all";

  let latestMetrics = null;
  let displayTotal = 0;
  let targetTotal = 0;
  let spikeBonus = 0;
  let spikeTimer = null;
  let lastRealTotal = null;

  const hudCard = document.getElementById("hudCard");

  function applyThemeAndBg() {
    document.body.classList.toggle("bg-dark", bgMode === "dark");
    const isAlert = hudCard.classList.contains("alerting");
    hudCard.className = "hud theme-" + theme + (isAlert ? " alerting" : "");
    const stroke = theme === "cyber" ? "#22d3ee" : (theme === "crt" ? "#4ade80" : (isAlert ? "#f87171" : "#fbbf24"));
    const grad = theme === "cyber" ? "#22d3ee" : (theme === "crt" ? "#22c55e" : (isAlert ? "#ef4444" : "#f59e0b"));
    document.getElementById("sparkLine").setAttribute("stroke", stroke);
    document.getElementById("gradTop").setAttribute("stop-color", grad);
    document.getElementById("gradBot").setAttribute("stop-color", grad);
  }

  function fmtUsd(v) {
    return "$" + Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtTok(n) {
    n = Number(n || 0);
    if (n >= 1e9) return (n / 1e9).toFixed(2) + "B tok";
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M tok";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "K tok";
    return n + " tok";
  }

  function bucketForRange(obj) {
    if (!obj) return { cost_usd: 0, total_tokens: 0, cache_hit_pct: 0, cache_savings_usd: 0 };
    if (rangeKey === "7d") return obj.last_7d || obj.all_time;
    if (rangeKey === "today") return obj.today || obj.all_time;
    return obj.all_time;
  }

  function renderSpark(points) {
    const W = 368, H = 36;
    const vals = (points && points.length ? points.map(p => Number(p.cost_usd || 0)) : [0, 0, 0, 0]);
    if (spikeBonus > 0 && vals.length >= 3) {
      const copy = vals.slice();
      const mxBase = Math.max(...copy, 1);
      copy[copy.length - 3] = Math.max(copy[copy.length - 3], mxBase * 0.85);
      copy[copy.length - 2] = mxBase * 1.45;
      copy[copy.length - 1] = mxBase * 1.95;
      drawSparkVals(copy, W, H);
      return;
    }
    drawSparkVals(vals, W, H);
  }

  function drawSparkVals(vals, W, H) {
    const maxV = Math.max(...vals, 0.01);
    const n = Math.max(2, vals.length);
    const pts = vals.map((v, i) => {
      const x = (i / (n - 1)) * W;
      const y = H - 3 - (v / maxV) * (H - 7);
      return [x, y];
    });
    const line = pts.map((p, i) => (i === 0 ? "M" : "L") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
    const area = line + " L" + W + "," + H + " L0," + H + " Z";
    document.getElementById("sparkLine").setAttribute("d", line);
    document.getElementById("sparkArea").setAttribute("d", area);
  }

  function renderMetrics(m) {
    if (!m) return;
    latestMetrics = m;
    const b = bucketForRange(m);
    const realTotal = Number(b.cost_usd || 0);

    // Detect real-time spend spike (> $10 jump between ticks)
    if (lastRealTotal !== null && rangeKey === "all" && (realTotal - lastRealTotal) >= 10.0) {
      triggerSpikeVisual(realTotal - lastRealTotal, false);
    }
    if (rangeKey === "all") lastRealTotal = realTotal;

    targetTotal = realTotal + spikeBonus;
    if (displayTotal === 0) displayTotal = targetTotal;

    const rangeNames = { all: "ALL-TIME", "7d": "LAST 7D", today: "TODAY" };
    const planPrefix = m.quota && m.quota.plan_type ? m.quota.plan_type.toUpperCase() + " · " : "";
    document.getElementById("rangeLabel").textContent = "API-EQUIV VALUE · " + rangeNames[rangeKey];
    document.getElementById("tokSummary").textContent = fmtTok(b.total_tokens) + " · " + (b.events_count || 0).toLocaleString() + " turns";

    const sessText = m.active_sessions > 0
      ? (m.active_sessions + " ACTIVE · " + m.sessions_count + " SESSIONS")
      : (m.sessions_count + " SESSIONS · " + planPrefix + "LOCAL");
    document.getElementById("sessionPill").textContent = sessText;

    const liveRate = Number(m.live_rate_per_hr || 0) + (spikeBonus > 0 ? 148.5 : 0);
    const peakRate = Number(m.peak_rate_per_hr || 0);
    if (liveRate > 0.01) {
      document.getElementById("rateText").textContent = "🔥 " + fmtUsd(liveRate) + "/hr LIVE";
    } else if (peakRate > 0.01) {
      document.getElementById("rateText").textContent = "🔥 $0.00/hr · Peak " + fmtUsd(peakRate) + "/hr";
    } else {
      document.getElementById("rateText").textContent = "🔥 $0.00/hr LIVE";
    }

    const hitPct = Number(b.cache_hit_pct != null ? b.cache_hit_pct : (m.cache_hit_pct || 0));
    document.getElementById("cacheBadge").textContent = hitPct.toFixed(1) + "% CACHE HIT";

    // Providers
    const pCodex = bucketForRange(m.providers && m.providers.codex);
    const pClaude = bucketForRange(m.providers && m.providers.claude);
    const pGemini = bucketForRange(m.providers && m.providers.gemini);

    const vCodex = Number(pCodex.cost_usd || 0) + (spikeBonus * 0.70);
    const vClaude = Number(pClaude.cost_usd || 0) + (spikeBonus * 0.25);
    const vGemini = Number(pGemini.cost_usd || 0) + (spikeBonus * 0.05);
    const mx = Math.max(vCodex, vClaude, vGemini, 0.01);

    document.getElementById("valCodex").textContent = fmtUsd(vCodex);
    document.getElementById("valClaude").textContent = fmtUsd(vClaude);
    document.getElementById("valGemini").textContent = fmtUsd(vGemini);

    const topCodexModels = (m.models || []).filter(x => x.provider === "codex").slice(0, 2).map(x => x.model).join(" · ");
    document.getElementById("subCodex").textContent = topCodexModels ? ("(" + topCodexModels + ")") : "";
    document.getElementById("subClaude").textContent = (m.providers && m.providers.claude && m.providers.claude.sessions) ? "" : "listening";
    document.getElementById("subGemini").textContent = (m.providers && m.providers.gemini && m.providers.gemini.sessions) ? "" : "listening";

    document.getElementById("barCodex").style.width = (vCodex > 0 ? Math.max(6, (vCodex / mx) * 100) : 2).toFixed(1) + "%";
    document.getElementById("barClaude").style.width = (vClaude > 0 ? Math.max(6, (vClaude / mx) * 100) : 2).toFixed(1) + "%";
    document.getElementById("barGemini").style.width = (vGemini > 0 ? Math.max(6, (vGemini / mx) * 100) : 2).toFixed(1) + "%";

    // Real Weekly Quota Bar
    const qBox = document.getElementById("quotaBox");
    if (m.quota && m.quota.used_percent != null) {
      qBox.style.display = "block";
      const pct = Math.max(0, Math.min(100, Number(m.quota.used_percent)));
      const plan = (m.quota.plan_type || "PRO").toUpperCase();
      const winDays = m.quota.window_minutes ? Math.round(m.quota.window_minutes / 1440) : 7;
      const resetTxt = m.quota.resets_in_human ? (" · Resets " + m.quota.resets_in_human) : "";
      document.getElementById("quotaLabel").textContent = plan + " " + winDays + "D QUOTA" + resetTxt;
      const qPctEl = document.getElementById("quotaPct");
      const qFillEl = document.getElementById("quotaFill");
      qPctEl.textContent = pct.toFixed(0) + "% USED";
      qFillEl.style.width = Math.max(2, pct).toFixed(1) + "%";
      if (pct >= 90) {
        qPctEl.style.color = "#f87171";
        qFillEl.style.background = "linear-gradient(90deg, #ef4444, #f87171)";
      } else if (pct >= 70) {
        qPctEl.style.color = "#fbbf24";
        qFillEl.style.background = "linear-gradient(90deg, #f59e0b, #fbbf24)";
      } else {
        qPctEl.style.color = "#34d399";
        qFillEl.style.background = "linear-gradient(90deg, #10b981, #34d399)";
      }
    } else {
      qBox.style.display = "none";
    }

    const sArr = (m.series_by_range && m.series_by_range[rangeKey]) ? m.series_by_range[rangeKey] : m.series;
    renderSpark(sArr);
    applyThemeAndBg();
  }

  function triggerSpikeVisual(amount, addBonus) {
    if (addBonus) spikeBonus = amount;
    document.getElementById("alertText").textContent = "🚨 BURN SPIKE! +" + fmtUsd(amount) + " TEST SURGE";
    document.getElementById("alertDelta").textContent = "+" + fmtUsd(amount);
    hudCard.classList.remove("alerting");
    void hudCard.offsetWidth;
    hudCard.classList.add("alerting");
    if (latestMetrics) renderMetrics(latestMetrics);
    clearTimeout(spikeTimer);
    spikeTimer = setTimeout(() => {
      spikeBonus = 0;
      hudCard.classList.remove("alerting");
      if (latestMetrics) renderMetrics(latestMetrics);
    }, 3400);
  }

  window.triggerSpike = function(amount) {
    triggerSpikeVisual(Number(amount || 50), true);
  };
  window.setOverlayOptions = function(opts) {
    if (opts.theme && ["streamer", "cyber", "crt", "glass"].includes(opts.theme)) theme = opts.theme;
    if (opts.range && ["all", "7d", "today"].includes(opts.range)) rangeKey = opts.range;
    if (opts.bg && ["transparent", "dark"].includes(opts.bg)) bgMode = opts.bg;
    applyThemeAndBg();
    if (latestMetrics) renderMetrics(latestMetrics);
  };

  window.addEventListener("message", (ev) => {
    const d = ev.data;
    if (!d || typeof d !== "object") return;
    if (d.type === "spike") window.triggerSpike(d.amount || 50);
    if (d.type === "config") window.setOverlayOptions(d);
  });

  // Smooth odometer animation loop
  function tickCounter() {
    const diff = targetTotal - displayTotal;
    if (Math.abs(diff) > 0.005) {
      displayTotal += diff * 0.22;
    } else {
      displayTotal = targetTotal;
    }
    document.getElementById("totalCost").textContent = fmtUsd(displayTotal);
    requestAnimationFrame(tickCounter);
  }
  requestAnimationFrame(tickCounter);

  applyThemeAndBg();

  // Initial fetch + SSE live stream
  fetch("/api/metrics")
    .then(r => r.json())
    .then(m => {
      renderMetrics(m);
      if (qs.get("spike") === "1") window.triggerSpike(50);
    })
    .catch(() => {});

  try {
    const es = new EventSource("/events");
    es.addEventListener("metrics", (e) => {
      try { renderMetrics(JSON.parse(e.data)); } catch (_) {}
    });
    es.onmessage = (e) => {
      try { renderMetrics(JSON.parse(e.data)); } catch (_) {}
    };
  } catch (_) {
    setInterval(() => {
      fetch("/api/metrics").then(r => r.json()).then(renderMetrics).catch(() => {});
    }, 2500);
  }
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Embedded Control Studio HTML (/)
# ---------------------------------------------------------------------------

STUDIO_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>BurnHUD — Local Control Studio</title>
<style>
  :root {
    --bg: #06080c;
    --bg-elev: #0c1018;
    --bg-card: #101622;
    --border: rgba(255, 255, 255, 0.09);
    --border-strong: rgba(255, 255, 255, 0.18);
    --text: #f3f5f8;
    --muted: #8b95a7;
    --dim: #5c6678;
    --emerald: #10b981;
    --amber: #f59e0b;
    --crimson: #ef4444;
    --cyan: #22d3ee;
    --blue: #3b82f6;
    --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Segoe UI", sans-serif;
    --font-mono: "SF Mono", "JetBrains Mono", ui-monospace, Menlo, Monaco, Consolas, monospace;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
    -webkit-font-smoothing: antialiased;
  }
  body::before {
    content: "";
    position: fixed;
    inset: 0;
    background-image:
      linear-gradient(rgba(255,255,255,0.025) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px);
    background-size: 44px 44px;
    mask-image: radial-gradient(ellipse 85% 65% at 50% 0%, black 30%, transparent 92%);
    pointer-events: none;
    z-index: 0;
  }

  .wrap {
    position: relative;
    z-index: 1;
    max-width: 1240px;
    margin: 0 auto;
    padding: 0 24px 28px;
  }

  nav {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 16px 0;
    border-bottom: 1px solid var(--border);
    margin-bottom: 20px;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    font-weight: 800;
    font-size: 18px;
    letter-spacing: -0.02em;
  }
  .brand-mark {
    width: 28px;
    height: 28px;
    border-radius: 7px;
    background: linear-gradient(135deg, #f59e0b, #ef4444);
    display: grid;
    place-items: center;
    box-shadow: 0 0 18px rgba(239, 68, 68, 0.45);
    font-family: var(--font-mono);
    font-size: 14px;
    font-weight: 900;
    color: #06080c;
  }
  .badge {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 999px;
  }
  .badge-priv {
    color: #34d399;
    background: rgba(16, 185, 129, 0.12);
    border: 1px solid rgba(16, 185, 129, 0.34);
  }
  .badge-sse {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: #fbbf24;
    background: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.32);
  }
  .sse-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #10b981;
    box-shadow: 0 0 8px #10b981;
  }
  .nav-right {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  /* Main 2-Column Studio Grid */
  .studio-grid {
    display: grid;
    grid-template-columns: 1.24fr 0.96fr;
    gap: 20px;
    align-items: start;
  }
  @media (max-width: 980px) {
    .studio-grid { grid-template-columns: 1fr; }
  }

  /* Left: OBS Stage Shell */
  .stage-shell {
    background: var(--bg-elev);
    border: 1px solid var(--border-strong);
    border-radius: 16px;
    overflow: hidden;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.65);
  }
  .stage-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 11px 14px;
    background: #090d14;
    border-bottom: 1px solid var(--border);
  }
  .pill-group {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }
  .seg-btn {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 700;
    padding: 5px 10px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--muted);
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .seg-btn:hover { color: var(--text); border-color: var(--border-strong); }
  .seg-btn.active {
    background: rgba(255, 255, 255, 0.12);
    color: #ffffff;
    border-color: rgba(255, 255, 255, 0.34);
  }
  .seg-btn.on {
    color: #34d399;
    background: rgba(16, 185, 129, 0.12);
    border-color: rgba(16, 185, 129, 0.45);
  }

  /* Preview Canvas with Checkerboard Transparency Toggle */
  .preview-canvas {
    position: relative;
    height: 472px;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    background:
      radial-gradient(circle at 80% 20%, rgba(59, 130, 246, 0.13), transparent 48%),
      radial-gradient(circle at 18% 85%, rgba(239, 68, 68, 0.11), transparent 48%),
      #0a0e16;
    overflow: hidden;
  }
  .preview-canvas.checker {
    background-image:
      linear-gradient(45deg, #1b2230 25%, transparent 25%),
      linear-gradient(-45deg, #1b2230 25%, transparent 25%),
      linear-gradient(45deg, transparent 75%, #1b2230 75%),
      linear-gradient(-45deg, transparent 75%, #1b2230 75%);
    background-size: 22px 22px;
    background-position: 0 0, 0 11px, 11px -11px, -11px 0px;
    background-color: #101520;
  }
  .obs-url-pill {
    align-self: flex-end;
    margin: 10px 12px 0 12px;
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: #cbd5e1;
    background: rgba(6, 8, 12, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.14);
    padding: 4px 10px;
    border-radius: 6px;
    z-index: 3;
    max-width: calc(100% - 24px);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    flex-shrink: 0;
  }
  .overlay-frame {
    width: 100%;
    flex: 1;
    min-height: 0;
    border: none;
    background: transparent;
    position: relative;
    z-index: 2;
  }

  /* Action Bar */
  .stage-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 12px 14px;
    background: #090d14;
    border-top: 1px solid var(--border);
  }
  .act-group {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .act-btn {
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-weight: 700;
    padding: 8px 13px;
    border-radius: 8px;
    border: 1px solid var(--border-strong);
    background: #121926;
    color: var(--text);
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .act-btn:hover { background: #1a2436; transform: translateY(-1px); }
  .act-btn.spike {
    background: rgba(239, 68, 68, 0.18);
    border-color: rgba(239, 68, 68, 0.55);
    color: #fecaca;
  }
  .act-btn.spike:hover { background: rgba(239, 68, 68, 0.28); }
  .act-btn.receipt {
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.22), rgba(16, 185, 129, 0.22));
    border-color: rgba(16, 185, 129, 0.55);
    color: #a7f3d0;
  }

  /* Right Column: Telemetry Inspector */
  .panel-stack {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .panel {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px 18px;
  }
  .panel-title {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    color: var(--muted);
    text-transform: uppercase;
    margin-bottom: 12px;
  }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
  }
  .kpi {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 11px 12px;
    font-variant-numeric: tabular-nums;
  }
  .kpi-lbl {
    font-family: var(--font-mono);
    font-size: 10px;
    color: var(--muted);
    text-transform: uppercase;
    margin-bottom: 4px;
  }
  .kpi-val {
    font-family: var(--font-mono);
    font-size: 20px;
    font-weight: 800;
    color: #ffffff;
  }
  .kpi-sub {
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: #34d399;
    margin-top: 2px;
  }

  /* Quota bar in inspector */
  .q-track {
    height: 8px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.08);
    overflow: hidden;
    margin: 8px 0 6px;
  }
  .q-fill {
    height: 100%;
    border-radius: 99px;
    background: linear-gradient(90deg, #10b981, #34d399);
    transition: width 0.4s ease;
  }
  .q-meta {
    display: flex;
    justify-content: space-between;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--muted);
  }

  /* Model Table */
  table.mod-table {
    width: 100%;
    border-collapse: collapse;
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
  }
  table.mod-table th {
    text-align: left;
    color: var(--dim);
    font-size: 10px;
    padding-bottom: 7px;
    border-bottom: 1px solid var(--border);
    text-transform: uppercase;
  }
  table.mod-table td {
    padding: 7px 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
    color: #e2e8f0;
  }
  table.mod-table tr:last-child td { border-bottom: none; }
  table.mod-table th.num,
  table.mod-table td.num { text-align: right; }

  .privacy-note {
    font-family: var(--font-mono);
    font-size: 11px;
    color: #94a3b8;
    display: flex;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    padding-top: 4px;
  }

  /* Receipt Modal Preview */
  .modal-bg {
    position: fixed;
    inset: 0;
    background: rgba(4, 6, 10, 0.82);
    backdrop-filter: blur(10px);
    display: none;
    align-items: center;
    justify-content: center;
    z-index: 80;
    padding: 24px;
  }
  .modal-bg.open { display: flex; }
  .modal-box {
    max-width: 820px;
    width: 100%;
    background: #0c1018;
    border: 1px solid var(--border-strong);
    border-radius: 16px;
    padding: 16px;
    box-shadow: 0 30px 90px rgba(0, 0, 0, 0.8);
  }
  .modal-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 12px;
    font-family: var(--font-mono);
    font-size: 12px;
    color: #cbd5e1;
  }
  .modal-img {
    width: 100%;
    border-radius: 10px;
    border: 1px solid var(--border);
    display: block;
  }

  .toast {
    position: fixed;
    bottom: 20px;
    right: 20px;
    background: #111827;
    border: 1px solid rgba(16, 185, 129, 0.55);
    color: #ecfdf5;
    padding: 10px 15px;
    border-radius: 9px;
    font-family: var(--font-mono);
    font-size: 12px;
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
    opacity: 0;
    transform: translateY(8px);
    transition: all 0.2s ease;
    pointer-events: none;
    z-index: 99;
  }
  .toast.show { opacity: 1; transform: translateY(0); }
</style>
</head>
<body>
<div class="wrap">
  <nav>
    <div class="brand">
      <div class="brand-mark">$</div>
      <span>BurnHUD</span>
      <span class="badge badge-priv">LOCAL · ZERO PRIVATE DATA</span>
    </div>
    <div class="nav-right">
      <span class="badge badge-sse" id="sseStatus"><span class="sse-dot"></span>SSE LIVE · 2s</span>
      <span style="font-family:var(--font-mono);font-size:11px;color:var(--muted);" id="scanMsBadge">scan -- ms</span>
    </div>
  </nav>

  <div class="studio-grid">
    <!-- Left Column: Live OBS Browser Source Preview -->
    <div class="stage-shell">
      <div class="stage-bar">
        <div class="pill-group" id="themeGroup">
          <button class="seg-btn active" data-theme="streamer">Streamer Dark</button>
          <button class="seg-btn" data-theme="cyber">Cyber HUD</button>
          <button class="seg-btn" data-theme="crt">CRT Terminal</button>
          <button class="seg-btn" data-theme="glass">Liquid Glass</button>
        </div>
        <div class="pill-group">
          <button class="seg-btn active" data-range="all">All-Time</button>
          <button class="seg-btn" data-range="7d">7 Days</button>
          <button class="seg-btn" data-range="today">Today</button>
          <button class="seg-btn" id="checkerBtn">OBS Alpha</button>
        </div>
      </div>

      <div class="preview-canvas" id="previewCanvas">
        <div class="obs-url-pill" id="obsUrlPill">OBS URL: http://127.0.0.1:4519/overlay?theme=streamer&amp;range=all&amp;bg=transparent</div>
        <iframe id="overlayFrame" class="overlay-frame" allowtransparency="true" src="/overlay?theme=streamer&range=all&bg=transparent"></iframe>
      </div>

      <div class="stage-actions">
        <div class="act-group">
          <button class="act-btn" id="copyObsBtn">📋 Copy OBS URL</button>
          <button class="act-btn spike" id="spikeBtn">⚡ +$50 Test Spike SFX</button>
        </div>
        <button class="act-btn receipt" id="exportReceiptBtn">🧾 Export Real Burn Receipt PNG</button>
      </div>
    </div>

    <!-- Right Column: Real Local Telemetry Inspector -->
    <div class="panel-stack">
      <div class="panel">
        <div class="panel-title">
          <span>REAL LOCAL TELEMETRY (API-EQUIV VALUE)</span>
          <span id="rangeTagRight" style="color:#fbbf24;">ALL-TIME</span>
        </div>
        <div class="kpi-grid">
          <div class="kpi">
            <div class="kpi-lbl">API-Equiv Value</div>
            <div class="kpi-val" id="kpiCost">$0.00</div>
            <div class="kpi-sub" id="kpiSaved">Saved $0.00 via cache</div>
          </div>
          <div class="kpi">
            <div class="kpi-lbl">Total Tokens</div>
            <div class="kpi-val" id="kpiTokens">0</div>
            <div class="kpi-sub" id="kpiInOut">In 0 · Out 0</div>
          </div>
          <div class="kpi">
            <div class="kpi-lbl">Prompt Cache Hit</div>
            <div class="kpi-val" id="kpiCache">0.0%</div>
            <div class="kpi-sub" id="kpiEvents">0 turns parsed</div>
          </div>
          <div class="kpi">
            <div class="kpi-lbl">Sessions Scanned</div>
            <div class="kpi-val" id="kpiSessions">0</div>
            <div class="kpi-sub" id="kpiVelocity">Peak $0.00/hr</div>
          </div>
        </div>
      </div>

      <div class="panel" id="quotaPanel">
        <div class="panel-title">
          <span>REAL SUBSCRIPTION QUOTA</span>
          <span id="quotaPlanTag" style="color:#34d399;">PRO · API-EQUIV</span>
        </div>
        <div class="q-meta">
          <span id="quotaUsedText">0% used</span>
          <span id="quotaResetText">Resets --</span>
        </div>
        <div class="q-track"><div class="q-fill" id="quotaFillBar" style="width:0%;"></div></div>
        <div class="q-meta">
          <span>Subscription billed via plan — USD shown as API-Equiv Value</span>
        </div>
      </div>

      <div class="panel">
        <div class="panel-title">
          <span>MODELS &amp; PROVIDERS</span>
          <span style="color:var(--emerald);">READ-ONLY PARSER</span>
        </div>
        <table class="mod-table">
          <thead>
            <tr>
              <th>Model</th>
              <th class="num">Tokens</th>
              <th class="num">Cache</th>
              <th class="num">API-Equiv</th>
            </tr>
          </thead>
          <tbody id="modelTableBody">
            <tr><td colspan="4" style="color:var(--muted);">Loading local metrics...</td></tr>
          </tbody>
        </table>
      </div>

      <div class="privacy-note">
        <span>✓ Privacy-Safe: Prompts, code, repo names &amp; file paths are never read or exposed.</span>
      </div>
    </div>
  </div>
</div>

<!-- Exported Receipt Preview Modal -->
<div class="modal-bg" id="receiptModal">
  <div class="modal-box">
    <div class="modal-top">
      <span>🧾 Real Burn Receipt PNG (1200×675 · Zero Private Data)</span>
      <button class="seg-btn" id="closeModalBtn">Close ✕</button>
    </div>
    <img id="receiptPreviewImg" class="modal-img" alt="BurnHUD Real Burn Receipt" />
  </div>
</div>

<div class="toast" id="toast"></div>
<canvas id="receiptCanvas" width="1200" height="675" style="display:none;"></canvas>

<script>
(function() {
  let currentTheme = "streamer";
  let currentRange = "all";
  let latestMetrics = null;
  const originBase = window.location.origin;

  function fmtUsd(v) {
    return "$" + Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function fmtTok(n) {
    n = Number(n || 0);
    if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
    return String(n);
  }
  function bucket(obj) {
    if (!obj) return { cost_usd: 0, cache_savings_usd: 0, input_tokens: 0, output_tokens: 0, total_tokens: 0, cache_hit_pct: 0, events_count: 0 };
    if (currentRange === "7d") return obj.last_7d || obj.all_time;
    if (currentRange === "today") return obj.today || obj.all_time;
    return obj.all_time;
  }

  function currentObsUrl() {
    return originBase + "/overlay?theme=" + currentTheme + "&range=" + currentRange + "&bg=transparent";
  }

  function syncOverlayFrame() {
    const url = currentObsUrl();
    document.getElementById("obsUrlPill").textContent = "OBS URL: " + url;
    const frame = document.getElementById("overlayFrame");
    if (frame && frame.contentWindow) {
      frame.contentWindow.postMessage({ type: "config", theme: currentTheme, range: currentRange, bg: "transparent" }, "*");
    }
  }

  function showToast(msg) {
    const t = document.getElementById("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(window._tt);
    window._tt = setTimeout(() => t.classList.remove("show"), 2600);
  }

  // WebAudio cash-register / alert SFX
  function playSpikeSfx() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const notes = [880, 1174.66, 1567.98, 2093.0];
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "triangle";
        const t0 = ctx.currentTime + idx * 0.065;
        osc.frequency.setValueAtTime(freq, t0);
        gain.gain.setValueAtTime(0.001, t0);
        gain.gain.exponentialRampToValueAtTime(0.14, t0 + 0.018);
        gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.22);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.24);
      });
    } catch (_) {}
  }

  function renderInspector(m) {
    if (!m) return;
    latestMetrics = m;
    const b = bucket(m);
    const rangeLabels = { all: "ALL-TIME", "7d": "LAST 7D", today: "TODAY" };
    document.getElementById("rangeTagRight").textContent = rangeLabels[currentRange];
    document.getElementById("scanMsBadge").textContent = "scan " + Number(m.scan_ms || 0).toFixed(1) + " ms";

    document.getElementById("kpiCost").textContent = fmtUsd(b.cost_usd);
    document.getElementById("kpiSaved").textContent = "Saved " + fmtUsd(b.cache_savings_usd) + " via cache";
    document.getElementById("kpiTokens").textContent = fmtTok(b.total_tokens);
    document.getElementById("kpiInOut").textContent = "In " + fmtTok(b.input_tokens) + " · Out " + fmtTok(b.output_tokens);
    document.getElementById("kpiCache").textContent = Number(b.cache_hit_pct || 0).toFixed(1) + "%";
    document.getElementById("kpiEvents").textContent = (b.events_count || 0).toLocaleString() + " turns parsed";
    document.getElementById("kpiSessions").textContent = String(m.sessions_count || 0);
    const liveR = Number(m.live_rate_per_hr || 0);
    const peakR = Number(m.peak_rate_per_hr || 0);
    document.getElementById("kpiVelocity").textContent = liveR > 0 ? ("Live " + fmtUsd(liveR) + "/hr") : ("Peak " + fmtUsd(peakR) + "/hr");

    // Quota panel
    const qPanel = document.getElementById("quotaPanel");
    if (m.quota && m.quota.used_percent != null) {
      qPanel.style.display = "block";
      const pct = Number(m.quota.used_percent);
      const plan = (m.quota.plan_type || "PRO").toUpperCase();
      const winD = m.quota.window_minutes ? Math.round(m.quota.window_minutes / 1440) : 7;
      document.getElementById("quotaPlanTag").textContent = plan + " " + winD + "D · API-EQUIV";
      document.getElementById("quotaUsedText").textContent = pct.toFixed(1) + "% of weekly quota used";
      document.getElementById("quotaResetText").textContent = m.quota.resets_in_human ? ("Resets in " + m.quota.resets_in_human) : "";
      document.getElementById("quotaFillBar").style.width = Math.max(2, Math.min(100, pct)).toFixed(1) + "%";
    } else {
      qPanel.style.display = "none";
    }

    // Models table
    const tbody = document.getElementById("modelTableBody");
    const models = (m.models || []).filter(item => bucket(item).total_tokens > 0);
    if (!models.length) {
      tbody.innerHTML = '<tr><td colspan="4" style="color:var(--muted);">No turns recorded in this time range.</td></tr>';
    } else {
      tbody.innerHTML = models.slice(0, 6).map(item => {
        const mb = bucket(item);
        return `<tr>
          <td>${item.model}</td>
          <td class="num">${fmtTok(mb.total_tokens)}</td>
          <td class="num" style="color:#34d399;">${Number(mb.cache_hit_pct || 0).toFixed(1)}%</td>
          <td class="num" style="font-weight:700;">${fmtUsd(mb.cost_usd)}</td>
        </tr>`;
      }).join("");
    }
  }

  // Render crisp 1200x675 Real Burn Receipt PNG on hidden Canvas (zero private info)
  function buildReceiptCanvas() {
    const m = latestMetrics;
    const cv = document.getElementById("receiptCanvas");
    const ctx = cv.getContext("2d");
    const W = 1200, H = 675;
    const b = bucket(m);
    const rangeNames = { all: "ALL-TIME TELEMETRY", "7d": "LAST 7 DAYS", today: "TODAY'S SESSION" };

    // Obsidian base + ambient glows
    ctx.fillStyle = "#06080c";
    ctx.fillRect(0, 0, W, H);
    const g1 = ctx.createRadialGradient(980, 110, 20, 980, 110, 480);
    g1.addColorStop(0, "rgba(239, 68, 68, 0.22)");
    g1.addColorStop(1, "rgba(6, 8, 12, 0)");
    ctx.fillStyle = g1;
    ctx.fillRect(0, 0, W, H);

    const g2 = ctx.createRadialGradient(210, 580, 20, 210, 580, 460);
    g2.addColorStop(0, "rgba(16, 185, 129, 0.16)");
    g2.addColorStop(1, "rgba(6, 8, 12, 0)");
    ctx.fillStyle = g2;
    ctx.fillRect(0, 0, W, H);

    // Card frame
    ctx.strokeStyle = "rgba(255, 255, 255, 0.15)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.roundRect(40, 40, W - 80, H - 80, 24);
    ctx.fillStyle = "rgba(12, 16, 24, 0.94)";
    ctx.fill();
    ctx.stroke();

    // Header
    ctx.fillStyle = "#ef4444";
    ctx.beginPath();
    ctx.arc(92, 98, 7, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#94a3b8";
    ctx.font = '700 19px "SF Mono", Menlo, monospace';
    ctx.fillText("AI BURN RECEIPT  ·  " + rangeNames[currentRange], 114, 105);

    const dateStr = (m && m.generated_at ? m.generated_at.slice(0, 10) : new Date().toISOString().slice(0, 10));
    const sessNum = (m && m.sessions_count) || 0;
    ctx.fillStyle = "#34d399";
    ctx.textAlign = "right";
    ctx.fillText(dateStr + "  ·  " + sessNum + " SESSIONS", W - 88, 105);
    ctx.textAlign = "left";

    // Main figure + API-Equiv label
    const planLabel = (m && m.quota && m.quota.plan_type) ? (m.quota.plan_type.toUpperCase() + " PLAN · ") : "";
    ctx.fillStyle = "#8b95a7";
    ctx.font = '700 20px "SF Mono", Menlo, monospace';
    ctx.fillText(planLabel + "API-EQUIV VALUE", 88, 178);

    ctx.fillStyle = "#ffffff";
    ctx.font = '800 88px "SF Mono", Menlo, monospace';
    ctx.fillText(fmtUsd(b.cost_usd), 84, 270);

    // Highlight metrics line
    const peakHr = (m && m.peak_rate_per_hr) || 0;
    ctx.fillStyle = "#fbbf24";
    ctx.font = '700 22px "SF Mono", Menlo, monospace';
    ctx.fillText(
      `🔥 ${fmtTok(b.total_tokens)} Tokens   ·   ${Number(b.cache_hit_pct || 0).toFixed(1)}% Cache Hit   ·   Peak ${fmtUsd(peakHr)}/hr`,
      88, 318
    );

    ctx.fillStyle = "#34d399";
    ctx.font = '600 18px "SF Mono", Menlo, monospace';
    ctx.fillText(
      `Prompt Cache Saved: ${fmtUsd(b.cache_savings_usd)} vs uncached API (${fmtUsd(b.uncached_cost_usd)} uncached)`,
      88, 352
    );

    // Top models / providers bars (up to 3 rows)
    const rows = [];
    const modelsList = (m && m.models ? m.models : []).filter(x => bucket(x).total_tokens > 0);
    const colors = ["#10b981", "#f59e0b", "#3b82f6"];
    modelsList.slice(0, 3).forEach((item, idx) => {
      const mb = bucket(item);
      rows.push({
        name: `${item.model} (${fmtTok(mb.total_tokens)} tok · ${Number(mb.cache_hit_pct || 0).toFixed(1)}% cache)`,
        val: Number(mb.cost_usd || 0),
        color: colors[idx % colors.length]
      });
    });
    if (!rows.length) {
      rows.push({ name: "OpenAI Codex / Claude Code / Gemini CLI", val: 0, color: "#10b981" });
    }

    const mx = Math.max(...rows.map(r => r.val), 0.01);
    rows.forEach((it, idx) => {
      const y = 414 + idx * 54;
      ctx.fillStyle = it.color;
      ctx.beginPath(); ctx.arc(96, y - 6, 6, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#e2e8f0";
      ctx.font = '600 20px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(it.name, 114, y);
      ctx.fillStyle = "#ffffff";
      ctx.font = '700 20px "SF Mono", Menlo, monospace';
      ctx.textAlign = "right";
      ctx.fillText(fmtUsd(it.val), W - 88, y);
      ctx.textAlign = "left";

      ctx.fillStyle = "rgba(255,255,255,0.08)";
      ctx.beginPath(); ctx.roundRect(88, y + 11, W - 176, 9, 5); ctx.fill();
      ctx.fillStyle = it.color;
      ctx.beginPath(); ctx.roundRect(88, y + 11, Math.max(30, (it.val / mx) * (W - 176)), 9, 5); ctx.fill();
    });

    // Real Quota Strip if present
    if (m && m.quota && m.quota.used_percent != null) {
      const qy = 564;
      const pct = Number(m.quota.used_percent);
      const qPlan = (m.quota.plan_type || "PRO").toUpperCase();
      ctx.fillStyle = "#94a3b8";
      ctx.font = '700 16px "SF Mono", Menlo, monospace';
      ctx.fillText(`${qPlan} WEEKLY QUOTA: ${pct.toFixed(0)}% USED` + (m.quota.resets_in_human ? ` · RESETS IN ${m.quota.resets_in_human.toUpperCase()}` : ""), 88, qy);
      ctx.fillStyle = "rgba(255,255,255,0.08)";
      ctx.beginPath(); ctx.roundRect(560, qy - 12, W - 648, 10, 5); ctx.fill();
      ctx.fillStyle = pct >= 90 ? "#ef4444" : (pct >= 70 ? "#f59e0b" : "#10b981");
      ctx.beginPath(); ctx.roundRect(560, qy - 12, Math.max(12, (pct / 100) * (W - 648)), 10, 5); ctx.fill();
    }

    // Footer watermark
    ctx.fillStyle = "#64748b";
    ctx.font = '600 17px "SF Mono", Menlo, monospace';
    ctx.fillText("100% Local · Read-Only · Zero Prompts or Paths Exposed", 88, H - 64);
    ctx.fillStyle = "#f59e0b";
    ctx.font = '800 18px "SF Mono", Menlo, monospace';
    ctx.textAlign = "right";
    ctx.fillText("Tracked by BurnHUD", W - 88, H - 64);
    ctx.textAlign = "left";

    return cv.toDataURL("image/png");
  }

  window.exportRealReceiptDataUrl = function(showModal) {
    const dataUrl = buildReceiptCanvas();
    if (showModal) {
      document.getElementById("receiptPreviewImg").src = dataUrl;
      document.getElementById("receiptModal").classList.add("open");
    }
    return dataUrl;
  };
  window.closeReceiptModal = function() {
    document.getElementById("receiptModal").classList.remove("open");
  };

  // Theme buttons
  document.querySelectorAll("[data-theme]").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-theme]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      currentTheme = btn.dataset.theme;
      syncOverlayFrame();
    });
  });

  // Range buttons
  document.querySelectorAll("[data-range]").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-range]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      currentRange = btn.dataset.range;
      syncOverlayFrame();
      if (latestMetrics) renderInspector(latestMetrics);
    });
  });

  // Checkerboard transparency toggle
  document.getElementById("checkerBtn").addEventListener("click", (e) => {
    const c = document.getElementById("previewCanvas");
    c.classList.toggle("checker");
    e.target.classList.toggle("on", c.classList.contains("checker"));
  });

  // Copy OBS URL
  document.getElementById("copyObsBtn").addEventListener("click", () => {
    const url = currentObsUrl();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).catch(() => {});
    }
    showToast("Copied OBS Browser Source URL: " + url);
  });

  // +$50 Test Spike SFX
  document.getElementById("spikeBtn").addEventListener("click", () => {
    playSpikeSfx();
    const frame = document.getElementById("overlayFrame");
    if (frame && frame.contentWindow) {
      frame.contentWindow.postMessage({ type: "spike", amount: 50 }, "*");
    }
    showToast("⚡ Triggered +$50 Test Spike Alert + WebAudio SFX");
  });

  // Export Real Burn Receipt PNG
  document.getElementById("exportReceiptBtn").addEventListener("click", () => {
    const dataUrl = window.exportRealReceiptDataUrl(true);
    const a = document.createElement("a");
    a.download = "burnhud-real-receipt.png";
    a.href = dataUrl;
    a.click();
    showToast("🧾 Exported burnhud-real-receipt.png (real local stats, zero private data)");
  });

  document.getElementById("closeModalBtn").addEventListener("click", window.closeReceiptModal);
  document.getElementById("receiptModal").addEventListener("click", (e) => {
    if (e.target.id === "receiptModal") window.closeReceiptModal();
  });

  syncOverlayFrame();

  // Initial load + SSE live stream
  fetch("/api/metrics").then(r => r.json()).then(renderInspector).catch(() => {});
  try {
    const es = new EventSource("/events");
    es.addEventListener("metrics", (e) => {
      try { renderInspector(JSON.parse(e.data)); } catch (_) {}
    });
    es.onerror = () => {
      document.getElementById("sseStatus").textContent = "RECONNECTING...";
    };
    es.onopen = () => {
      document.getElementById("sseStatus").innerHTML = '<span class="sse-dot"></span>SSE LIVE · 2s';
    };
  } catch (_) {}
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Local HTTP & SSE Server (127.0.0.1)
# ---------------------------------------------------------------------------

class BurnHUDServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        aggregator: TelemetryAggregator,
        sse_interval: float = 2.0,
    ) -> None:
        self.aggregator = aggregator
        self.sse_interval = sse_interval
        self.shutdown_event = threading.Event()
        super().__init__(server_address, BurnHUDRequestHandler)


class BurnHUDRequestHandler(http.server.BaseHTTPRequestHandler):
    server: BurnHUDServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy access logs and never print query strings/headers
        return

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path

        if route == "/" or route == "/index.html":
            self._send_bytes(200, "text/html; charset=utf-8", STUDIO_HTML.encode("utf-8"))
            return

        if route == "/overlay":
            self._send_bytes(200, "text/html; charset=utf-8", OVERLAY_HTML.encode("utf-8"))
            return

        if route == "/api/metrics":
            payload = self.server.aggregator.collect()
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self._send_bytes(200, "application/json; charset=utf-8", body)
            return

        if route == "/events":
            self._handle_sse()
            return

        self._send_bytes(404, "application/json; charset=utf-8", b'{"error":"not_found"}')

    def _handle_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        try:
            while not self.server.shutdown_event.is_set():
                payload = self.server.aggregator.collect()
                data = json.dumps(payload, separators=(",", ":"))
                chunk = f"event: metrics\ndata: {data}\n\n".encode("utf-8")
                self.wfile.write(chunk)
                self.wfile.flush()
                if self.server.shutdown_event.wait(self.server.sse_interval):
                    break
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="BurnHUD — Local, privacy-safe AI spend & token overlay server (zero dependencies)."
    )
    p.add_argument("--port", type=int, default=4519, help="Local HTTP port (default: 4519)")
    p.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p.add_argument("--no-browser", action="store_true", help="Do not automatically open the Control Studio in a browser")
    p.add_argument("--once-json", action="store_true", help="Print aggregated JSON metrics once to stdout and exit")
    p.add_argument("--codex-dir", type=str, default=None, help="Override Codex sessions directory")
    p.add_argument("--claude-dir", type=str, default=None, help="Override Claude Code projects directory")
    p.add_argument("--gemini-dir", type=str, default=None, help="Override Gemini CLI tmp directory")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    aggregator = TelemetryAggregator(
        codex_dir=args.codex_dir,
        claude_dir=args.claude_dir,
        gemini_dir=args.gemini_dir,
    )

    if args.once_json:
        metrics = aggregator.collect()
        print(json.dumps(metrics, indent=2))
        return 0

    server = BurnHUDServer((args.host, args.port), aggregator, sse_interval=2.0)
    studio_url = f"http://{args.host}:{args.port}/"
    overlay_url = f"http://{args.host}:{args.port}/overlay?theme=streamer&range=all&bg=transparent"

    def _on_signal(signum: int, _frame: Any) -> None:
        server.shutdown_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    # Warm initial cache
    initial = aggregator.collect()
    print(
        f"BurnHUD v{VERSION} listening on {studio_url}\n"
        f"  OBS Overlay : {overlay_url}\n"
        f"  Metrics API : http://{args.host}:{args.port}/api/metrics\n"
        f"  SSE Stream  : http://{args.host}:{args.port}/events\n"
        f"  Parsed      : {initial['sessions_count']} sessions, "
        f"{initial['all_time']['total_tokens']:,} tokens, "
        f"${initial['all_time']['cost_usd']:.2f} API-Equiv ({initial['scan_ms']} ms)",
        flush=True,
    )

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(studio_url)).start()

    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.shutdown_event.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
