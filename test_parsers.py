#!/usr/bin/env python3
"""Unit tests for BurnHUD parsers, caching, pricing math, privacy guarantees, and HTTP endpoints."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import burnhud


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class TestPricingMath(unittest.TestCase):
    def test_known_models_pricing_table(self) -> None:
        # gpt-6.3-astra: $2.50 in, $0.25 cached, $15.00 out
        cost, baseline = burnhud.calculate_cost_usd(
            "gpt-6.3-astra", "codex", uncached_input=1_000_000, cached_input=2_000_000, cache_write=0, output_tokens=500_000
        )
        self.assertAlmostEqual(cost, 2.50 + 0.50 + 7.50, places=6)
        self.assertAlmostEqual(baseline, 3 * 2.50 + 7.50, places=6)

        # gpt-6.2-astra: $2.00 in, $0.20 cached, $12.00 out
        cost, _ = burnhud.calculate_cost_usd("gpt-6.2-astra", "codex", 500_000, 1_000_000, 0, 100_000)
        self.assertAlmostEqual(cost, 1.00 + 0.20 + 1.20, places=6)

        # gpt-6.2-sol: $1.50 in, $0.15 cached, $10.00 out
        cost, _ = burnhud.calculate_cost_usd("gpt-6.2-sol", "codex", 1_000_000, 10_000_000, 0, 200_000)
        self.assertAlmostEqual(cost, 1.50 + 1.50 + 2.00, places=6)

        # gpt-5 / gpt-5.2-codex: $1.25 in, $0.125 cached, $10.00 out
        cost, _ = burnhud.calculate_cost_usd("gpt-5.2-codex", "codex", 1_000_000, 4_000_000, 0, 100_000)
        self.assertAlmostEqual(cost, 1.25 + 0.50 + 1.00, places=6)

        # o3: $2.00 in, $0.50 cached, $8.00 out
        cost, _ = burnhud.calculate_cost_usd("o3-2025-04-16", "codex", 1_000_000, 1_000_000, 0, 1_000_000)
        self.assertAlmostEqual(cost, 2.00 + 0.50 + 8.00, places=6)

        # claude-opus-4 (base): $15 in, $1.50 cached, $18.75 cache_write, $75 out
        cost, _ = burnhud.calculate_cost_usd("claude-opus-4-20250514", "claude", 100_000, 1_000_000, 200_000, 50_000)
        self.assertAlmostEqual(cost, 1.50 + 1.50 + 3.75 + 3.75, places=6)

        # claude-opus-4-5 / 4-6: $5 in, $0.50 cached, $6.25 cache_write, $25 out
        cost, _ = burnhud.calculate_cost_usd("claude-opus-4-6", "claude", 1_000_000, 1_000_000, 1_000_000, 100_000)
        self.assertAlmostEqual(cost, 5.00 + 0.50 + 6.25 + 2.50, places=6)

        # claude-sonnet-4: $3 in, $0.30 cached, $3.75 cache_write, $15 out
        cost, _ = burnhud.calculate_cost_usd("claude-sonnet-4-20250514", "claude", 1_000_000, 2_000_000, 1_000_000, 200_000)
        self.assertAlmostEqual(cost, 3.00 + 0.60 + 3.75 + 3.00, places=6)

        # claude-haiku-4: $1 in, $0.10 cached, $1.25 cache_write, $5 out
        cost, _ = burnhud.calculate_cost_usd("claude-haiku-4-5-20251001", "claude", 1_000_000, 1_000_000, 1_000_000, 1_000_000)
        self.assertAlmostEqual(cost, 1.00 + 0.10 + 1.25 + 5.00, places=6)

        # gemini-2.5-pro: $1.25 in, $0.3125 cached, $10 out
        cost, _ = burnhud.calculate_cost_usd("models/gemini-2.5-pro-preview", "gemini", 1_000_000, 1_000_000, 0, 500_000)
        self.assertAlmostEqual(cost, 1.25 + 0.3125 + 5.00, places=6)

        # gemini-2.5-flash: $0.30 in, $0.075 cached, $2.50 out
        cost, _ = burnhud.calculate_cost_usd("gemini-2.5-flash", "gemini", 1_000_000, 2_000_000, 0, 1_000_000)
        self.assertAlmostEqual(cost, 0.30 + 0.15 + 2.50, places=6)

    def test_sanitize_model_name_blocks_paths_and_spaces(self) -> None:
        self.assertEqual(burnhud.sanitize_model_name("models/gemini-2.5-pro"), "gemini-2.5-pro")
        self.assertEqual(burnhud.sanitize_model_name("/Users/secret/path"), "unknown")
        self.assertEqual(burnhud.sanitize_model_name("gpt-6.2-sol"), "gpt-6.2-sol")


class TestParsersAndAggregator(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.codex_dir = self.root / "codex"
        self.claude_dir = self.root / "claude"
        self.gemini_dir = self.root / "gemini"
        (self.codex_dir / "2026" / "12" / "15").mkdir(parents=True)
        (self.claude_dir / "secret-repo-name").mkdir(parents=True)
        (self.gemini_dir / "projhash" / "chats").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_codex_parser_dedup_models_quota_and_privacy(self) -> None:
        now = datetime(2026, 12, 15, 15, 0, 0, tzinfo=timezone.utc)
        t1 = now - timedelta(minutes=5)
        t2 = now - timedelta(minutes=3)
        t3 = now - timedelta(minutes=2)

        codex_file = self.codex_dir / "2026" / "12" / "15" / "rollout-test.jsonl"
        lines = [
            # Noise / private prompt line that must be completely ignored
            json.dumps({
                "timestamp": _iso(t1),
                "type": "response_item",
                "payload": {"role": "user", "text": "SECRET_PROMPT_DO_NOT_LEAK /Users/alice/private-repo/main.rs"},
            }),
            json.dumps({
                "timestamp": _iso(t1),
                "type": "turn_context",
                "payload": {"model": "gpt-6.2-sol", "cwd": "/Users/alice/private-repo"},
            }),
            json.dumps({
                "timestamp": _iso(t1),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 100_000,
                            "cached_input_tokens": 80_000,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 1_000,
                            "reasoning_output_tokens": 200,
                            "total_tokens": 101_000,
                        },
                        "last_token_usage": {
                            "input_tokens": 100_000,
                            "cached_input_tokens": 80_000,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 1_000,
                            "reasoning_output_tokens": 200,
                            "total_tokens": 101_000,
                        },
                    },
                    "rate_limits": {
                        "limit_id": "codex",
                        "plan_type": "pro",
                        "primary": {"used_percent": 11.0, "window_minutes": 10080, "resets_at": int(now.timestamp()) + 86400},
                    },
                },
            }),
            # Duplicate snapshot (identical total_token_usage) -> MUST BE DEDUPED
            json.dumps({
                "timestamp": _iso(t1 + timedelta(seconds=1)),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 100_000,
                            "cached_input_tokens": 80_000,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 1_000,
                            "reasoning_output_tokens": 200,
                            "total_tokens": 101_000,
                        },
                        "last_token_usage": {
                            "input_tokens": 100_000,
                            "cached_input_tokens": 80_000,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 1_000,
                            "reasoning_output_tokens": 200,
                            "total_tokens": 101_000,
                        },
                    },
                },
            }),
            # Model switch to gpt-6.2-astra
            json.dumps({
                "timestamp": _iso(t2),
                "type": "turn_context",
                "payload": {"model": "gpt-6.2-astra", "cwd": "/Users/alice/private-repo"},
            }),
            json.dumps({
                "timestamp": _iso(t3),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 300_000,
                            "cached_input_tokens": 260_000,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 3_000,
                            "reasoning_output_tokens": 700,
                            "total_tokens": 303_000,
                        },
                        "last_token_usage": {
                            "input_tokens": 200_000,
                            "cached_input_tokens": 180_000,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 2_000,
                            "reasoning_output_tokens": 500,
                            "total_tokens": 202_000,
                        },
                    },
                    "rate_limits": {
                        "limit_id": "codex",
                        "plan_type": "pro",
                        "primary": {"used_percent": 14.5, "window_minutes": 10080, "resets_at": int(now.timestamp()) + 86400},
                    },
                },
            }),
        ]
        codex_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        sess = burnhud.parse_codex_file(str(codex_file))
        self.assertEqual(len(sess.events), 2)
        self.assertEqual(sess.events[0].model, "gpt-6.2-sol")
        self.assertEqual(sess.events[0].uncached_input, 20_000)
        self.assertEqual(sess.events[0].cached_input, 80_000)
        self.assertEqual(sess.events[1].model, "gpt-6.2-astra")
        self.assertEqual(sess.events[1].uncached_input, 20_000)
        self.assertEqual(sess.events[1].cached_input, 180_000)
        self.assertEqual(sess.final_total_input, 300_000)
        self.assertEqual(sess.final_output, 3_000)
        self.assertIsNotNone(sess.latest_quota)
        assert sess.latest_quota is not None
        self.assertAlmostEqual(sess.latest_quota.used_percent, 14.5)
        self.assertEqual(sess.latest_quota.plan_type, "pro")

    def test_claude_parser_usage_and_dedup(self) -> None:
        now = datetime(2026, 12, 15, 14, 55, 0, tzinfo=timezone.utc)
        claude_file = self.claude_dir / "secret-repo-name" / "session-1.jsonl"
        lines = [
            # Non-assistant entry ignored
            json.dumps({
                "type": "user",
                "timestamp": _iso(now),
                "message": {"role": "user", "content": "SECRET_CLAUDE_PROMPT_XYZ"},
            }),
            # Streamed assistant chunk 1 (partial output tokens)
            json.dumps({
                "type": "assistant",
                "timestamp": _iso(now),
                "requestId": "req_001",
                "message": {
                    "id": "msg_001",
                    "role": "assistant",
                    "model": "claude-sonnet-4-20250514",
                    "usage": {
                        "input_tokens": 500,
                        "cache_creation_input_tokens": 2000,
                        "cache_read_input_tokens": 50000,
                        "output_tokens": 20,
                    },
                },
            }),
            # Streamed assistant chunk 2 (same requestId & message.id -> replaces chunk 1)
            json.dumps({
                "type": "assistant",
                "timestamp": _iso(now + timedelta(seconds=2)),
                "requestId": "req_001",
                "message": {
                    "id": "msg_001",
                    "role": "assistant",
                    "model": "claude-sonnet-4-20250514",
                    "usage": {
                        "input_tokens": 500,
                        "cache_creation_input_tokens": 2000,
                        "cache_read_input_tokens": 50000,
                        "output_tokens": 800,
                    },
                },
            }),
            # Deduplication when only message.id matches
            json.dumps({
                "type": "assistant",
                "timestamp": _iso(now + timedelta(seconds=3)),
                "message": {
                    "id": "msg_001",
                    "role": "assistant",
                    "model": "claude-sonnet-4-20250514",
                    "usage": {
                        "input_tokens": 500,
                        "cache_creation_input_tokens": 2000,
                        "cache_read_input_tokens": 50000,
                        "output_tokens": 800,
                    },
                },
            }),
            # Distinct second turn with Opus 4
            json.dumps({
                "type": "assistant",
                "timestamp": _iso(now + timedelta(seconds=15)),
                "requestId": "req_002",
                "message": {
                    "id": "msg_002",
                    "role": "assistant",
                    "model": "claude-opus-4-20250514",
                    "usage": {
                        "input_tokens": 1000,
                        "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 9000,
                        "output_tokens": 500,
                    },
                },
            }),
        ]
        claude_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        sess = burnhud.parse_claude_file(str(claude_file))
        self.assertEqual(len(sess.events), 2)
        # First event should have final 800 output tokens, total_input = 500+2000+50000 = 52500
        self.assertEqual(sess.events[0].output_tokens, 800)
        self.assertEqual(sess.events[0].total_input, 52_500)
        self.assertEqual(sess.events[0].cached_input, 50_000)
        self.assertEqual(sess.events[0].cache_write, 2_000)
        # Second event
        self.assertEqual(sess.events[1].model, "claude-opus-4-20250514")
        self.assertEqual(sess.events[1].total_input, 10_000)
        self.assertEqual(sess.events[1].output_tokens, 500)

    def test_gemini_parser_json_and_jsonl(self) -> None:
        now = datetime(2026, 12, 15, 14, 58, 0, tzinfo=timezone.utc)
        gem_json = self.gemini_dir / "projhash" / "chats" / "session-a.json"
        gem_json.write_text(
            json.dumps({
                "sessionId": "abc",
                "startTime": _iso(now),
                "messages": [
                    {"id": "u1", "type": "user", "content": "SECRET_GEMINI_PROMPT_777"},
                    {
                        "id": "g1",
                        "type": "gemini",
                        "timestamp": _iso(now),
                        "model": "gemini-2.5-pro",
                        "tokens": {"input": 40_000, "cached": 30_000, "output": 1_200, "thoughts": 800, "tool": 0, "total": 42_000},
                    },
                ],
            }),
            encoding="utf-8",
        )

        gem_jsonl = self.gemini_dir / "projhash" / "chats" / "session-b.jsonl"
        gem_jsonl.write_text(
            json.dumps({
                "id": "g2",
                "timestamp": _iso(now + timedelta(seconds=10)),
                "model": "gemini-2.5-flash",
                "usageMetadata": {
                    "promptTokenCount": 20_000,
                    "cachedContentTokenCount": 10_000,
                    "candidatesTokenCount": 500,
                    "thoughtsTokenCount": 100,
                },
            }) + "\n",
            encoding="utf-8",
        )

        s_a = burnhud.parse_gemini_file(str(gem_json))
        self.assertEqual(len(s_a.events), 1)
        self.assertEqual(s_a.events[0].uncached_input, 10_000)
        self.assertEqual(s_a.events[0].cached_input, 30_000)
        self.assertEqual(s_a.events[0].output_tokens, 2_000)  # output + thoughts
        self.assertEqual(s_a.events[0].reasoning_tokens, 800)

        s_b = burnhud.parse_gemini_file(str(gem_jsonl))
        self.assertEqual(len(s_b.events), 1)
        self.assertEqual(s_b.events[0].model, "gemini-2.5-flash")
        self.assertEqual(s_b.events[0].uncached_input, 10_000)
        self.assertEqual(s_b.events[0].cached_input, 10_000)
        self.assertEqual(s_b.events[0].output_tokens, 600)

    def test_aggregator_caching_ranges_privacy_and_http(self) -> None:
        now = datetime(2026, 12, 15, 15, 0, 0, tzinfo=timezone.utc)
        old_10d = now - timedelta(days=10)
        recent_2m = now - timedelta(minutes=2)

        # Codex file with one old event (10d ago) + one live event (2m ago)
        codex_file = self.codex_dir / "2026" / "12" / "15" / "s1.jsonl"
        codex_lines = [
            json.dumps({"timestamp": _iso(old_10d), "type": "turn_context", "payload": {"model": "gpt-6.2-sol", "cwd": "/Users/secret/my-private-project"}}),
            json.dumps({
                "timestamp": _iso(old_10d),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {"input_tokens": 1_000_000, "cached_input_tokens": 900_000, "output_tokens": 10_000, "total_tokens": 1_010_000},
                        "last_token_usage": {"input_tokens": 1_000_000, "cached_input_tokens": 900_000, "output_tokens": 10_000, "total_tokens": 1_010_000},
                    },
                },
            }),
            json.dumps({
                "timestamp": _iso(recent_2m),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {"input_tokens": 2_000_000, "cached_input_tokens": 1_900_000, "output_tokens": 20_000, "total_tokens": 2_020_000},
                        "last_token_usage": {"input_tokens": 1_000_000, "cached_input_tokens": 1_000_000, "output_tokens": 10_000, "total_tokens": 1_010_000},
                    },
                    "rate_limits": {
                        "limit_id": "codex",
                        "plan_type": "pro",
                        "primary": {"used_percent": 12.0, "window_minutes": 10080, "resets_at": int(now.timestamp()) + 3600 * 50},
                    },
                },
            }),
        ]
        codex_file.write_text("\n".join(codex_lines) + "\n", encoding="utf-8")

        # Claude file with secret text in filename & content
        claude_file = self.claude_dir / "secret-repo-name" / "c1.jsonl"
        claude_file.write_text(
            json.dumps({
                "type": "assistant",
                "timestamp": _iso(recent_2m),
                "requestId": "r1",
                "message": {
                    "id": "m1",
                    "role": "assistant",
                    "model": "claude-sonnet-4",
                    "content": [{"type": "text", "text": "SUPER_SECRET_API_KEY_12345"}],
                    "usage": {"input_tokens": 100_000, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 900_000, "output_tokens": 10_000},
                },
            }) + "\n",
            encoding="utf-8",
        )

        # Gemini file
        gem_file = self.gemini_dir / "projhash" / "chats" / "g1.json"
        gem_file.write_text(
            json.dumps({
                "messages": [{
                    "id": "gm1",
                    "timestamp": _iso(recent_2m),
                    "model": "gemini-2.5-pro",
                    "content": "PRIVATE_GEMINI_SOURCE_CODE",
                    "tokens": {"input": 500_000, "cached": 400_000, "output": 5_000, "thoughts": 0, "total": 505_000},
                }]
            }),
            encoding="utf-8",
        )

        agg = burnhud.TelemetryAggregator(
            codex_dir=str(self.codex_dir),
            claude_dir=str(self.claude_dir),
            gemini_dir=str(self.gemini_dir),
        )

        # First collect -> 3 cache misses
        m1 = agg.collect(now_epoch=now.timestamp())
        self.assertEqual(agg.cache_misses, 3)
        self.assertEqual(agg.cache_hits, 0)
        self.assertTrue(m1["privacy_safe"])
        self.assertEqual(m1["sessions_count"], 3)
        self.assertEqual(m1["active_sessions"], 3)
        self.assertEqual(m1["all_time"]["input_tokens"], 3_500_000)
        self.assertEqual(m1["last_7d"]["input_tokens"], 2_500_000)  # excludes 10d old event
        self.assertGreater(m1["live_rate_per_hr"], 0.0)
        self.assertEqual(len(m1["series"]), 24)
        self.assertEqual(m1["quota"]["used_percent"], 12.0)

        # Strict privacy audit: ensure zero private strings or paths appear anywhere in JSON
        serialized = json.dumps(m1)
        for forbidden in [
            "my-private-project",
            "secret-repo-name",
            "SUPER_SECRET_API_KEY_12345",
            "PRIVATE_GEMINI_SOURCE_CODE",
            "/Users/secret",
            str(self.root),
            "rollout",
            "projhash",
        ]:
            self.assertNotIn(forbidden, serialized)

        # Second collect without changes -> 3 cache hits
        m2 = agg.collect(now_epoch=now.timestamp())
        self.assertEqual(agg.cache_hits, 3)
        self.assertEqual(m2["all_time"]["total_tokens"], m1["all_time"]["total_tokens"])

        # Modify claude file -> cache invalidates for that 1 file
        with open(claude_file, "a", encoding="utf-8") as fh:
            fh.write(
                json.dumps({
                    "type": "assistant",
                    "timestamp": _iso(now - timedelta(seconds=30)),
                    "requestId": "r2",
                    "message": {
                        "id": "m2",
                        "role": "assistant",
                        "model": "claude-sonnet-4",
                        "usage": {"input_tokens": 50_000, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1_000},
                    },
                }) + "\n"
            )
        m3 = agg.collect(now_epoch=now.timestamp())
        self.assertEqual(agg.cache_misses, 4)  # only the modified file reparsed
        self.assertEqual(m3["all_time"]["input_tokens"], 3_550_000)

        # Live HTTP server smoke test on ephemeral port
        srv = burnhud.BurnHUDServer(("127.0.0.1", 0), agg, sse_interval=0.2)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/metrics", timeout=3) as r:
                self.assertEqual(r.status, 200)
                api_data = json.loads(r.read().decode("utf-8"))
                self.assertTrue(api_data["privacy_safe"])
                self.assertEqual(api_data["sessions_count"], 3)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/overlay?theme=cyber&bg=transparent", timeout=3) as r:
                html = r.read().decode("utf-8")
                self.assertIn("BurnHUD", html)
                self.assertIn("theme-cyber", html)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as r:
                html = r.read().decode("utf-8")
                self.assertIn("Export Real Burn Receipt PNG", html)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/events", timeout=3) as r:
                line1 = r.readline().decode("utf-8").strip()
                line2 = r.readline().decode("utf-8").strip()
                self.assertEqual(line1, "event: metrics")
                self.assertTrue(line2.startswith("data: "))
                sse_payload = json.loads(line2[len("data: "):])
                self.assertTrue(sse_payload["privacy_safe"])
        finally:
            srv.shutdown_event.set()
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
