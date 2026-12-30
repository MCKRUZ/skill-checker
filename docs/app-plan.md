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
   BLOCK can't be installed; REVIEW needs an explicit override. An existing skill is archived first,
   or deleted if you choose to install over it, and the install is recorded (version, hash, verdict). **Overnight testing uses a temp install root only.**

A pipeline run chains the stages with a policy: auto-improve on REVIEW (up to N attempts), stop on BLOCK,
queue PASS for install approval.

## Tool recipes

JSON files in `~/.skillcheck/recipes/` (only the app's own config, never from an imported skill), written by hand
or on the Tool recipes page. Fields: `id`, `name`, `role` (`checker` | `maker`), `command` (the program, then its
arguments, as a list), `kind` for checkers (`security` | `quality` | `live`), `output` (`stdout` | `file`),
`parse.format` (`sarif`, `json` with a field mapping, `exit_code`, `lines` with a `pattern`), plus optional
`requires`, `timeout`, `opt_in`, `description`, `homepage`, `install`. Placeholders: `{skill_dir}`, `{skill_md}`,
`{skill_name}`, `{out_file}` for checkers and `{workdir}` for makers; any other brace text is passed through as
written. A recipe can't reuse a built-in id. Commands run as an argv list, never through a shell, and a batch
file (`.cmd`/`.bat`) is never handed cmd.exe syntax (`& | < > ^ % ! "`).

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
7. Packaging (engine bundled as a sidecar binary), polish, morning summary. Until 1.0 (Matt, 2026-12-22): built for this machine only, no installer
   (`scripts/build-app.ps1`); the engine runs from the repo's `.venv`. The installer and bundled engine come with 1.0.

## Progress log

* 2026-12-13 23:xx – Test encoding fix; git init with baseline commit 4b5f264; scanner install started; brief written.
* 23:34 – SkillSpector runs on Windows; every child process starts with CREATE_NO_WINDOW (e6fe8fa).
* 23:41 – Engine service (SQLite store, workspace, jobs, JSON-lines protocol, dev HTTP bridge) and the Tauri +
  Angular shell (457d808).
* 00:16 – Avast holds new `uv` launcher .exe files at start-up: uv tools now run through their env's python, and
  PATH shims cover tools that other tools look up (b1b2c8e). Workflow board, skill pages, Find & import, Tools
  and Settings pages (ed33d1c).
* 00:25 – Make & improve: Claude maker (headless `claude -p`, tools limited to the working copy, no MCP, no user
  plugins, budget cap), briefs that mark checker findings as untrusted data, the check → improve → re-check
  workflow with its outcomes (570a714). Verified with a real run: overall 58 → 100 for $0.08.
* 00:27 – Install approved: PASS installs, REVIEW/INCOMPLETE need an override, BLOCK never; an existing folder
  is moved to backups and put back on uninstall (fd73ca2).
* 00:35 – UI for improve, workflow runs, install and writing new skills; start-up recovery of interrupted work;
  one job per skill at a time (2ba6605).
* 00:39 – Tool recipes: checkers and makers from JSON files (7c03dca). 00:42 – SkillEvaluator's own bandit /
  semgrep / skillspector go through the shims, which fixed a 10-minute hang (b10296b).
* 00:48 – A partial check (one checker) no longer changes the verdict or stage, and its report says so
  (7c67706, 51b907b). Install → backup → uninstall → restore checked in the UI against a scratch install root.
* 00:53 – Angular specs for the activity store (each fails with tonight's bugs put back) and the format helpers
  (05d7e84).
* 01:02 – Versions tab: "What changed" shows each file added, removed or changed against the parent version, with
  line diffs; line-ending-only changes are reported separately instead of as a full rewrite (346b911).
* 01:05–01:25 – Review round 1 (gap and security reviewers); each important finding reproduced by a failing test
  first, then fixed:
  * Batch-file launchers refuse arguments cmd.exe would read as syntax; re-import compares against the last
    import, not the newest version (e7b50c8).
  * The Claude maker loads no user/project settings or hooks and cannot write agent config files; the improver
    sets the skill's own agent config aside while the maker runs (3ed0bca).
  * Copies skip links, junctions and names with cmd syntax (5a19035).
  * Installs over an earlier install form a chain; uninstall undoes one step and reactivates the one it replaced;
    a failed copy rolls back (aa130a5).
  * Unexpected errors finish a step instead of leaving it running (9857559); engine shutdown waits, then ends the
    whole process tree (4aef671); tighter guards on checker text, install names, settings and the dev bridge
    (78bdb21).
  * Recorded, not fixed: `skills.import` claims no skill while it runs; recovery picks the newest checked version
    for the stage; install doesn't re-check the version digest. Rust unit tests compile but did not run (Avast
    holds the test exe).
* 01:30–01:40 – Review round 2: SkillEvaluator could still find a batch shim on PATH for a skill with cmd
  syntax in its names (it now runs with no shims at all), and re-import hashed files the copy skips, so an
  unchanged skill gained a version each time (hash and copy now share one walk); an install no longer removes a
  folder that appeared after its preview (3f35e0b). Round 3: nothing important; a copy guard loosened in round 2
  is back (1de812c). Summary for Matt: `docs/morning-summary-2026-12-14.md`.
* Not verified: the real desktop window. Avast's auto-sandbox virtualizes each newly built unsigned .exe
  (`AvastSvc.log`: "File is succesfully marked for virtualization" for `debug\skillcheck.exe` at 00:55 and the
  tauri build script at 00:52), and the process never starts. `tauri build` and `tauri dev` are untested for the
  same reason; the packaged engine sidecar (PyInstaller) is not built. An Avast exception for the repo's
  `app\src-tauri\target` folder is Matt's decision.
* 01:30–01:50 – Round-1 leftovers fixed: install refuses a version whose files changed since its check and
  verifies the copy (01fe30c); `skills.import` claims the skills it changes (2947c1f). End-to-end re-test in the
  browser against the restarted bridge found two UI bugs: the page stayed on v1 after an improve while the picker
  showed v2, and a re-import only showed after a reload because the store kept the last event only (both fixed in
  b352994). npm-installed Claude (`claude.cmd`) now gets its settings through files, never cmd-syntax arguments,
  and the LLM checker sends its prompt on stdin (62bac77).
* 01:50–02:05 – Review round 4 (fresh reviewer) on those fixes: concurrent imports raced on the GitHub cache, an
  import refused when any of its skills was busy, the install panel heading and button could name different
  versions, and stale replies could overwrite newer ones. Imports now run one at a time and claim only the skills
  whose source changed; a failed copy leaves no half-made skill or version folder (d8f57bb); the install offer
  belongs to the version shown and late replies are dropped (06f4dc3).
* 02:05 – Closing the app now ends scanners started with `run()`, which never saw a job's cancel and outlived a
  cleanly exiting engine: the runner tracks its children and `serve` stops them all on exit (3e9e959).
* 02:05–02:15 – Review round 5 (fresh reviewer) on round-4 fixes and the shutdown change. Important: a failed hash
  or database write after a version's copy left a v<n> folder with no row, blocking every later version of that
  skill; clean-up now covers copy, hash and record, and new or maker-written skills that fail take their folder
  with them (4129630). Also fixed: git and gh calls in GitHub import and the reputation check now go through the
  runner, so shutdown reaches them (an AST test forbids direct subprocess calls elsewhere); run() kills its child on
  any failure; a stopped clone no longer leaves a broken folder in the download cache (b0accf1). Recorded, not
  fixed (nits): a child started after shutdown's snapshot, serial kills at shutdown, a hidden install offer that
  reappears (the server re-checks it), a remove racing an import.
* 02:15–02:25 – Review round 6 (round 2 of this set): Windows skips read-only files in
  `shutil.rmtree(ignore_errors=True)` without a word, so the stopped-clone clean-up did nothing for git's pack
  files, and a failed install's rollback nested the user's own folder inside its leftover copy (reproduced). One
  `runner.remove_tree` now clears the flag and reports whether the folder is gone; installs, clones and the improve
  step stop with a clear error when it is not; an AST test forbids rmtree elsewhere (90f13cb). A test fake had made
  a stray `HEAD` folder in the repo while the fix was missing; removed, and the fake narrowed (02a24c7).
* 02:25–02:35 – Review round 7 (round 3 of this set, the last allowed): on Linux and macOS `remove_tree`'s retry
  could raise TypeError for os.open/os.close failures; it now retries only file and folder deletes and leaves
  links' flags alone (50f40da). Checked by tests only; no fourth review round. The engine test client now removes
  the temp home it makes.
* 02:29 – Re-test on the restarted bridge (current code): a refreshed GitHub import of writing-changelogs cleared
  the old download, cloned through the runner and imported 1 skill; a full check finished and moved it to
  approved; no errors in the engine log.
* 02:31–02:40 – Improve ($0.04, v2 PASS on re-check), install to the scratch root and uninstall re-run on the final
  code through the bridge. New end-to-end test: closing a real engine's stdin ends a running stand-in scanner
  (fails without the shutdown step, fdf1800). Loop stopped: what remains waits on Matt (Avast exception,
  PyInstaller).
* 2026-12-14 09:00 – Avast exception added by Matt for `app\src-tauri\target`; `tauri dev` now opens the desktop
  window (Verified). Matt's first request from using it: say which skills come from a plugin and which are global
  or project-only, and bring in everything Claude Code can load.
* 2026-12-14 – New import source `claude-code` (`skillcheck/claude_code.py`): the personal folder (own folders,
  skill-pack links with their repo from `~/.agents/.skill-lock.json`, Claude.ai-synced skills, links into
  projects), enabled plugins (default `skills/`, manifest `skills` list or string, root SKILL.md; user and
  project scope), Claude.ai-synced plugins (`~/.claude/plugins/synced`, on unless `<name>@synced` is false), and
  each project Claude Code has opened (`~/.claude.json`, less home and session worktrees). Each skill's origin
  records `applies` (global | project) and `via`; the board shows both as labels with "Applies" and "From"
  filters, and its bulk buttons act only on what the filters show. Existing rows keep their identity (personal
  skills are keyed by the folder path, as before) and get their labels on re-import. Install refuses plugin and
  project skills with the reason. An import now skips a skill it can't read or that is over 2000 files / 100 MB
  and names it, instead of failing all of them. Real import: 328 imported (78 kept, 250 new, no duplicate
  versions), 3 skipped as too large (shepherd and pluralsight-skill are whole repositories; heygen-talking-head
  holds 1.3 GB of rendered video); 331 found. Second counts: personal 92 (shell listing), Claude.ai-synced plugins
  21 (28 on disk less design's 7), project skills 157 (a separate per-project listing: 170 less 13 linked from the
  personal folder). The 61 other plugin skills were not counted a second way.
  Checks now wait for a slot: at most 2 run at once (each runs up to `workers` checkers), so "Check N waiting"
  on a large board no longer starts one scanner run per skill; a check cancelled while waiting ends cancelled.
  Install also refuses Claude.ai-synced skills (a copy would load beside the synced one).
  Open: `design@synced` is off in settings.json, yet this desktop session loads its 7 skills, so the scan
  (which follows the setting) leaves out skills the desktop app loads; `test_close_ends_scanners` failed once
  in a slow full run (126 s) and passed three times after.
* 2026-12-14 – Usage history. Matt wants to retire some global skills or move them into projects, and to see when
  each was last used and how often. The engine now reads Claude Code's session logs (`~/.claude/projects`, main
  and helper-agent logs) for skill runs: Claude's Skill tool calls and typed slash commands
  (`skillcheck/session_logs.py`, `service/usage.py`). Runs are stored as logged, so history survives Claude Code
  deleting old logs and follows a skill that is later moved; each log is read only past where the last read
  stopped, at background CPU and disk priority. A run is credited to one skill by Claude Code's own rules:
  `plugin:name` to that plugin, `anthropic-skills:name` to the Claude.ai skill, a bare name to the personal
  skill first (Claude Code's documented order), else the project skill of the folder it ran in (worktrees count
  for their project); a name that fits several skills is counted as ambiguous, never guessed. The board shows
  "N runs · last run … · N in 30 days" on each card, a usage filter, and a note with the history's start; the skill
  page shows the counts, how it was started and per-project use. Matt chose (2026-12-14) that a move into a project
  will offer both copying and linking.
  Real run: 5,920 logs (13 GB) read in 159 s, again in 0.7 s; 799 runs since 2026-09-18, 451 credited to a
  skill, 346 to built-in commands or skills not imported (simplify 115, loop 67, clear 60, compact 58, …),
  2 ambiguous (pluralsight-skill). 41 of 328 skills ran at least once; 287 have no run found. Controls: the
  2026-11-12 `humanizer` call and `/ps-outline` command, both from a github-copilot-governence worktree, land on
  the personal skill, as Claude Code's order says. Because the oldest log is 87 days old, "not used in 90 days"
  equals "no runs found" for now.
  Fix in the same slice: a run of a skill Claude Code loads but the board lacks (pluralsight-skill, skipped as too
  large, is a personal link) fell through to a same-named project copy. Each scan now saves the list of skills
  Claude Code loads, and such runs count as "not on the board". After the fix: 450 credited, 3 not on the board,
  346 built in or no longer installed, 0 ambiguous; 40 skills have runs. `code-review` (290 runs, all chosen by
  Claude) is the personal skill from mattpocock/skills, installed 2026-07-12 and reinstalled 2026-11-20, so every
  run since 2026-09-29 is that skill (High).
  Open, for retire and move: credit is decided with today's layout for every past run. A move is right (history
  follows the skill), but a retire is not: a retired personal skill would keep the runs Claude Code now gives to
  a same-named project copy, or, if dropped, hand its past to that copy. Retire and move must record when they
  happened, so runs before go to the old place and runs after to the new.
* 2026-12-14 – Retire and move. A global skill can be retired (taken out of Claude Code's skills folder) or moved
  into one project, from its page, with a preview of every file step before anything changes and an Undo after
  (`skillcheck/reorg_ops.py`, `service/reorg.py`, `features/skill/reorg-panel.ts`). Retiring your own folder moves
  it to skillcheck's archive; retiring a link (a skills-installer pack skill or a link into a project) removes only
  the link. A move copies by default, as Matt chose: the project gets its own copy and the global entry is retired.
  Link is offered too, with the warning that OneDrive doesn't sync links, so the skill then works on this PC only;
  your own folder moved by link goes to `~/.claude/skill-library`, outside OneDrive, and the project links to it.
  Pack skills are changed only in `~/.claude/skills`; `~/.agents/skills` and the installer's lock are never
  touched, because 12 other tools read them. Every step that fails rolls back the ones already done. Refused, with
  the reason shown: plugin skills (a plugin is on or off as a whole), Claude.ai skills, project skills, a skill
  skillcheck installed (uninstall it first), and a destination that already exists (never overwritten). Each
  change is recorded with when it happened; usage credit now follows that record, so runs before a retire or move
  go to the old place and runs after to the new (closes the open point above). A retired skill whose global entry
  reappears (installer 1.8.1 re-creates pack links on update) is flagged "Back in skills folder".
  Checks: 13 new engine tests (retire own/pack/link, move by copy and link, rollback, refusals, usage over time);
  full Python suite 177 OK; Angular 37 tests pass, build clean. Click-through on a fake home only (never Matt's
  real one): retire, undo, move into a project by copy, re-import (no duplicate row), plugin refusal shown. Fixed
  in that pass: the preview named a placeholder archive subfolder, and long paths ran outside the panel, which now
  sits below the page header at full width.
  Review fix, same day: an import overwrote a retired skill whose link the installer had put back, re-labelling
  it Global while the record and usage still said retired, and leaving it stuck (Retire refused "already retired",
  Undo refused because the link existed). Now an import leaves a retired row alone (listed as skipped, with the
  reason), a returned skill can be retired again, and Undo accepts the same link already back without touching
  it. Usage history also keeps the time an undone change was in effect, instead of erasing it. 4 tests written
  first and seen failing; full suite 181 OK. Open: the app has no component tests (all 8 specs test plain
  functions), so the panel itself is covered only by the click-through.
- 2026-12-14 (afternoon): **switches replace retire; Plugins page; same-name copies.** Matt chose Claude Code's
  own settings switch over moving folders. A global or project skill is turned off (and back on) with
  `skillOverrides`, everywhere (`~/.claude/settings.json`) or in one project (`<project>/.claude/settings.local.json`,
  kept out of git through `.git/info/exclude` when nothing ignores it yet); plugins with `claude plugin
  enable|disable --scope user|local` (`skillcheck/switches.py`, `service/skill_switch.py`, `service/plugin_switch.py`,
  `service/switch_log.py`, `service/switch_api.py`). Every write is checked against the value seen, backed up,
  written through a temp file and read back; every change is logged with Undo, and changes made outside
  skillcheck are logged as "seen", so usage credit follows the switches over time. Verified against Claude Code
  in a scratch folder: the switch goes by name across scopes (an "off" from a higher source hid the project's own
  copy; the control skill in the same run stayed), and a local "on" beats a shared "off". Because it goes by
  name, no setting lets a project's copy run while a global copy with that name exists, so, as Matt chose, a
  global skill that also has a project copy can be **set aside** (own folder to the archive, pack link removed,
  Undo puts it back); an installer that re-links it is flagged "Back in skills folder" and an import leaves the
  row alone. Retire is gone (Matt's database had no retired skills). App: a Turn off/on panel and a Same-name
  section on the skill page, "Set the global copy aside…" beside "Move to a project…", a Plugins page (on/off
  everywhere or per project, where it differs, its skills, Undo, and for synced plugins the warning that the
  desktop app may load them anyway: it loaded design@synced while the settings had it off), and on the board an
  "Off" tag and a switch filter (switchable, off, off in some projects, in more than one place).
  Checks: Python 196 OK; Angular 41 tests pass, build clean. Click-through on a fake home with a stand-in for the
  `claude` command: off in one project, Undo, set aside, Undo, synced plugin off everywhere, Undo; Matt's real
  settings untouched. Fixed in that pass: a plugin whose skill sits at its root listed the version folder as the
  skill's name. Review fixes, same day (tests first): a set-aside pack skill whose link the installer put back was
  still treated as not loaded (same-name roles, its switch, the copies a switch covers); and settings files saved
  with a UTF-8 byte-order mark (openclaw's) were refused as invalid JSON. Read-only pass on Matt's real data (temp
  copy of the database): 328 skills, 74 can move, 14 can be set aside (13 are global links into a project, the
  ps-* skills, plus humanizer), 49 plugins listed in 0.2 s. Open: usage still credits nothing to a set-aside copy
  while its link is back (no record of when it came back); "on in one project while off everywhere" is not
  offered; the app still has no component tests. Python 198 OK.
- 2026-12-14 (evening): **Plugins page redone.** Matt asked for a complete visual redo with much more about each
  plugin. The engine now reads each plugin's own files (`skillcheck/plugin_details.py`, added to `plugins.list`):
  name, description, version, author, license, links, keywords, category, where it came from (its marketplace
  repo, or the Claude.ai catalog for a synced plugin), install and update dates, its folder, and everything it adds:
  skills, commands and agents with their descriptions, hooks by event, a Claude app mod, tool (MCP) servers and the
  command each runs, and the settings it asks for; plus an estimate of the context its descriptions take each
  session (characters / 4). 50 real plugins described in 0.18 s. The page is now a list and a detail pane: search
  (names, skills, keywords), Show (on, off, differs by project, unused 90 days, runs hooks), Sort (name, most used,
  least used, recently updated, most context), arrow keys to move; the header totals the context of the plugins
  that are on. The detail pane (`plugin-detail.ts`) has the switch (unchanged: preview, confirm, Undo), runs and
  last run of its skills, a skills table (what each does, how to call it, runs in 30 days, last run, check
  verdict, link to the skill), what else it adds, settings, and switch history. Hook matchers are said as tool
  names ("Bash, Read and 2 more patterns"; the raw pattern on hover). Checks: Python 202 OK; Angular 47 tests
  pass; build clean; design detector found nothing (it ran without its HTML parser, so that is a partial check).
  Read-only look on Matt's real plugins (database copy; nothing switched): fixed there a description that fell
  out of the table, an empty Skills section on plugins with none, raw hook regexes overflowing into the next
  column, and the detail pane running wider than the window below 860 px. Open: tool servers' own tool lists are
  not counted in the context estimate.
  Same evening, click-through on a fake home with a stand-in for `claude`: p1 off in proj-a only, Confirm (panel
  closes, p1 stays selected, "On everywhere except proj-a", "differs" in the list, a history row with Undo), Undo
  (back on everywhere, row marked undone). Open: the Website and Source code links use target="_blank" like the
  Tools page; the desktop shell has no opener plugin, so they may do nothing there (not checked in the shell).
* 2026-12-14 – Web links and install scope on the Plugins page. Links to the web (a plugin's Website and Source
  code, a tool's Docs) now open in the system browser from the desktop app, through Tauri's opener plugin; in a
  plain browser they open a new tab as before. One `scExternal` directive covers every such link and passes on
  only http and https addresses. The shell's permissions grant only opening web, mail and phone links
  (`opener:allow-open-url`, `opener:allow-default-urls`), not showing files in Explorer. Each plugin now says
  where it is installed: every project (user scope), one project through its shared settings (project scope),
  one project on this computer only (local scope), or synced from the Claude.ai account. The list tags every
  plugin that is not installed for every project; the detail pane always shows the tag and an "Installed for"
  line. The detail header now stacks when the pane itself is narrow, not only when the window is. Checks:
  Python 203 OK; Angular 52 tests pass; build clean; `cargo check` clean. Fake home with all four scopes looked
  right at 800 and 1400 px. Desktop app on Matt's real data (nothing switched): epic-infographics shows
  "matthewkruczek-ai · shared", and its Website link opened the plugin's GitHub page in Chrome while the app
  stayed put. Open: a plugin installed both for every project and for one project would appear twice under one
  id; none is installed that way today.
* 2026-12-15 – Tool servers page (plan: impeccable's layout in the app's own look). The engine reads every tool
  (MCP) server Claude Code knows: user, local, project `.mcp.json` and plugin servers, which copy wins in each
  project (local > project > user > plugin), and whether each is on, off, waiting for approval or rejected there.
  It never runs `claude mcp list`, which starts every server. Env and header values never leave the engine. Risk
  notes: a key written in the command line or URL, a failed last test and a waiting approval reach the top box;
  unpinned packages and plain http stay on the row. Switches (on/off per project or everywhere; approve/reject a
  project's server) go through preview, confirm and Undo. One switch writes each file once, even across 77
  projects, and one Undo reverses it. Settings rewrites and backups keep the original file's privacy (fcd820a).
  Test connection starts a server once (hidden window, 10 s), lists its tools and estimates what it adds at
  session start; an unapproved project server asks first and shows the exact command. Remote probes never follow
  a redirect, so a sign-in header can't go elsewhere (fa81d6e). Commits 6d100cc, b5395e5, ea33b0e, 1de072c,
  7eec93a and the polish below. Real data, read-only: 44 servers, 79 projects, listed in 0.55 s; 0 of 6 secret
  values in the output; ~/.claude.json byte-identical afterwards. Click-through on a fake home with a real stdio
  test server: test (2 tools, ~18 tokens at start), turn off everywhere then Undo, approve a waiting server then
  Undo (the fake project's settings.local.json gained and lost the name), dialogs open on Cancel and hand focus
  back. Fixed from the click-through: names broke mid-word in a narrow table (a narrow pane now folds "where it's
  defined", notes and cost under the name); job titles read "Off echo-works everywhere" (now "Turn off ...");
  a double-click on Test could start two tests (now one, checked against the engine's job list); an
  informational note was in warning orange. Checks: Python 284 OK (7 skipped); Angular 94 tests pass; build
  clean (servers page 44 kB). At 1280 and 900 px, light and dark: no page or sideways scroll, no text under
  12 px, no text under 4.5:1. Later the same day: the longest real name (42 characters,
  `plugin:desktop-commander:desktop-commander`) pushed the 5-column table 1 px past its pane at 1280, which
  fixture names hid. Names now break after each colon, and all five columns show only when the pane is over
  600 px. With that name: no overflow at 900, 1024, 1050, 1100, 1280 or 1350 px. Open: the app-wide primary button in dark theme is about 3.4:1 and `.tag` is 11 px
  (both older than this page); claude.ai connectors are not listed.
* 2026-12-15 (midday) – MCP servers page: one row per server, with explanations. Matt found the page
  confusing and didn't know what the columns meant. The page and every message now say "MCP servers" (d36d055).
  The table had one row per copy, so `github` showed four times; it now has one row per server name, with the
  copies listed in the right pane ("Yours, for every project", "Just for alpha, on this PC", "Shared in beta's
  .mcp.json", "From the x plugin"), each with its own status and switches. Columns: Server, Runs in (projects
  where any copy starts, so a project's own copy winning over yours still counts), Needs you (approvals waiting,
  problems, notes to review) and Context at start. Each heading has an (i) that opens a plain explanation, on the
  native popover so it sits above the scrolling panes and closes on Esc; when a column folds under the name in a
  narrow pane, its (i) moves into the Server heading. Waiting approvals left the Needs attention box (they have
  their own column now), so the box shows only real problems and is hidden when there are none. The heading
  counts servers, not copies. Found on real data: drive-root projects (C:\, D:\, E:\) had a blank name, so
  the context picker opened blank; the engine now names them by their path (`project_label`, one helper for all
  four places). Checks: Python 286 OK (7 skipped); Angular 118 tests pass; build clean (servers page 53 kB).
  Real data, read-only: 44 copies show as 33 rows. At 1600 px, light and dark, with a bubble open: 199 texts, none
  under 12 px, none under 4.5:1 (lowest 4.9 light, 4.64 dark). The Context bubble in the last column stays on
  screen. At 1280 and 1024 the folded headings read "Server (i) · Needs you (i)" and "· Context (i)". Open: the
  browser dev bridge sometimes cuts off the 211 kB server list mid-reply (connection reset, also from a Python
  client once); the desktop app talks to the engine over stdio and doesn't use it. Cause not found yet.
* 2026-12-15 (afternoon) – Which copy a project uses, measured. Matt asked why context7 showed three copies.
  skillcheck assumed a project's .mcp.json copy replaces your own even before it is approved, so it counted
  context7 as running in 77 of 79 projects. Claude Code 2.1.329 against a throwaway home (`claude mcp get` and
  `claude mcp list`, nothing real touched) showed otherwise: while the project's copy waits for approval, or after a
  reject, the project uses your copy; only an approved one takes over. The engine now lets a project copy compete
  only once approved (three tests copy the measurement). Real data, read-only: context7, github, microsoft-learn
  and playwright now run in 79 of 79 (were 77, 76, 78, 78). The Needs you column keeps "Approve or reject" (warning
  colour) for projects where nothing runs until Matt decides, and says "Your copy runs in …; it has its own
  waiting" in plain grey where his copy covers it. Also finished the drive-root name fix from this morning: it had
  covered 4 places; 17 more in the skill, plugin and MCP switches and project lists named projects with
  `Path.name` (three spellings, found by searching, not by the compiler), now all use `claude_code.project_label`.
  Checks: Python 289 OK (7 skipped); Angular 119 pass; build clean (servers page 54 kB).
* 2026-12-15 (late afternoon) – Two views of MCP servers: By server and By project. Matt said the "Context at
  start in [project]" line never changed. Cause, measured on his real data (read-only): his only saved test was of
  src's waiting .mcp.json copy of context7, which runs in no project, and the cost line counts only copies that
  run, so 0 of 79 projects had a number (with the same result moved to his own copy, 79 of 79 did). The detail
  pane had opened on the most urgent copy, the waiting one, which steered him to test it. Now: a server opens on
  the copy that runs in the most projects; a server's Context shows only running copies' tests (any tested copy if
  none runs yet); and the picker is gone. In its place, a By server / By project switch above the list. By project
  lists each project once with how many servers start there, what needs you (approvals, or project copies
  waiting while yours runs) and the context total with "m of n measured". Choosing a project lists its servers
  with switches and Test connection for that project only; every switch there is scoped to the project path, never
  everywhere (a test fails if that changes; checked by changing it and watching two tests fail). The server
  detail's "By project" section is now "This copy in each project", so the two don't share a name. Checks: Angular
  132 pass; build clean (servers page 66 kB). Real data, read-only, at 1280 and 1024, light and dark: no text under
  12 px, none under 4.5:1 (lowest 4.9 light, 4.64 dark), no sideways scroll; the (i) bubbles open.
* 2026-12-15 (evening) – A third view, By status. Matt asked for the idea we had set aside: servers under
  plain headings. It keeps one row per server and puts each under Needs you (a project runs none of it until he
  approves or rejects, or a copy has a problem or a failed test), Running (starts in at least one project) or Not
  running (off, rejected, or its plugin is off). Needs you wins over Running, so a server waiting in one project
  while it runs in others sits under Needs you; optional approvals beside his own copy and review notes don't
  count. Empty headings are left out; arrow keys follow the order shown; a server search is kept when moving
  between By server and By status. Checks: Angular 140 pass; build clean (servers page 68 kB). Real data,
  read-only: Needs you 2, Running 20, Not running 11 (all 33); at 1280 light and 1024 dark no text under 12 px,
  none under 4.5:1, no sideways scroll.
* 2026-12-15 (night) – What each MCP server does. Matt asked for a description per server and chose every source
  plus a Claude summary. New `mcp_about`: it looks through `cmd /c` and a node launcher's `--` to the real command,
  reads the package.json of the script a node or bun server runs (only one npm installed, or one whose main or bin
  is that script, so a folder of launchers never describes what it starts), names the npm package an npx command
  fetches, and reads a plugin's description (labelled as the plugin's when it brings several servers). npm is asked
  in the background, never while listing, with the package name only, cached a week (a day after a failure), never
  in offline mode. A connection test now keeps the server's own instructions, and with Use LLM analysis on asks
  Claude (the same locked-down call as the LLM checks: no tools, no settings, prompt on stdin) for one sentence from
  the server's name, instructions and tools, never its command, arguments or env; only the first plain line is kept.
  Descriptions are per copy, never borrowed between copies (they run different programs). Rows show the best one
  under the name, the detail pane lists all with where each came from, By project shows the running copy's. The Use
  LLM analysis setting now says it covers this. Real data, read-only: 23 of 33 rows get a description without a test
  (8 npm, 4 local packages, 11 plugins, 9 of those the design plugin's shared text); 10 need a test (github,
  microsoft-learn, readwise, Tool Manager, comfy-mcp, donsetch, blender-agent-studio, three apify launchers).
  Checks: Python 314 OK (7 skipped); Angular 153 pass; build clean (servers page 71 kB); light 1280 and dark 1024,
  By server and By project: no text under 12 px, none under 4.5:1. Not run: a real Claude summary end to end (the
  Claude step is tested with a stand-in; a live run was blocked by this session's permission check).

- **2026-12-15, late night: project names say which folder.** A row read "Shared in src's .mcp.json", and "src" didn't
  say which project. Project names now add their parent folder when the folder's own name is vague (src, app, temp,
  …: `claude_code.VAGUE_FOLDERS`), and two projects with the same folder name each show their parent
  (Code Repos\openclaw, openclaw\openclaw). The engine names projects in one place (`project_label`,
  `project_labels`) and sends the names with the server list, the project pickers, plugin and skill on/off lists and
  skill usage, so the pages no longer cut paths themselves. Real data, read-only: 4 of 79 names change
  (ApplicationTemplate\src, C:\temp, the two openclaw folders). Also found: microsoft-learn's failed test was
  Avast's HTTPS scanning cutting the reply after 14 bytes over HTTP/1.1 (Claude Code failed too); an Avast exception
  for learn.microsoft.com fixed both, no code change. Checks: Python 326 OK (7 skipped); Angular 153 pass; build clean.

- **2026-12-15, night: a Skills page replaces Installed.** The Installed page listed the folders in
  ~/.claude/skills: 75 of its 77 rows were already on the board, 2 weren't skills (.trash, synced), and 61 were links
  skillcheck's own tidy-up made, though the page called them "not installed by skillcheck". Matt chose a Skills page
  like the Plugins and MCP servers pages. A new read-only engine call, `skills.inventory`
  (skillcheck/service/skill_inventory.py), lists every skill Claude Code loads (`claude_code.find_skills`), joined
  with its board copy by origin_ref (check, runs in 30 days), its on/off (the skill switch, or its plugin's on/off
  via the new `PluginSwitch.state`), its context cost estimate ((name + description) / 4, as plugin_details) and any
  skillcheck install, so Uninstall moved here. The page groups skills by where they come from (yours, projects
  with one heading each, plugins, Claude.ai), says what isn't on the board yet with one Import button, and opens a
  detail pane with the switch, runs and last check. `/installed` redirects to `/skills`; the unused `installs.list`
  call went. Real data, read-only copy: 344 skills, 16 not on the board, none switched off anywhere (243 with a
  switch all on, the 82 plugin skills' plugins all on). Browser checks on that copy, light and dark, 1024 and 1280:
  no overflow, no text under 12 px, contrast at least 4.9. Fixed on the way: the Your skills heading used a
  fill-text colour (white on light) and a long path in one description widened the table by 1 px. Checks: Python
  332 OK (7 skipped); Angular 181 pass; build clean.

- **2026-12-15, night: big replies over the dev bridge get cut; Avast, not skillcheck.** Replies over about 255 KB
  through the developer HTTP bridge (devhttp.py, used for browser checks only) were reset part-way, about 6 in 10
  times. A bare socket server with no skillcheck code failed the same way, with curl and Python clients alike. With
  Avast's Web Shield paused: 40 of 40 whole (311 KB bridge and bare replies, 1 MB bare transfers). A URL exception
  for http://127.0.0.1/* did not help (still about 5 in 10 cut, as for "localhost"), as an Avast community thread
  from 2026-11-30 also reports. No code change: the desktop app talks to the engine over stdin/stdout, which Web
  Shield doesn't see. Matt chose to have the bridge
  compress its replies instead (gzip, for any client that accepts it; browsers always do): the skills inventory
  goes from 311 KB to 49 KB. With Web Shield on: compressed 20 of 20 whole and valid against 5 of 10 cut plain;
  the Skills page in the browser 10 of 10. A reply that compresses past about 255 KB would still be cut.

- **2026-12-16: the tool manager's sections, wave 1 of 8: a grouped sidebar.** Matt sent Claude Code Tool Manager's
  sidebar (the repo reviewed on 2026-12-14) and asked for its functionality. Plan, approved: Overview, Projects,
  Agents, Commands, Hooks, Memory & rules, Permissions, Profiles and a Usage area (sessions, activity, project
  comparison, cost at API prices), built in eight waves on skillcheck's own rules (live files, guarded writes, Undo).
  Left out by Matt's choice: Containers (Docker) and Status Line. Wave 1: the sidebar is in named groups (Core,
  Claude Code, Checking) that open and close, folds to icons (names kept for screen readers and as tooltips), and
  remembers both between runs; a closed group still shows the page you're on. The guarded Markdown writer moved to
  wave 3, with the first page that edits such files. Checks: Angular 187 pass; build clean; browser light 1280 and
  dark 1024, open and folded: no overflow, no text under 12 px, contrast at least 4.5.

- **2026-12-16: wave 2 of 8: Overview and Projects.** Projects: every project Claude Code has opened, found from its
  own records (`~/.claude.json`, folders that still exist; home and worktrees left out), each with its own skills,
  the skills and plugins switched differently there, the MCP servers that start there, its CLAUDE.md and settings
  files, and when Claude Code last used it (newest session log; Claude Code deletes old logs, so 53 of 79 projects
  read "No session logs kept", not "never used"). Skill switches match the name in a skill's own file, not its
  folder; a plugin's skills show under the plugin. Engine `projects.list` (service/projects.py, 9 tests on FakeHome).
  Overview is now the home page: one card each for Skills, the Workflow board, Plugins, MCP servers and Projects,
  each with its count and what wants a look, read independently (one area failing leaves the others), the whole
  card a link to its page. The test setup now gives jsdom a no-op scrollIntoView; before, the Skills and MCP
  servers page tests passed but the run exited 1 on two unhandled errors. Checks: Python suite OK; Angular 25
  files pass, exit 0; build clean; browser on the real-data copy, light 1280 and dark 1024, both pages: no
  overflow, no text under 12 px, contrast at least 5.5.

- **2026-12-16: wave 3 of 8: Agents and Commands.** Two pages (one component, the route says which) list every
  subagent and custom command Claude Code can load: yours (~/.claude/agents, ~/.claude/commands, subfolders
  included), each project's, and each plugin's, named as Claude Code names them (an agent by the `name` in its
  file; a command by its path, frontend/component.md → /frontend:component; a plugin's under the plugin's name).
  Rules from code.claude.com/docs (sub-agents, skills, plugins reference), read through a summary on 2026-12-16;
  the personal commands folder isn't in the docs, but this computer's Claude Code loads it (its skill list shows
  /audit, /e2e, /refresh, /update-docs). Each row says whether it loads: an agent file without a name doesn't
  (Claude Code takes it for notes), a project's agent replaces yours with its name there, a skill replaces a
  command with its name. Your files and your projects' can be edited and set aside; a plugin's are only shown.
  Writes go through a new guarded text writer (skillcheck/text_files.py: version check, structure check, a copy
  of the replaced bytes, temp file and replace, read back; keeps line endings and BOM; writes through links;
  refuses non-UTF-8 files) and are logged in a new file_changes table, so each can be undone; Undo never
  overwrites a later edit. An agent edit that drops its name or description, or leaves the --- block open, isn't
  saved. Set aside moves the file into ~/.skillcheck/aside; nothing is deleted. The Plugins page's lists of a
  plugin's commands and agents now use the same scanner (before, it missed subfolders and named commands by
  their frontmatter; none of the 34 installed plugins has such subfolders, so today's counts were right).
  Overview gained Agents and Commands cards. Real data (read only): agents 71 files (5 yours, 34 in 8 projects,
  32 from plugins; 1 without a name; 4 of yours replaced in some projects), commands 78 (4, 27, 47). Checks:
  Python 360 OK; Angular 27 files, 286 tests; build clean; browser light 1280 (Agents) and dark 1024
  (Commands): no overflow, no text under 12 px, contrast at least 4.9; editor opened on a real file and
  cancelled, nothing saved to real files (saves are tested on a fake home only).

- **2026-12-16: wave 4 of 8: Hooks.** A Hooks page lists every hook Claude Code runs, read live: yours
  (~/.claude/settings.json), each project's shared and local settings, managed settings, and each plugin's
  (hooks/hooks.json or the manifest's "hooks"); each settings file is read once even when home is also a
  project. Rules from code.claude.com/docs (hooks reference, settings), read through a summary on 2026-12-16:
  all sources run and none overrides another; disableAllHooks switches them off (not managed ones); there is no
  switch for one hook. So "Turn off" takes the hook out of its settings file and skillcheck keeps it
  (hooks_aside table) to put back into the group with the same matcher. Each hook shows when it runs in plain
  words, what it is limited to, its command or prompt, time limit and file, plus notes from a new
  skillcheck/hook_risks.py: a key written in the command (masked, and the hook isn't edited here), a script that
  isn't there (Git Bash /c/ paths and ${CLAUDE_PLUGIN_ROOT}, ${CLAUDE_PROJECT_DIR}, ~ and $HOME are followed;
  a relative path is read from the project folder, and outside a project isn't checked), code downloaded and
  run, recursive deletes, and a before/after-tool hook that runs at every tool ("", "*" or ".*"). Yours and your
  projects' command and prompt hooks can be edited (text and time limit); every change goes through the
  guarded settings writer, names the hook's version so a hand edit in between is never overwritten, and can be
  undone. Changes and the list never send raw settings back to the page; the generic switch.undo refuses a hook
  change for the same reason. Found on the way: undo in the switch log took two changes made in the same second
  as if the earlier were later (times are whole seconds); it now breaks ties by write order (test added). The
  other two undo logs already did. Overview gained a Hooks card. Real data (read only): 113 hooks over 14
  events (35 yours, 32 in projects, 46 from 13 plugins; 112 commands, 1 prompt); 3 worth a look (every tool),
  no problems; 9 from plugins that are off. Checks: Python suite OK; Angular 29 files, 333 tests; build clean;
  browser light 1280 and dark 1024: no overflow, no text under 12 px, contrast at least 4.9; the editor was
  opened on a real hook and cancelled, nothing saved to real files.

- **2026-12-16: wave 5 of 8: Memory & rules.** A Memory & rules page lists every instruction file Claude Code
  reads into a session, read live: your organization's CLAUDE.md (C:\Program Files\ClaudeCode), yours
  (~/.claude/CLAUDE.md), your rules (~/.claude/rules, subfolders included, hidden folders skipped), each
  project's CLAUDE.md, .claude/CLAUDE.md, CLAUDE.local.md and .claude/rules, and Claude's own notes (auto memory,
  ~/.claude/projects/<project>/memory/MEMORY.md). Rules from code.claude.com/docs/en/memory, read through a
  summary on 2026-12-16: nothing overrides, all are joined; a rule with `paths` (a list or one comma-separated
  line) loads only when Claude works with matching files, one without loads every session; of auto memory the
  first 200 lines or 25 KB load, other notes on demand; `@path` imports resolve from the importing file, are
  skipped inside code, and with backslashes aren't loaded on Windows; files over 4 MiB are skipped;
  `claudeMdExcludes` and `autoMemoryEnabled: false` stop files loading. Each row says when it loads; the detail
  shows the rule's patterns, size (lines, tokens of what loads), imports (missing ones flagged), and a note when a
  CLAUDE.md is over the 200 lines the docs suggest. Yours and your projects' files can be edited and set aside
  (same guarded text writer and file_changes log as Agents and Commands); an edit that leaves a rule's --- block
  open isn't saved. Your organization's file is only shown. Found on the way: an inline code span that wraps a
  line hid an @ from the import check (a false "missing import" in one real CLAUDE.md); fixed with a test.
  Overview gained a Memory & rules card. Real data (read only): 125 files (1 CLAUDE.md and 11 rules of yours,
  3 with paths; 33 project CLAUDE.md, 3 local, 40 project rules; Claude's notes in 37 projects, one over 200
  lines); no problems; nothing excluded. 22 of the 59 auto-memory files sit in folders that match no project Claude Code lists
  and aren't shown. Checks: Python suite OK; Angular 31 files, 368 tests; build clean; browser light 1280 and
  dark 1024: no overflow, no text under 12 px, contrast at least 4.9; the editor was opened on a real rule and
  cancelled, nothing saved to real files.

- **2026-12-16, midday: Permissions page (wave 6 of the Tool Manager features).** Every settings file with a
  permissions section (your organization's, yours, each project's shared and local file), read live. Rules from
  code.claude.com/docs/en/permissions, read through a summary on 2026-12-16: all files' lists apply together;
  deny beats ask and ask beats allow wherever each is written; `mcp__server__*` is valid but other `*` allow
  globs are skipped; an `mcp__` rule with brackets is skipped; `Agent(model:…)` works only in ask and deny;
  `auto` and `bypassPermissions` modes don't take effect from a project's file. Each rule gets notes: any
  command / any edit / any website without asking, commands that delete, force-push or run fetched code, a key
  written in the rule (masked), a rule Claude Code skips, a duplicate, and an allow that a deny (or ask) at the
  same place repeats, so it never applies. The list sends counts and only the noted rules (15 KB on real data);
  one file's full lists come on request, the first 100 of each shown until "Show all" (the full reply was
  858 KB, over the size Avast lets through on loopback). Rules can be added to and removed from your file and
  your projects' through the guarded settings writer; each change can be undone here; the generic switch Undo
  refuses these, so raw values never reach the page. Adding refuses a rule Claude Code would skip. Settings-file
  listing moved to `service/settings_files.py`, shared with the Hooks page. Found on the way: the rule reader
  called `mcp__github__*` "not a rule" (8 real false alarms); fixed with a test first. Overview gained a
  Permissions card, and tile counts now show thousands commas. Real data (read only): 34 files, 1,111 allow,
  42 ask, 5,915 deny rules; 2 `*` allow rules that do nothing, 3 allows a deny repeats, 2 risky commands.
  Checks: Python 400 tests OK; Angular 33 files, 408 tests; build clean; browser light 1280 and dark 1024: no
  overflow, no text under 12 px, contrast at least 4.9 once colours settle; showing all 1,246 rules of the
  biggest file works. Nothing was added or removed in real files.
  Fixed after review: adding a rule to a list that exists but is empty (`"ask": []`) was refused as "changed
  outside skillcheck", because the empty list was sent as no list; 3 of the 34 real files have one. Test first,
  then the fix; Undo puts the empty list back. Contrast re-measured over the whole page after colours settled:
  light 1280 lowest 4.90 (282 texts), dark 1024 lowest 5.14 (211 texts).

- **2026-12-16, afternoon: Profiles page (wave 7).** A profile is a name, a place (everywhere or one project) and
  the on/off state it wants for chosen skills, plugins and MCP servers, kept in skillcheck's own database (table
  `profiles`); the settings files stay the truth. "Save what's on now" fills one from every switch that can be made
  at that place; a server that is on in some projects and off in others is left out and named, not guessed. Its
  switches can be flipped or dropped and saved. Apply first shows what would change, using each switch's own
  preview, so the usual refusals appear (for example a project's committed settings), and then changes only what
  differs, as one job, in the order skills, servers, plugins (the plugin command is slowest). Every change shares
  one batch in the switch log, so one Undo puts all of it back; if one fails part way, the ones already made are
  put back first. Found on the way: Undo of a batch that held several switches in one settings file put back only
  the first and marked all undone; no batch did that before Profiles. Test first, then the fix. Also: the
  text boxes added in waves 4 to 7 lacked `type="text"`, so they missed the app's input style; fixed in all four.
  Pre-existing, unchanged: taking a server out of a project's off list leaves an empty list, which Claude Code
  reads as none. Real data (skillcheck records on a throwaway copy, Claude Code files read only): saving
  "everywhere" took 0.8 s and held 74 skills, 33 MCP servers and 49 plugins, matching what is on now; Apply was
  only previewed, never run. Checks: Python 407 tests OK; Angular 35 files, 425 tests; build clean; browser light
  1280 lowest contrast 4.92 (499 texts), dark 1024 lowest 4.92 (497 texts, once colours settled), no overflow, no
  text under 12 px.

- **2026-12-16, afternoon: Usage page (wave 8).** Under a new Insights group, Usage shows the tokens of every reply
  Claude wrote in Claude Code and what they would cost at Claude's API prices, read from the session logs
  (`skillcheck/token_logs.py`, `service/token_usage.py`). Only counts, models, times and session names are kept,
  never what was said. A reply is logged over several lines with the same usage, and sometimes copied into a
  second log: measured on the 60 newest logs, 38,331 usage lines were 17,700 replies. So each reply counts once,
  by message id and request id. A helper agent's tokens count for the session that started it. A session belongs
  to one project, the folder its first reply ran in; filing each reply under its own folder counted 33 sessions
  in 65 "projects" on real data, and a project's session count did not match the list it opened. Test first, then
  the fix: 10 projects, counts add up to 33. Token reading keeps its own place in each log (`token_files`),
  because the skill-run scan has already read to the end of every log. Each reply is priced by its own model,
  speed, region and prompt size, from Claude's price list checked 2026-12-16 (`skillcheck/model_prices.py`). A
  model not on the list shows "no price" and is never guessed. Totals are made in the engine and sessions come 50
  at a time, so replies stay small. Views: Activity (cost, tokens, sessions, helper-agent share, each day with a
  table view, hour of the day, kinds of token, models), Sessions (search, project filter, detail with skills run),
  Projects (ranked; a project's sessions open the Sessions view). The sidebar shows the 30-day total. The first read
  of all 6,009 logs (13.9 GB, measured about 1 GB in 3.5 s) waits for the "Read the logs" button. After that, each
  app start reads only what is new. Left out: Insights from Claude Code's `/insights` report, because no report
  exists on this computer (`~/.claude/usage-data` is missing). Also: if putting a profile back after a failed Apply
  itself fails, the message now says which switches are stuck and where to undo them. Seen on the browser test
  bridge only: when a token read finishes, the Skills list refreshes (it does after every job), and that 458 KB
  reply was reset 3 times in 3 tries, so "Could not load skills" showed. Likely Avast's loopback cut at about
  255 KB; this wave changed no code that serves the skill list. The app's own pipe is not affected. Real data (80 newest logs, into a throwaway copy): 48,234 replies read; 30 days
  $2,080, 5.5 B tokens, 33 sessions in 10 projects. Checks: Python 423 tests OK; Angular 37 files, 445 tests;
  build clean; browser light 1280 and dark 1024 on all three views: no text under 4.5:1, no text under 12 px, no
  overflow. The chart tooltip used to rise above the chart over the tile above it; it now sits inside the plot
  beside its column. Measured by hovering every column of both charts (7 and 30 days, 1024 and 1280 wide): it stays
  inside its card and never covers its column. Keys End and Home also tested on the Each day chart. The first full
  read's time (about 2 minutes) is an estimate from 933 MB in 3.5 s plus a pause between logs, not measured.
- **2026-12-16, afternoon: Insights (change list item 4).** Claude Code's `/insights` now has a report on this
  computer (`~/.claude/usage-data`), so the part left out of wave 8 is built. Engine `skillcheck/service/insights.py`,
  read only: dated reports newest first (`report.html` is a copy of the newest and is skipped); one report read only
  when its name is a dated report in that folder (other names, `..` and subfolders refused); the 50 judged sessions
  in `facets/`, keeping only listed fields, each checked for its type; unreadable files named. `session-meta/`
  (what was typed) is never read. skillcheck never runs `/insights`, because a run spends the plan's allowance.
  Page "Insights report" (sidebar, Insights group): the report in a frame with an empty sandbox, so its script
  never runs and it cannot navigate; the app's security policy is unchanged. Checked first in a test page carrying
  the app's policy: every section and chart shows. Copy buttons work only in the browser; "Open in browser" uses a
  new permission limited to `$HOME/.claude/usage-data/report-*.html`. Over 30 days old: a note says to run
  `/insights`. Usage: each judged session shows its outcome beside its cost in Sessions, and its goal, summary and
  what went wrong in the detail; Activity has "How judged sessions went": 35 done as asked, 10 mostly, 4 partly,
  1 not (matches the facet files), what the ones that missed cost at API prices, and the most common problems. A
  group with no replies on record says "no cost on record", not $0. Checks: Python 433 tests OK; Angular 39 files,
  474 tests; build clean; browser on real data, light 1280 and dark 1024 (Insights report, Activity, Sessions): no
  text under 4.5:1, none under 12 px, no overflow. Not verified: the "Open in browser" button in the desktop app
  (the browser test bridge has no desktop shell); the built app does carry the permission.
- **2026-12-22, morning: choose where a skill is on.** Matt could not switch executive-eye on in some projects while
  it was off everywhere: the panel refused ("Switch it on everywhere instead"), because turning on could only remove
  an "off", never write an "on". Checked live on Claude Code 2.1.329 in two scratch folders: with executive-eye and
  demo-video off in `~/.claude/settings.json`, a project's `.claude/settings.local.json` with
  `{"skillOverrides": {"executive-eye": "on"}}` loads executive-eye and leaves demo-video off, so entries merge skill
  by skill and the most specific file wins. The docs list four values ("on", "off", "name-only",
  "user-invocable-only") but don't state the merge. Matt chose "Pick where it's on": the skill panel's Turn off /
  Turn on became one "Choose where it's on…" panel with On everywhere / On everywhere except the projects ticked /
  On only in the projects ticked / Off everywhere (a project's own skill: on or off there). The project list is
  sorted by name, shows each project's folder, and can be searched. skillcheck works out every file to write
  (`SkillSwitch.plan_set`; requests `switch.skill.where`, `switch.skill.set.preview|apply`, replacing
  `switch.skill.preview|apply`), writes them as one batch, undoes them as one, and puts back what was written if a
  write fails. A skill switched off by a project's committed `settings.json` can now be switched on with a local
  "on"; the committed file is still never written. Values other than "on"/"off" are kept when they already do the
  job. Profiles keep their one-turn switches, with the same rule. Later the same morning, Matt chose to group
  the folders that aren't projects at the bottom rather than hide them (`claude_code.folder_group`): a drive, a
  Windows / Program Files / ProgramData / AppData folder, Documents / Downloads and the like (or anything in
  Downloads), a temp folder, ~/.claude, or a folder that holds other listed projects without a .git or CLAUDE.md
  of its own. On his 79 folders: 59 projects, 20 others (a "has .git or CLAUDE.md" rule was tried first and
  rejected: it filed 8 real projects without git as others). The skill panel's list shows both groups under
  headings; the plugin switch and Move to a project dropdowns use labelled sections. Seen while testing, not
  caused by this work: the permissions page's "1,250 settings files" test times out at 5 s in the full app run,
  on the last commit too.
- **2026-12-22, midday: a built app for this machine, until 1.0.** Matt asked why there is no program to start
  skillcheck. Step 7 (packaging) was never done: on 14 Dec Avast virtualized each new unsigned .exe, and the
  PyInstaller engine sidecar was never built, so a release build could only fail to find its engine. Matt chose a
  this-machine-only app until version 1.0. The engine lookup (`engine.rs`, `choose_engine`) is now one rule for
  every build: `SKILLCHECK_ENGINE_PYTHON`, then a bundled `skillcheck-engine` next to the app (the 1.0 installer),
  then the repo's own `.venv` python (never sandbox-scanned by Avast; no new engine .exe). `scripts/build-app.ps1`
  builds `target\release\skillcheck.exe` (no installer) at a third of the cores, refuses while it is open, and
  `-Shortcut` adds a Start-menu entry. Python changes take effect at the next start; screen changes need a rebuild.
  Don't run it and `tauri dev` at once: both use `~/.skillcheck`.
- **2026-12-22, afternoon: nested rows indent under their heading.** Matt saw rows under a group heading start left of
  the heading's name. In the shared grid each item now carries `level` (how many headings it sits under, which is not
  `depth` when rows with no key skip a heading). The first cell and sub-headings start `13px + 16px × level` in, so a
  row lines up with its heading's name, and a faint line drops from each heading's arrow past what it holds (Matt
  picked this over plain indenting or one shared edge). The heading's pinned button and description now rest at
  their own place; before, the pin pushed the name 3px right of its description.
- **2026-12-22, afternoon: the built app showed bare HTML.** Angular's production build inlined critical CSS and
  loaded the main stylesheet as `media="print"`, switched on by an inline `<script>`; the app's CSP
  (`script-src 'self'`) blocks inline script, so the stylesheet never applied. Every release build had it; `tauri dev`
  never inlines, so it looked fine there. Fixed with `inlineCritical: false` in angular.json's production config, and
  `npm run build` (Tauri's beforeBuildCommand) now runs `scripts/check-page.mjs`, which fails on any inline script or
  `on…=` handler in the built page. Matt confirmed the rebuilt app looks right.
- **2026-12-22, evening: a model for every Claude action, and Review with Claude for instruction files.** Matt
  wanted the hand review of his CLAUDE.md and rules (another session's page) inside the app at the same quality, and
  to pick the model for every Claude button and for what runs on its own.
  - *Models.* `skillcheck/claude_models.py` lists each action (`FEATURES`: click or auto), its allowed models and its
    setting `model_<key>`; every default is the model that action used before, so nothing changed until Matt picks.
    Every call path takes the model as a required argument, so a missed caller fails its tests. A click may send
    `model` for that press only (`""` is Claude Code's default, offered only for Make); an automatic action refuses a
    per-click model. Kept answers (hook explanations, second looks) are keyed by model. `maker_model` is gone.
    Screens: `sc-claude-button` (button, model menu starting at the setting, cost for the chosen model) on Explain a
    hook, Fix with Claude, Grade, Make, Improve, the skill tests and writing test tasks; Settings has "Claude models"
    grouped When you click / On its own. Costs the engine quotes at Opus prices are scaled to the chosen model,
    exact while every offered model prices output at 5× input. Test connection (server detail and each project
    row) has the model menu alone (`sc-claude-model-menu`, which `sc-claude-button` also uses) beside its own
    button, since the test is not Claude's work: the model is for the one-line summary Claude writes after a test
    that reaches the server, and it rides through the "run code you haven't approved" confirm (Matt, Dec 23).
  - *Review.* `service/instruction_review.py` and `review_*.py`, page `/memory/review`. One job: free checks (pieces
    cut at headings, tokens, repeats across files), an evidence pack (the files, hooks with keys masked, Claude's auto
    memory, the /insights report, what is installed; never credentials or session logs), web research (kept 30
    days), the review (Opus by default, reading only inside the pack), then an independent check by a different model
    (Fable by default) whose corrections are applied and shown. One spending cap per review (`review_limit_usd`,
    $10). Replies are checked before anyone sees them: unknown pieces dropped, a quote not in its file marked, a piece
    it skipped marked "Not reviewed". Decisions are per piece; apply writes through `Memory.save` (backups) only the
    files a decision touches, refuses a file edited since the review, and undoes together. A review row can't stay
    "running" without a job (a refused start, any failure, or an app restart all end it).
  - *Coverage and keys, after the first real run (Matt, Dec 23).* The real run of his own files ($5.38, 76 pieces)
    missed files his hand review covered, so the review also takes (`service/review_files.py`) every .md file that a
    hook's command or script names by full path (how-to-respond.md, added to every message) and every agent file
    under `agents/` (his 5; a project's own `.claude/agents` for a project). A hook file counts only inside the
    reviewed set's own folder: ~/.claude for his (not `projects/`, which holds session logs and notes), the project's
    folder for a project, whose settings can never put his other files under review (his are context there). An
    agent file that links elsewhere is left out. Neither kind is on the Memory & rules page, so apply saves them
    through the same guarded writer, and refuses an agent file that would lose its name or description. Notes, the
    usage report and its outcomes are copied into the pack with keys masked, before they are cut to size
    (`review_pack.masked_prose`: known key shapes and webhook addresses, named values that look like keys, PEM
    blocks, 32+ character letter-and-digit runs; vault names such as DevSecret:NAME kept). The files under review are
    copied as they are, because an applied change is written back. A security review (Dec 23) found the first
    version's gaps (more key shapes, a project's settings reaching his files, linked agent files, cut before masking);
    all fixed with tests. Checked on his 88 real note files: nothing masked wrongly.
  - *Cost estimate (Matt, Dec 23).* It came in low on both real runs ($4.59 for $5.38, $5.04 for $6.48).
    `service/review_cost.py` is set from those two: cost follows the number of pieces, and research cost $1.26, not
    $0.36. It now gives $5.92 and $6.51. The split between review and check is assumed, because those runs kept only
    totals; each review now stores what every step cost (`step_usd` in its result) to correct it from.
  - *Column filters on every table (Matt, Dec 28).* The old filters matched numbers as text (1 also found 12) and
    took one value each, and many screens had none. One engine in `shared/filters/` now serves every table and list:
    a funnel in each header (`sc-filter-button`), and above the table the active filters as chips, "x of y shown"
    and the one popover (`sc-filter-chips`; `[all]` gives a named button per column where there are no headers).
    Matt picked this layout from three mockups. Kinds: text, tick several values, number range, how long ago; "Not in
    90 days" counts never-run. `GridColumn.filter` is required, so a new column can't ship without one. Filters
    reset when the page closes, because a table that opens with rows missing misleads. They replace Workflow's four
    selects, Plugins' Show list and the findings' tool list; Workflow's bulk buttons still act only on what is shown.
    `tokens.sessions` sends every session in the window, not 50 at a time, so a filter can't miss one (775 sessions:
    0.9 s, 314 KB). The consensus grid has none: it is a map of severities, not a list.
  - *Needs you: plain words and the choices beside them (Matt, Dec 29).* "Your copy runs in …; each has its own
    waiting" made no sense to Matt, and Approve and Reject showed only after picking the project's copy in the detail
    pane, which opens on his own. The column now says "Optional: 2 projects have their own version. Yours runs there
    until you choose." with a Choose… button. It leads to one line per waiting project (`sc-waiting-choices`), with
    what each version runs, Approve, Reject and Leave it; By project has the same three. Leave it is skillcheck's
    own note (`servers.leave`, table `servers_left`): it writes nothing Claude Code reads, clears when the project's
    copy changes, and never hides a project where nothing runs until he decides. "To review" is now "setup notes to
    read".
