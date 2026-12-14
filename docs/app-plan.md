# skillcheck desktop app: build brief

Decided with Matt on 2026-12-13. The HTML report was the MVP; this turns skillcheck into a desktop app that pulls
in outside skill checkers, evaluators and makers and runs them as one continuous workflow.

## Decisions (fixed)

| Topic | Decision |
|---|---|
| Stack | Tauri 2 shell (pinned to major 2, never the 3.0 alphas) + Angular 22 UI. The Python engine runs underneath as a sidecar process. |
| Workflow | Find & import → Check & evaluate → Make & improve (re-check automatically) → Install approved. |
| New tools | Hand-written adapters for known tools, plus no-code **tool recipes** added in the app. |
| Overnight permissions | Install scanners with uv, local git commits (no push, no GitHub repo), small Claude token spend, Docker sandboxes. |

## Architecture

```
Angular UI  ──invoke/listen──▶  Rust (Tauri)  ──stdin/stdout JSON lines──▶  Python engine (skillcheck serve)
 display only                    spawn + relay only                          owns all state, runs every tool
```

* **Engine owns state.** SQLite (stdlib `sqlite3`) at `~/.skillcheck/app.db`: imported skills, versions, pipeline
  runs, stage results, installs, recipes, settings. Workspace copies live in `~/.skillcheck/workspace/`.
* **Protocol.** One JSON object per line. Requests `{"id", "method", "params"}`; replies `{"id", "result"|"error"}`;
  events `{"event", "data"}`. Stdout writes are serialized with a lock (worker threads emit events).
  The engine runs with `PYTHONUTF8=1`; every child process is started with `CREATE_NO_WINDOW`.
* **Rust is thin.** Spawns the engine, forwards requests, re-emits stdout lines as Tauri events, kills the engine on exit.
* **Angular displays.** Skill text is only ever rendered through interpolation (escaped), never `[innerHTML]`.
  Strict Tauri CSP.

## Workflow stages

1. **Find & import** – GitHub URL / `owner/repo[/path]`, skills.sh search, local folder, current library.
   Import copies the skill into the workspace (version 1) with provenance. Originals are never edited.
2. **Check & evaluate** – the existing engine (`run_check`) with structured progress events. Verdict BLOCK/REVIEW/PASS/INCOMPLETE.
3. **Make & improve** – a *maker* (built-in Claude CLI improver, or a recipe maker such as Anthropic's skill-creator)
   writes a new version into a fresh working copy, which is re-checked automatically. Diff shown. Attempts capped.
   "Make" can also create a brand-new skill from a description.
4. **Install approved** – copies a chosen version to the install root (a setting; default `~/.claude/skills`).
   BLOCK can't be installed; REVIEW needs an explicit override. An existing skill is backed up first and the
   install is recorded (version, hash, verdict). **Overnight testing uses a temp install root only.**

A pipeline run chains the stages with a policy: auto-improve on REVIEW (up to N attempts), stop on BLOCK,
queue PASS for install approval.

## Tool recipes

JSON files in `~/.skillcheck/recipes/` (only the app's own config, never from an imported skill).
Fields: id, display, kind (security|quality|live|maker), argv list with placeholders (`{skill_dir}`, `{out_file}`,
`{work_dir}`), output parser (`sarif` | `json` with a field mapping | `exit-code`), opt-in group, timeout.
Run as an argv list, never through a shell.

## Build rules

* `CARGO_BUILD_JOBS` capped (half the cores), long builds in the background.
* Verify `frontendDist` against the real Angular build output (`dist/<app>/browser`).
* Tests: Python `unittest` (engine + protocol, headless), Angular unit tests, Rust `cargo test` for the bridge.

## Slice order

1. Vertical slice: Tauri shell + `serve` + check one example skill + results view with live progress.
2. Find & import (with workspace + versions).
3. Pipeline runner + Make & improve with re-check and diff.
4. Install approved (install root setting, backups, record).
5. Tool recipes (SARIF + JSON mapping) and a recipe editor.
6. Tools screen (install status, install button), settings, library view.
7. Packaging (engine bundled as a sidecar binary), polish, morning summary.

## Progress log

* 2026-12-13 23:xx – Test encoding fix; git init with baseline commit 4b5f264; scanner install started; brief written.
