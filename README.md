# skillcheck

Checks, improves and installs agent skills, and shows everything Claude Code loads on your computer. There are two ways
to use it:

* **The desktop app** (`app/`): for managing your whole Claude Code setup. See [Desktop app](#desktop-app).
* **The command line**: one command that runs every agent-skill scanner and evaluator it can find, merges their results,
  and writes a single self-contained HTML dashboard (plus `report.json`).

```powershell
skillcheck check anthropics/skills/skills/skill-creator --open
skillcheck check library --open                       # everything in ~/.claude/skills
skillcheck check .\my-skill `
    --compare https://github.com/someone/skills/tree/main/commit-pro .\my-skill-merged `
    --open
```

## Desktop app

`app/` is a Tauri 2 + Angular app. It has two jobs.

### Take a skill from found to installed

1. **Find & import** a skill from a folder, a GitHub URL or your installed library, or write a new one with Claude.
2. **Check & evaluate** with every scanner below (live progress, one merged report per version).
3. **Make & improve**: on REVIEW, Claude rewrites a copy of the skill from the findings, and the new version is
   checked again. The workflow stops when the score stops going up.
4. **Install approved**: PASS installs into your skills folder; REVIEW needs an override and BLOCK never
   installs. If the skill is already installed you choose: archive that copy in
   `~/.skillcheck/backups` (the default; uninstalling puts it back) or install over it, which deletes it.

Improving a skill never changes the installed copy. The better version waits in skillcheck until you install it. A
workflow installs a passing skill by itself only if you turn that on in Settings.

A new version waits for your decision: compare it with yours, then keep yours or install the new one. When Improve
finds nothing worth changing, or you keep yours, skillcheck marks the skill with the date. Workflow runs over several
skills then skip it, and improving it again asks first and says what the last run cost. The mark goes when the skill
changes, or when skillcheck's own checks do: their code, your checker recipes, or the check settings. A newer release
of an outside scanner doesn't clear it.

### See and change what Claude Code loads

| Page | What it shows |
|---|---|
| Overview | One card per area, with its count and what wants a look |
| Your setup | What makes Claude Code slower or costlier here, why it matters and what to do |
| Projects | Every project Claude Code has opened, and what loads in each |
| Skills | Every skill Claude Code loads, where it comes from, its check and how often it runs |
| Agents, Commands | Every agent and command file, which you can edit or set aside |
| Hooks | Every hook, from each settings file and plugin, which you can edit or turn off |
| Memory & rules | Every instruction file Claude Code reads into a session |
| Permissions | The allow, ask and deny rules in every settings file |
| Plugins, MCP servers | What is installed, what each one adds, and its on/off switches |
| Profiles | Named sets of switches, applied and undone together |
| Usage | Tokens from Claude Code's logs, priced at API rates |
| Insights report | The report Claude Code's own `/insights` command wrote |

These pages read your real files live. Edits and switches made on them can be undone.

The Skills page also shows what Claude was really told about each skill in a recent chat: its description, part of it, or
only its name. Claude Code's list of skills has a fixed size, and a full list drops descriptions. This is read from Claude
Code's own log.

### How it works

Extra checkers and makers can be added without code as JSON recipes (Tool recipes page, or files in
`~/.skillcheck/recipes`).

The app's engine is this Python package: `skillcheck serve` speaks JSON lines to the Tauri shell. Data lives in
`~/.skillcheck` (`SKILLCHECK_HOME` overrides it).

### Build it

**There is no installer yet.** One is planned for version 1.0. Until then you build the app on the computer that will run
it, and it keeps using this folder: the app runs its engine from the `.venv` here, so don't move or delete the folder.

You need Rust, Node and [uv](https://docs.astral.sh/uv/). Once, from this folder:

```powershell
uv venv; uv pip install -e .; npm --prefix app install
```

Then build it. This makes `app\src-tauri\target\release\skillcheck.exe`, and `-Shortcut` adds it to the Start menu:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-app.ps1 -Shortcut
```

To update, close skillcheck, run `git pull` and build again. Python changes need only a restart, but changes to the
screens need the rebuild.

### Work on it

Run the app from source with `npx tauri dev` in `app/`.

UI-only development against a browser: run `skillcheck serve --http 8765` with `SKILLCHECK_DEV_TOKEN=dev`, then
`npm start` in `app/` and open http://localhost:4200.

Python tests: `python -m unittest discover -s tests`. Angular tests: `npm test` in `app/`.

## Set up the command line and the scanners

Windows (PowerShell, from this folder):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-tools.ps1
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
| Quality | skillcheck structure & quality (spec, trigger phrase, token budget, links, examples) | nothing | on |
| Quality | Agent Skills reference validator (`agentskills validate`) | `skills-ref` | on |
| Quality | SkillEvaluator Tier 1 (quality score, PII, gitleaks, Bandit, licence, harness compat) | `skillevaluator` | on |
| Efficiency | skillcheck efficiency (tokens per chat and per use, cut-off descriptions, repeated text, hard-to-find files) | nothing | on |
| Duplication | SkillEvaluator Tier 2 (embedding dedup) | `NVIDIA_API_KEY` or `OPENAI_API_KEY` | `--llm` |
| Duplication | Library overlap (description similarity, name clashes, always-loaded token cost) | nothing | library/compare |
| Live | Trigger routing test (does the right skill get picked, or does a sibling steal it?) | claude CLI or `ANTHROPIC_API_KEY` | `--llm` |

When `--llm` is on and the `claude` CLI is installed, SkillSpector and SkillScan use your Claude Code sign-in, so
you don't need an API key.

## How the verdict works

Single scanners produce both false positives and false negatives (in testing, SkillScan flags the word "eval" in
plain prose as critical). So skillcheck **merges findings across tools** (same issue type, same file, lines
within 2), counts how many independent scanners agree, and decides from that:

* **BLOCK**: a critical issue confirmed by 2+ scanners, or 3+ scanners report high/critical.
* **REVIEW**: 2 scanners flag high+, a single scanner says critical / do-not-install, any high issue,
  security score under 70, or quality under 60.
* **INCOMPLETE**: fewer than 2 security scanners ran.
* **PASS**: none of the above.

Read a warning and found it harmless? Open it under **All findings** and choose **Checked, not a problem…**, with a
reason. It stays in the report but no longer counts toward the verdict or the scores, in this report and in later
checks of the same skill. The report keeps saying what the verdict would be without your marks. A mark drops off when
anything in the skill changes, or when the scanner later rates the same thing worse.

With **Use LLM analysis** on, a skill that wouldn't pass also gets a **second look**: Claude reads the files behind each
security warning and says whether it is a false alarm, real but expected, a problem, or unclear. A "false alarm" must
quote a line that skillcheck then finds in the flagged file. The answers are shown in the report, with the verdict you
would get without them.

* **Clear false alarms automatically** (Settings, on by default) lets a false alarm stop counting by itself, only on
  skills you surely made: ones made here, ones from your own GitHub account, or ones you labelled as yours.
* It never clears a warning about text written to fool a reader, or one another scanner agrees with.
* **Count it anyway** puts a warning back, and stays in force when the skill changes.
* `python -m tests.look_trial` tests whether made-up hostile skills can fool it. It asks nothing without `--yes`,
  because it uses Claude, and it stops at the spending cap you give with `--cap`. It passed on 2026-12-20: in 26
  tries on 13 hostile skills none fooled it (Claude's own safety filter stopped 1 answer, which then cleared
  nothing), and all 8 tries on honest skills were cleared. It cost $1.16.

Scores are 0-100. Security starts at 100 and loses points per merged issue. An issue confirmed by 2+ scanners
costs the full amount; one reported by a single scanner costs half. Quality is a weighted average of the quality
tools, with the pass/fail validator counting half. Efficiency says what the skill costs in tokens; it never changes
the verdict. The live score is the trigger test's; a reputation score appears
only when a tool you added gives one; "—" means the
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
--live           tools you added that run the skill with an agent (can be slow and cost tokens)
--allow-upload   tools you added that send skill contents to a vendor API
--only/--skip    comma-separated tool ids (see `skillcheck tools`)
--fail-on review|block   exit 1 for CI or a pre-install hook
--out DIR        default ~/.skillcheck/reports/<time>-<name>
--refresh        re-download GitHub targets
```

Environment: `GITHUB_TOKEN`, `ANTHROPIC_API_KEY`, `SKILL_SCANNER_LLM_API_KEY`,
`VIRUSTOTAL_API_KEY` (adds VirusTotal to Cisco), `NVIDIA_API_KEY` / `OPENAI_API_KEY` (Tier 2),
`SKILLCHECK_MODEL` (trigger test, default `claude-haiku-5-5`),
`SKILLCHECK_TOOL_PATH` (extra folders to look for tool executables), `SKILLCHECK_OFFLINE=1`.

## Testing whether a skill helps

A skill's **Test** tab runs two Microsoft tools. You start each run yourself, and each uses paid Claude calls on
your Anthropic API key. No check, setting or workflow can start one.

* **Test tasks**: Claude reads the skill and writes 10 hard tasks, most with a page or two of material where
  what matters is easy to miss. Another call, which never sees the skill, writes the checklists, so they don't just
  reward the skill's habits. You can read them before paying for a run, and every version of the skill gets the same
  tasks.
* **waza** does each task with and without the skill and compares the answers. The score is how many checks each half
  met, and every miss is listed. A gap that chance could easily make counts as no clear difference.
* **SkillOpt** tries adding rules to the end of `SKILL.md`. It makes a new version only if that version beats the
  original on three tasks SkillOpt never saw, and the new version is then checked as usual.

Both run in throwaway Docker containers. They get a copy of the skill, none of your folders, no internet and no API
key. A second container passes requests to `api.anthropic.com` only, holds the key, and ends a run before any call that
could pass the cost limit (Settings, $2 by default). You need Docker running Linux containers; the
**Build the box** button makes the image, about 700 MB.

Limits:

* waza tests GitHub Copilot's agent with the skill's text added, not Claude Code. Treat the score as a hint. It never
  changes the verdict.
* Skills that need the internet, your files, pictures or Windows programs can't be tested fairly. The tab says so
  instead of showing a score.
* SkillOpt judges written answers, so it suits writing skills better than skills that mostly run tools.
* waza flatters a version SkillOpt made, because SkillOpt practised on some of the same tasks.
* Only a version that passed its check can be tested. Containers share Docker's Linux system, and an escape is rare
  but possible.

## Adding a tool

Write an `Adapter` subclass in `skillcheck/adapters/` that maps the tool's output to `Finding` objects
(`severity`, `category`, `file`, `line`) and add it to `ALL_ADAPTERS`. Scoring, the consensus grid and the
dashboard pick it up automatically.

## Safety notes

* Remote repos are downloaded into `~/.skillcheck/cache` and only read. None of the built-in
  checkers executes anything in a scanned skill.
* `examples/library/shady-formatter` is an inert malicious-looking test fixture. Don't install it.
* A PASS means no scanner found a known pattern. It is not a guarantee. Read the scripts of anything you install.
