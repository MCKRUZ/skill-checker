# skillcheck

One command that runs every agent-skill scanner and evaluator it can find, merges their results, and writes a
single self-contained HTML dashboard (plus `report.json`).

```powershell
skillcheck check anthropics/skills/skills/skill-creator --open
skillcheck check library --open                       # everything in ~/.claude/skills
skillcheck check .\my-skill `
    --compare https://github.com/someone/skills/tree/main/commit-pro .\my-skill-merged `
    --open
```

## Desktop app

`app/` is a Tauri 2 + Angular desktop app that runs the whole flow for many skills at once:

1. **Find & import** a skill from a folder, a GitHub URL or your installed library, or write a new one with Claude.
2. **Check & evaluate** with every scanner below (live progress, one merged report per version).
3. **Make & improve**: on REVIEW, Claude rewrites a copy of the skill from the findings, and the new version is
   checked again. The workflow stops when the score stops going up.
4. **Install approved**: PASS installs into your skills folder; REVIEW needs an override and BLOCK never
   installs. An existing folder is moved to `~/.skillcheck/backups`, never deleted, and put back on uninstall.

Extra checkers and makers can be added without code as JSON recipes (Tool recipes page, or files in
`~/.skillcheck/recipes`).

The app's engine is this Python package: `skillcheck serve` speaks JSON lines to the Tauri shell. Data lives in
`~/.skillcheck` (`SKILLCHECK_HOME` overrides it).

Run it from source (Rust, Node and the `.venv` set up first):

```powershell
cd app; npm install; npx tauri dev
```

UI-only development against a browser: run `skillcheck serve --http 8765` with `SKILLCHECK_DEV_TOKEN=dev`, then
`npm start` in `app/` and open http://localhost:4200.

Python tests: `python -m unittest discover -s tests`. Angular tests: `npm test` in `app/`.

## Setup

Windows (PowerShell, from this folder):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-tools.ps1
# add -WithTier3 for SkillEvaluator's Docker live evals
skillcheck tools
```

macOS / Linux: `scripts/install-tools.sh` (or `uv tool install . && skillcheck install-tools`).

skillcheck itself is stdlib-only Python. Each scanner goes into its own isolated `uv tool` environment, because
their dependencies conflict with one another. `skillcheck tools` shows what is ready, what is missing and how to
enable it. Anything missing is skipped with a reason, so a run never fails because one tool is absent.

## What it runs

| Kind | Tool | Needs | Default |
|---|---|---|---|
| Security | skillcheck file hygiene (hidden Unicode, symlink escapes, binaries, egress map) | nothing | on |
| Security | Cisco `skill-scanner` (YARA, AST, taint flow, behavioural; OSV) | `cisco-ai-skill-scanner` | on |
| Security | NVIDIA SkillSpector (71 patterns, 0-100 risk, install recommendation) | `skillspector` | on |
| Security | SkillGuard (+ cross-skill privilege chains in library mode) | `skillguard-cli` | on |
| Security | SkillScan audit | `skillscan` | on |
| Security | SkillScan predict (LLM dry-run of what an agent would do) | claude CLI or API key | `--llm` |
| Security | Snyk Agent Scan (sends skill contents to Snyk) | `SNYK_TOKEN` | `--allow-upload` |
| Quality | skillcheck structure & quality (spec, trigger phrase, token budget, links, examples) | nothing | on |
| Quality | Agent Skills reference validator (`agentskills validate`) | `skills-ref` | on |
| Quality | skill-validator (tokens, density, contamination) | Go tool | on |
| Quality | SkillEvaluator Tier 1 (quality score, PII, gitleaks, Bandit, licence, harness compat) | `skillevaluator` | on |
| Duplication | SkillEvaluator Tier 2 (embedding dedup) | `NVIDIA_API_KEY` or `OPENAI_API_KEY` | `--llm` |
| Duplication | Library overlap (description similarity, name clashes, always-loaded token cost) | nothing | library/compare |
| Reputation | GitHub health (stars, recency, licence, archived, vendor-official owner) | network; uses `GITHUB_TOKEN` or `gh auth token` | on |
| Reputation | skills.sh audits (Gen Agent Trust Hub, Socket, Snyk, Runlayer, ZeroLeaks) + installs | network | on |
| Live | Trigger routing test (does the right skill get picked, or does a sibling steal it?) | claude CLI or `ANTHROPIC_API_KEY` | `--llm` |
| Live | SkillScan sandbox test (runs the skill with Claude in Docker) | Docker | `--live` |
| Live | SkillEvaluator Tier 3 (paired with/without runs, Skill Lift) | Docker + `skillevaluator[tier3]` + model key | `--live` |

When `--llm` is on and the `claude` CLI is installed, SkillSpector and SkillScan use your Claude Code sign-in, so
you don't need an API key.

## How the verdict works

Single scanners produce both false positives and false negatives (in testing, SkillScan flags the word "eval" in
plain prose as critical). So skillcheck **merges findings across tools** (same issue type, same file, lines
within 2), counts how many independent scanners agree, and decides from that:

* **BLOCK**: a critical issue confirmed by 2+ scanners, or 3+ scanners report high/critical, or 2+ skills.sh
  auditors fail it.
* **REVIEW**: 2 scanners flag high+, a single scanner says critical / do-not-install, one registry audit fails,
  any high issue, security score under 70, quality under 60, or a live eval shows the skill makes the agent worse.
* **INCOMPLETE**: fewer than 2 security scanners ran.
* **PASS**: none of the above.

Scores are 0-100. Security starts at 100 and loses points per merged issue. An issue confirmed by 2+ scanners
costs the full amount; one reported by a single scanner costs half. Quality is a weighted average of the quality
tools, with pass/fail validators counting half. Reputation and live scores come from their tools; "—" means the
check didn't run.

## The dashboard

* **Single skill**: verdict and reasons, four score meters, a consensus grid (issue type × tool, worst
  severity), merged security issues with agreement dots, every tool's status and its own verdict, all findings
  (filterable), and measurements.
* **Library**: block/review/pass counts, a sortable skills table, a trigger-overlap heat map, always-loaded
  description cost, trigger-routing collisions (`--llm`) and cross-skill privilege chains.
* **Compare** (`--compare B [C]`): side-by-side scores, rule-level diff (only in A / in both / only in B),
  **conflicts** (the same rule with different numbers), descriptions, and for a three-way compare, how much of
  each source the merge kept and what it dropped.

Every chart has a table view. The report works offline, supports light and dark mode, and treats all skill
text as untrusted: it is inserted only with `textContent`, and a CSP blocks network access. Raw tool outputs are
saved under `raw/` next to the report.

## Options

```
--llm            LLM-backed analyzers + trigger test (sends skill text to a model)
--live           sandboxed agent runs in Docker (slow, costs tokens)
--allow-upload   tools that send skill contents to a vendor API (Snyk)
--only/--skip    comma-separated tool ids (see `skillcheck tools`)
--fail-on review|block   exit 1 for CI or a pre-install hook
--out DIR        default ~/.skillcheck/reports/<time>-<name>
--refresh        re-download GitHub targets
```

Environment: `GITHUB_TOKEN`, `SKILLS_SH_TOKEN`, `SNYK_TOKEN`, `ANTHROPIC_API_KEY`, `SKILL_SCANNER_LLM_API_KEY`,
`VIRUSTOTAL_API_KEY` (adds VirusTotal to Cisco), `NVIDIA_API_KEY` / `OPENAI_API_KEY` (Tier 2),
`SKILLCHECK_MODEL` (trigger test, default `claude-haiku-5-5`), `SKILLCHECK_T3_CASES` (default 10) / `_ATTEMPTS` / `_AGENT`,
`SKILLCHECK_T3_TEST_MODEL` (writes the Tier 3 tests, default `claude-opus-5-5`),
`SKILLCHECK_TOOL_PATH` (extra folders to look for tool executables), `SKILLCHECK_OFFLINE=1`.

## Adding a tool

Write an `Adapter` subclass in `skillcheck/adapters/` that maps the tool's output to `Finding` objects
(`severity`, `category`, `file`, `line`) and add it to `ALL_ADAPTERS`. Scoring, the consensus grid and the
dashboard pick it up automatically.

## Safety notes

* Remote repos are downloaded into `~/.skillcheck/cache` and only read. Nothing in a scanned skill is
  executed, except in `--live` runs, which happen inside Docker sandboxes.
* `examples/library/shady-formatter` is an inert malicious-looking test fixture. Don't install it.
* A PASS means no scanner found a known pattern. It is not a guarantee. Read the scripts of anything you install.

Tests: `python -m unittest discover -s tests`
