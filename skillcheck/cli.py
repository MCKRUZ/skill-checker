"""Command line entry point.

  skillcheck check <target> [--compare <target2> [<target3>]] [--llm] [--live] [--open]
  skillcheck tools
  skillcheck install-tools [--dry-run]
  skillcheck serve            (engine for the desktop app)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from . import __version__
from .adapters import ALL_ADAPTERS, Context
from .ai_keys import anthropic_key, openrouter_key
from .engine import run_check
from .models import to_dict
from .recipes import recipe_adapters
from .report.html import write_html
from .runner import NO_WINDOW
from .service.workspace import app_home
from .targets import TargetError

VERDICT_COLOR = {"PASS": "\033[32m", "REVIEW": "\033[33m", "BLOCK": "\033[31m", "INCOMPLETE": "\033[36m"}

# Python tools we can install for the user, each into its own isolated environment (their deps conflict).
PY_TOOLS = [
    ("cisco-ai-skill-scanner", []),
    ("skillspector", ["--python", "3.13"]),
    ("skillguard-cli", []),
    ("skillscan", []),
    ("skills-ref", []),
    ("skillevaluator", ["--python", "3.13"]),
    ("snyk-agent-scan", []),
]
GO_TOOLS = ["github.com/agent-ecosystem/skill-validator/cmd/skill-validator@latest"]


def _c(text: str, code: str) -> str:
    return f"{code}{text}\033[0m" if sys.stdout.isatty() and os.environ.get("NO_COLOR") is None else text


def _printer(quiet: bool):
    """Turns the engine's structured progress events into the CLI's progress lines on stderr."""
    def emit(event: str, d: dict) -> None:
        if quiet:
            return
        if event == "check.message":
            text = f"  {d['text']}"
        elif event == "check.started":
            text = f"Found {len(d['skills'])} skill(s). Mode: {d['mode']}."
        elif event == "check.tool_done":
            tag = {"ok": f"{d['findings']} findings", "skipped": "skipped", "error": "error"}[d["status"]]
            text = f"  [{d['done']}/{d['total']}] {d['skill_name']} · {d['display']}: {tag}"
        else:
            return
        print(text, file=sys.stderr, flush=True)
    return emit


def cmd_check(args: argparse.Namespace) -> int:
    targets = [args.target] + (args.compare or [])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", Path(args.target.rstrip("/\\")).name or "skills").strip("-")[:40] or "skills"
    out = Path(args.out or Path.home() / ".skillcheck" / "reports" / f"{stamp}-{slug}").expanduser()
    out.mkdir(parents=True, exist_ok=True)
    ctx = Context(out_dir=out, llm=args.llm, live=args.live, upload=args.allow_upload, timeout=args.timeout,
                  anthropic_key=anthropic_key() if args.llm or args.live else "",
                  openrouter_key=openrouter_key() if args.llm or args.live else "",
                  only=set(filter(None, (args.only or "").split(","))),
                  skip=set(filter(None, (args.skip or "").split(","))))
    ctx.extra_adapters = recipe_adapters(app_home() / "recipes")
    try:
        report = run_check(targets, ctx, refresh=args.refresh, workers=args.workers, emit=_printer(args.quiet))
    except TargetError as e:
        print(f"skillcheck: {e}", file=sys.stderr)
        return 2
    data = to_dict(report)
    (out / "report.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    html_path = write_html(data, out / "report.html")
    worst = "PASS"
    rank = {"PASS": 0, "INCOMPLETE": 1, "REVIEW": 2, "BLOCK": 3}
    print()
    for res in report.results:
        v = res.verdict
        worst = v if rank[v] > rank[worst] else worst
        sc = res.scores
        fmt = lambda x: "  -" if x is None else f"{x:5.1f}"  # noqa: E731
        print(f"{_c(v.ljust(10), VERDICT_COLOR.get(v, ''))} sec {fmt(sc['security'])}  qual {fmt(sc['quality'])}  "
              f"rep {fmt(sc['reputation'])}  live {fmt(sc['live'])}  {res.skill.rel or res.skill.name}")
    print(f"\nReport: {html_path}\nJSON:   {out / 'report.json'}")
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())
    if args.fail_on and rank[worst] >= rank[args.fail_on.upper()]:
        return 1
    return 0


def cmd_tools(args: argparse.Namespace) -> int:
    ctx = Context(out_dir=Path("."), llm=True, live=True, upload=True, anthropic_key=anthropic_key(),
                  openrouter_key=openrouter_key())
    rows = []
    builtin = {cls.id for cls in ALL_ADAPTERS}
    recipes = [a for a in recipe_adapters(app_home() / "recipes") if a.id not in builtin]
    for a in [cls() for cls in ALL_ADAPTERS] + recipes:
        info = a.info(ctx)
        ok, why = a.available(ctx)
        state = "ready" if ok else ("missing" if not info["installed"] else "needs setup")
        rows.append((a.kind, a.id, state, a.opt_in or "-", why or info["path"] or "built in"))
    w = [max(len(r[i]) for r in rows) for i in range(4)]
    print(f"{'KIND'.ljust(w[0])}  {'TOOL'.ljust(w[1])}  {'STATE'.ljust(w[2])}  {'OPT-IN'.ljust(w[3])}  DETAIL")
    for r in rows:
        col = "\033[32m" if r[2] == "ready" else "\033[33m"
        print(f"{r[0].ljust(w[0])}  {r[1].ljust(w[1])}  {_c(r[2].ljust(w[2]), col)}  {r[3].ljust(w[3])}  {r[4]}")
    print("\nOpt-in groups: llm -> --llm, live -> --live, upload -> --allow-upload")
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    uv = shutil.which("uv")
    if not uv:
        print("uv is required: https://docs.astral.sh/uv/getting-started/installation/", file=sys.stderr)
        return 2
    rc = 0
    for pkg, extra in PY_TOOLS:
        spec = pkg
        if pkg == "skillevaluator" and args.with_tier3:
            spec = "skillevaluator[tier3]"
        cmd = [uv, "tool", "install", "--upgrade", *extra, spec]
        print("$", " ".join(cmd))
        if not args.dry_run:
            rc |= subprocess.call(cmd, creationflags=NO_WINDOW)
    go = shutil.which("go")
    for mod in GO_TOOLS:
        if go:
            print("$ go install", mod)
            if not args.dry_run:
                rc |= subprocess.call([go, "install", mod], creationflags=NO_WINDOW)
        else:
            print(f"(optional) Go not found; to add skill-validator install Go then run: go install {mod}")
    print("\nDone. Run `skillcheck tools` to confirm what is ready.")
    return 1 if rc else 0


def cmd_serve(args: argparse.Namespace) -> int:
    if args.http:
        from .service.devhttp import main as http_main
        return http_main(args.http)
    from .service.serve import main as serve_main
    return serve_main()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="skillcheck", description="Run every agent-skill checker at once; get one report.")
    p.add_argument("--version", action="version", version=f"skillcheck {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="Check a skill, a skills library, a GitHub repo, or compare skills")
    c.add_argument("target", help="Skill folder, folder of skills, GitHub URL / owner/repo[/path], or 'library'")
    c.add_argument("--compare", nargs="+", metavar="TARGET",
                   help="Compare against one or two more skills (e.g. theirs, then your merged draft)")
    c.add_argument("--llm", action="store_true", help="Turn on LLM-backed analysis and the trigger routing test")
    c.add_argument("--live", action="store_true", help="Turn on sandboxed live runs (Docker + agent; costs tokens)")
    c.add_argument("--allow-upload", action="store_true", help="Allow tools that send skill contents to a vendor (Snyk)")
    c.add_argument("--only", help="Comma-separated tool ids to run (see `skillcheck tools`)")
    c.add_argument("--skip", help="Comma-separated tool ids to skip")
    c.add_argument("--out", help="Output folder (default ~/.skillcheck/reports/<time>-<name>)")
    c.add_argument("--open", action="store_true", help="Open the report in your browser when done")
    c.add_argument("--fail-on", choices=["review", "block", "REVIEW", "BLOCK"],
                   help="Exit 1 if any skill's verdict is at least this bad (for CI / pre-install hooks)")
    c.add_argument("--refresh", action="store_true", help="Re-download GitHub targets instead of using the cache")
    c.add_argument("--timeout", type=int, default=300, help="Per-tool timeout in seconds (default 300)")
    c.add_argument("--workers", type=int, default=4, help="Tools to run in parallel (default 4)")
    c.add_argument("-q", "--quiet", action="store_true")
    c.set_defaults(func=cmd_check)

    t = sub.add_parser("tools", help="Show which checkers are installed and ready")
    t.set_defaults(func=cmd_tools)

    i = sub.add_parser("install-tools", help="Install the open-source scanners with uv (each isolated)")
    i.add_argument("--dry-run", action="store_true")
    i.add_argument("--with-tier3", action="store_true", help="Also install SkillEvaluator's live-eval extras")
    i.set_defaults(func=cmd_install)

    s = sub.add_parser("serve", help="Run the engine for the desktop app (JSON lines on stdin/stdout)")
    s.add_argument("--http", type=int, metavar="PORT",
                   help="Developer bridge: serve the same API over HTTP on 127.0.0.1:PORT instead of stdin/stdout")
    s.set_defaults(func=cmd_serve)

    for stream in (sys.stdout, sys.stderr):      # Windows consoles / redirects may not be UTF-8
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
