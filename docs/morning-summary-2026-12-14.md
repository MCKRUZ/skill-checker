# Morning summary: skillcheck desktop app, night of 13–14 December 2026

## Where we are

Last night you asked for the HTML-report tool to become a desktop app. The app takes in outside skill checkers,
evaluators and makers and runs them as one workflow: find and import a skill, check it, improve it, then install
it once it is approved. The app is built and working end to end in a browser against the real engine. The
desktop window itself has not opened on this machine, because Avast holds every newly built program (details
below).

## What works (Verified: run in the browser against the real engine, or by tests)

- **Find & import.** Skills from a local folder, a GitHub repo or your skills library. Each import becomes
  version 1 in the app's own workspace, so the original is never edited. Re-importing an unchanged skill adds
  nothing. A changed source becomes a new version.
- **Check & evaluate.** All the installed scanners run in one go, with live progress. The verdict is PASS, REVIEW,
  INCOMPLETE or BLOCK, and comes with a full report. A check that runs only one tool is marked "Partial" and never
  changes the verdict.
- **Make & improve.** Claude, running headless, edits a copy of the skill to address the findings. The skill is
  then re-checked automatically. A real run took a skill from 58 to 100 for $0.08. The Claude helper loads
  none of your settings, hooks, plugins or MCP servers. It can only touch the skill's copy, has a spending cap, and
  can't write agent config files.
- **Versions.** "What changed" shows each file added, removed or changed between a version and the one it came
  from, line by line.
- **Install approved.** PASS installs. REVIEW and INCOMPLETE need an explicit override. BLOCK never installs.
  Anything already in the folder is moved to backups, never deleted. Uninstalling undoes one step at a time, back
  to your own original folder. Tested against a scratch folder only; nothing was written to your real skills
  folder.
- **Tool recipes.** A new checker or maker can be added with a small JSON file, no code needed.
- **Tests.** 110 Python tests and 12 Angular tests pass, and the Angular build succeeds.

## Security review

Two independent reviewers went over the engine. Each important finding was reproduced with a failing test,
then fixed. Every important finding from round 1 and both from round 2 are fixed. The main ones:
- A skill whose file names contain `&` or `%` could have made Windows run part of the name as a command.
- A skill could carry its own Claude settings or hooks into the improve step.
- Copying a skill followed links that point outside it.
- Repeated installs could lose the way back to your own folder.

Round 3, the last round, found nothing important. One of its small findings was a guard I had loosened in
round 2, which let two new versions be copied into one folder; that guard is back. Its other two small findings
are listed under "Left open".

## Not verified, and why

- **The real desktop window, `tauri dev` and `tauri build`.** Avast's auto-sandbox quietly holds every newly built,
  unsigned program. Avast's own log shows this ("marked for virtualization"), and the program never starts. The
  same thing stopped the desktop shell's own unit tests from running. They compile but did not run.
- **The packaged engine** (one program, so the app doesn't need Python installed) is not built yet.

## Left open (recorded, not fixed)

- Two imports of the same skill at the same moment could both create it.
- After a crash, the stage shown is taken from the newest checked version.
- Install doesn't re-check that the version's files are unchanged since the check.
- If `claude` is installed as a `claude.cmd` file (an npm install), the improve step refuses to run it. It's
  safe, but the message doesn't say why. On this machine it is `claude.exe`, so this doesn't happen here.
- Closing the app doesn't stop a scanner that is already running.
- A skill imported before last night's name fix gets one extra "changed" version the next time it is
  re-imported, and only once.
- Running the command-line check straight on a local folder that holds a Windows junction (a folder link) doesn't
  look inside the junction for risky names. The app's own copies never contain links.
- Snyk needs a `SNYK_TOKEN`. skill-validator needs Go installed.
- One stuck `skillspector.exe` (process 112732) from an earlier Avast hold can't be ended until a reboot.

## Your decision

Whether to add an Avast exception for the app's build folder:
`C:\Users\kruz7\OneDrive\Documents\Code Repos\MCKRUZ\skill-checker\app\src-tauri\target`.
Without it the desktop window can't open on this machine. With it, Avast stops checking new programs built there.
