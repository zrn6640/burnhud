# BurnHUD

**Zero-config OBS Browser Source & local AI spend HUD for OpenAI Codex CLI, Claude Code, and Gemini CLI.**

[![Live Interactive Sandbox](https://img.shields.io/badge/Live_Sandbox-Try_in_Browser-f97316?style=for-the-badge)](https://zrn6640.github.io/burnhud/)
[![中文沙盒预览](https://img.shields.io/badge/%E4%B8%AD%E6%96%87%E6%B2%99%E7%9B%92-%E7%AB%8B%E5%8D%B3%E4%BD%93%E9%AA%8C-22c55e?style=for-the-badge)](https://zrn6640.github.io/burnhud/?lang=zh)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](./LICENSE)
[![Python 3.9+ Zero Deps](https://img.shields.io/badge/Python_3.9%2B-Zero_Dependencies-38bdf8?style=for-the-badge)](#quick-start)

Watch your live token velocity, prompt-cache savings, real weekly subscription quota, and `+$50` swarm spike alerts directly on stream or desktop — **100% local, zero API keys, zero cookies, pure Python stdlib**.

> **[Try the interactive browser sandbox →](https://zrn6640.github.io/burnhud/)** (switch all 4 broadcast themes, test the `+$50` spike alert SFX, and export a PNG receipt with zero install) · **[中文版在线体验 →](https://zrn6640.github.io/burnhud/?lang=zh)**

---

## Real Local Telemetry Preview

Running `python3 burnhud.py` against 51 real local Codex sessions (141 MB of JSONL logs scanned in ~12 ms cached):

![BurnHUD Local Control Studio & Live OBS Overlay](./assets/burnhud-real-overlay.png)

### 1-Click "AI Burn Receipt" PNG Export

Generate a privacy-safe, shareable receipt card for X / Reddit / Discord / Xiaohongshu directly from your real local telemetry (no prompts, repo names, or paths ever exposed):

![BurnHUD Real Burn Receipt PNG](./assets/burnhud-real-receipt.png)

---

## Why BurnHUD?

Tools like `CodexBar` and `ccusage` are awesome for private menu bars or terminal summaries. **BurnHUD** is built specifically for **streamers, YouTubers, and Build-in-Public developers** who want live broadcast visuals without wiring custom Node servers or leaking API keys:

| Feature | BurnHUD (Local Core) |
| --- | --- |
| **Dependencies** | Single file (`burnhud.py`), Python 3.9+ stdlib only — `pip install` not needed |
| **Auth / Privacy** | Read-only local log parsing on `127.0.0.1` — **zero API keys, zero cookies, zero prompts read** |
| **OBS Browser Source** | Transparent `http://127.0.0.1:4519/overlay?theme=streamer&bg=transparent` ready in 10s |
| **Broadcast Skins** | 4 built-in themes (`Streamer Dark`, `Cyber HUD`, `CRT Terminal`, `Liquid Glass`) |
| **Telemetry** | Today / 7d / All-Time API-equiv USD, live `$/hr` velocity, prompt cache savings, real Codex Pro weekly quota bar |
| **Shareable Proof** | 1-click HTML5 Canvas **AI Burn Receipt PNG** + WebAudio `+$50` spike alert SFX |

---

## Quick Start

### Option A — Run the single file directly (no clone, no pip)

```bash
curl -sO https://raw.githubusercontent.com/zrn6640/burnhud/main/burnhud.py
python3 burnhud.py
```

### Option B — Clone the repository

```bash
git clone https://github.com/zrn6640/burnhud.git
cd burnhud
python3 burnhud.py
```

By default, BurnHUD binds to `127.0.0.1:4519` and opens the Control Studio in your browser.

```bash
# Headless mode (for OBS-only usage)
python3 burnhud.py --port 4519 --no-browser

# Print privacy-safe JSON telemetry once and exit (great for scripts / tmux / status bars)
python3 burnhud.py --once-json
```

---

## 10-Second OBS Studio Setup

1. Run `python3 burnhud.py --no-browser`.
2. In OBS Studio, add a **Browser Source**:
   - **URL**: `http://127.0.0.1:4519/overlay?theme=streamer&range=all&bg=transparent`
   - **Width**: `460` · **Height**: `480`
   - Keep transparent background enabled.
3. Optional URL query parameters:
   - `theme`: `streamer` | `cyber` | `crt` | `glass`
   - `range`: `all` | `7d` | `today`
   - `bg`: `transparent` | `dark`

---

## Supported Local Log Sources & Privacy Guarantee

BurnHUD operates **strictly read-only** and binds to `127.0.0.1` only. It inspects **only** timestamps, sanitized model identifiers, token usage counts, and subscription rate-limit percentages — **never** prompts, code, message contents, repository names, usernames, or file paths.

- **OpenAI Codex CLI**: `~/.codex/sessions/**/*.jsonl` (`turn_context` + `event_msg` `token_count`, fast substring pre-filtering + `(mtime_ns, size)` caching, real `rate_limits.primary` quota bar)
- **Claude Code**: `~/.claude/projects/**/*.jsonl` (assistant `message.usage` deduplicated by `requestId` / `message.id`)
- **Gemini CLI**: `~/.gemini/tmp/**/chats/*.json` and `*.jsonl` (`tokens`, `usageMetadata`, or `usage`)

Subscription plans (such as Codex Pro) are explicitly labeled **API-Equiv Value** so stream viewers never confuse subscription value with raw API billing.

### HTTP Endpoints

| Endpoint | Description |
| --- | --- |
| `GET /` | Local Control Studio (live OBS preview, alpha checkerboard toggle, theme/range switcher, Copy OBS URL, `+$50` Spike SFX test, 1-click Burn Receipt PNG) |
| `GET /overlay` | Standalone transparent OBS Browser Source HUD |
| `GET /api/metrics` | Privacy-safe JSON metrics snapshot (`privacy_safe: true`) |
| `GET /events` | Server-Sent Events stream pushing updates every 2 seconds |

---

## Running Tests

```bash
python3 -m unittest -v test_parsers.py
```

---

## Open Core & Early Bird Pro Pack ($12 one-time)

- **`burnhud.py` (Core CLI & OBS Overlay)** is **free and MIT open-source**.
- Interested in a **signed macOS menu-bar + always-on-top floating `.dmg` / Windows `.exe` app, 12+ streamer HUD skins, custom spike alert SFX packs, and zero-terminal setup**?
  👉 **[Join the $12 Early Bird Desktop Pack waitlist (1-click GitHub Issue)](https://github.com/zrn6640/burnhud/issues/new?title=BurnHUD+Early+Bird+%2412+Waitlist&body=I+want+BurnHUD+Pro+Desktop+Pack+%28%2412+early+bird%29.%0AOS%3A+macOS+%2F+Windows%0AAgents+I+use%3A+Codex+%2F+Claude+Code+%2F+Gemini+CLI%0AWhat+I+want+most%3A+)**

---

## 中文简介

**BurnHUD** 是一款零依赖、纯本地只读运行的 **AI 编程烧钱实时 HUD 与 OBS 透明悬浮插件**，原生支持 **OpenAI Codex CLI / Claude Code / Gemini CLI**：

- **零隐私风险**：只读本地日志里的 Token 数、模型名与官方周额度进度条，**不需要任何 API Key 或 Cookie**，不读取提示词、代码和本地路径；
- **一行命令启动**：仅需 Python 3.9+（纯标准库、免 `pip install`），`python3 burnhud.py` 秒开控制面板 + `http://127.0.0.1:4519/overlay` 透明 OBS 浏览器源；
- **直播与装杯两不误**：内置 4 套主播皮肤、实测缓存省钱统计、爆表红框警报音效、一键导出「AI 烧钱战报 PNG」。
- **在线免装体验**：[https://zrn6640.github.io/burnhud/?lang=zh](https://zrn6640.github.io/burnhud/?lang=zh)
