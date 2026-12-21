"""What a skill costs to run, in tokens: in every chat, each time it is used, and if every file is read.

The limits come from Claude Code's own documentation; docs/efficiency-research.md has the sources and says which
ideas were tried and left out. The score stands on its own and never changes a verdict: a costly skill is not a
dangerous one. BuiltinStructure already covers the size of the body and the spec's description limit."""
from __future__ import annotations

import posixpath
import re
from pathlib import Path

from .. import skill_listing
from ..models import Finding, Skill, ToolRun
from ..skill_listing import LISTING_LIMIT
from .base import Adapter, Context
from .builtin import est_tokens, read_text

LONG_DESCRIPTION = 600
KEPT_TOKENS = 5000          # tokens of a skill that survive when a long chat is shortened
LARGE_BODY = 2000           # tokens; below this, moving code out saves little
CONTENTS_AFTER = 100        # lines; a longer file needs a contents list
SAME_TEXT = 200             # characters; shorter repeats are usually labels or headings

# Skills are checked before anyone trusts them, so each pattern here must stay fast on text written to be slow.
FENCE_RE = re.compile(r"[ \t]*(`{3,}|~{3,})(.*)")
HEADING_RE = re.compile(r"^#{1,6}[ \t](.*)$", re.M)
BOOKKEEPING_RE = re.compile(
    r"(change ?log|version history|release notes|licen[sc]e|credits|contributing|authors?)$", re.I)
HAND_STARTED_RE = re.compile(
    r"\bonly (?:when|if) (?:the )?user (?:explicitly|types|invokes|runs)\b|\bmanual(?:ly)?[- ](?:only|invoked)\b"
    r"|\b(?:never|do not|don't) (?:run|invoke|trigger|use|start)(?: this)?(?: skill)? (?:automatically|on your own)\b",
    re.I)
# Words that tell Claude when to pick the skill. Tried on 78 installed skills: the 9 it missed said only what they do.
WHEN_RE = re.compile(
    r"\buse(?:s|d)? (?:this |it |me )?(?:skill )?(?:when|whenever|if|for|to|on|before|after|during|while)\b"
    r"|\bwhen(?:ever)? (?:the |a |an )?(?:user|you|someone|people|asked|working|writing|building|creating|reviewing"
    r"|making|adding|debugging|planning|starting|running|pastes|pasting|the)\b"
    r"|\btriggers?(?: on| when|:)|\btrigger (?:phrases|words)|\binvoke (?:when|for|with)\b|\bactivate (?:when|for)\b"
    r"|\bif (?:the )?(?:user|you)\b|\basks? (?:to|for|about|you)\b|\b(?:for|on) requests?\b"
    r"|\bnot for\b|\bdo not use\b|\bdon'?t use\b", re.I)
CONTENTS_RE = re.compile(r"^#{1,6}[ \t]*(?:table of )?contents\b", re.I | re.M)
ANCHOR_RE = re.compile(r"^[ \t]*(?:[-*]|\d+\.)[ \t].*\]\(#", re.M)
PATH_RE = re.compile(r"[\w./-]+")
NOT_INSTRUCTIONS = {"readme.md", "license.md", "licence.md", "changelog.md", "contributing.md", "claude.md",
                    "agents.md"}


def _without_code(text: str) -> str:
    """The text with its fenced code blocks left out. A fence that never closes is kept as text."""
    kept: list[str] = []
    block: list[str] = []
    fence = ""
    for line in text.splitlines(keepends=True):
        m = FENCE_RE.match(line)
        if fence:
            block.append(line)
            if m and m[1].startswith(fence) and not m[2].strip():
                fence, block = "", []
        elif m:
            fence, block = m[1], [line]
        else:
            kept.append(line)
    return "".join(kept + block)


def _paragraphs(text: str) -> list[str]:
    """Paragraphs long enough to matter, reduced to their words so spacing and punctuation don't hide a repeat."""
    plain = (re.sub(r"\W+", " ", p).strip().lower() for p in re.split(r"\n\s*\n", text))
    return [p for p in plain if len(p) > SAME_TEXT]


def _instruction_files(skill: Skill) -> dict[str, str]:
    """The skill's own Markdown files and their text: no project paperwork, no skills nested inside, no links out."""
    root = Path(skill.path)
    nested = tuple(f[:-len("SKILL.md")] for f in skill.files if f.endswith("/SKILL.md"))
    return {f: read_text(root / f) for f in skill.files
            if f.lower().endswith(".md") and f != "SKILL.md" and Path(f).name.lower() not in NOT_INSTRUCTIONS
            and not (nested and f.startswith(nested)) and (root / f).resolve().is_relative_to(root.resolve())}


def _paths(text: str) -> list[str]:
    return PATH_RE.findall(text.replace("\\", "/"))


class _Pointers:
    """Finds which of the skill's files a piece of text sends Claude to."""

    def __init__(self, files: dict[str, str]):
        self.paths = {f.lower(): f for f in files}
        self.depth = 1 + max((f.count("/") for f in files), default=0)
        names: dict[str, list[str]] = {}
        for f in files:
            names.setdefault(posixpath.basename(f).lower(), []).append(f)
        self.names = {n: found[0] for n, found in names.items() if len(found) == 1}

    def _find(self, mention: str, folder: str) -> str | None:
        beside = posixpath.normpath(posixpath.join(folder.lower(), mention))
        if beside in self.paths:
            return self.paths[beside]
        parts = [p for p in mention.split("/") if p not in ("", ".", "..")][-self.depth:]
        for i in range(len(parts)):                    # ~/.claude/skills/x/references/a.md -> references/a.md
            if (path := "/".join(parts[i:])) in self.paths:
                return self.paths[path]
        return self.names.get(parts[-1]) if parts else None

    def files_in(self, text: str, folder: str = "") -> set[str]:
        named = {m.lower().rstrip(".") for m in _paths(text)}
        return {f for m in named if m.endswith(".md") and (f := self._find(m, folder))}

    def folders_in(self, text: str) -> set[str]:
        """Files covered by naming their folder, as in "read the matching file in references/" or references/*.md."""
        named = {m.lower().removeprefix("./") for m in _paths(text) if m.endswith("/")}
        return {f for low, f in self.paths.items() if posixpath.dirname(low) + "/" in named}


def _reach(body: str, files: dict[str, str]) -> tuple[set[str], dict[str, str]]:
    """Files SKILL.md points at, and files only another file points at (with the file that does)."""
    pointers = _Pointers(files)
    direct = pointers.files_in(body) | pointers.folders_in(body)
    via: dict[str, str] = {}
    queue = sorted(direct)
    while queue:
        source = queue.pop(0)
        for f in sorted(pointers.files_in(files[source], posixpath.dirname(source)) - direct - via.keys()):
            via[f] = source
            queue.append(f)
    return direct, via


def _names(files: list[str]) -> str:
    return ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")


class BuiltinEfficiency(Adapter):
    id = "builtin-efficiency"
    display = "skillcheck efficiency"
    kind = "efficiency"
    description = "What the skill costs in every chat and each time it is used, and where to save."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        files = _instruction_files(skill)
        direct, via = _reach(skill.body, files)
        reached = sorted(direct | via.keys())
        points = [0.0]

        def hit(cost: float, sev: str, rule: str, title: str, msg: str, rem: str, file: str = "SKILL.md",
                line: int | None = None) -> None:
            points.append(cost)
            r.findings.append(Finding(tool=self.id, severity=sev, title=title, category="efficiency", message=msg,
                                      remediation=rem, file=file, line=line, rule=rule))

        every_chat = self._listing(skill, hit)
        self._body(skill, hit)
        self._repeats(skill, {f: files[f] for f in reached}, hit)
        self._files(files, via, reached, hit)

        each_use = est_tokens(skill.body)
        r.metrics = {"tokens_every_chat": every_chat, "tokens_each_use": each_use,
                     "tokens_if_all_read": each_use + sum(est_tokens(files[f]) for f in reached)}
        r.score = max(0.0, round(100 - sum(points), 1))
        r.verdict = "pass" if r.score >= 70 else "needs work"
        return r

    @staticmethod
    def _listing(skill: Skill, hit) -> int:
        """The skill's line in the list Claude sees in every chat. Returns its size in tokens."""
        fm = skill.frontmatter
        if skill_listing.hidden(fm):
            return 0
        desc = skill_listing.listed_text(fm)
        if len(desc) > LISTING_LIMIT:
            hit(15, "medium", "description-cut-off", "The end of the description is cut off",
                f"{len(desc)} characters, counting when_to_use. Claude Code keeps the first {LISTING_LIMIT}, so Claude "
                "never sees the rest when it decides whether to use the skill.",
                "Shorten it. Start with what the skill does and when to use it, then move details into the body.")
        elif len(desc) > LONG_DESCRIPTION:
            hit(8, "low", "long-description", "Long description, paid for in every chat",
                f"{len(desc)} characters, about {est_tokens(desc)} tokens in every chat, used or not. The list of "
                "skills has a fixed size, so long descriptions push out those of other skills.",
                f"Aim for under {LONG_DESCRIPTION} characters. Keep the words people use when they need it.")
        hand_started = HAND_STARTED_RE.search(desc)
        if desc.strip() and not hand_started and not fm.get("when_to_use") and not WHEN_RE.search(desc):
            hit(6, "low", "no-when-in-description", "The description doesn't say when to use it",
                "Claude picks a skill from its description alone. This one says what the skill does but not which "
                "requests it is for, so Claude has to guess, and may skip it or use it at the wrong time.",
                "Add one sentence such as 'Use when the user asks for ...', naming the words people use for it.")
        if hand_started:
            # A note, so Improve leaves it alone: only the owner knows whether Claude should still pick it.
            hit(0, "info", "hand-started-but-listed", "Started by hand, but still listed in every chat",
                "The description says the user starts this skill, yet Claude reads about it in every chat.",
                f"If you always start it by typing /{skill.name}, add 'disable-model-invocation: true' to take it "
                "off the list. Claude then can't start it from an ordinary request.")
        return skill_listing.tokens(skill.name, fm)

    @staticmethod
    def _body(skill: Skill, hit) -> None:
        body, tokens = skill.body, est_tokens(skill.body)
        if tokens > KEPT_TOKENS:
            text = read_text(Path(skill.path) / "SKILL.md").replace("\r\n", "\n")
            line = text[:max(0, text.find(body)) + KEPT_TOKENS * 4].count("\n") + 1
            hit(min(40.0, 10 + (tokens - KEPT_TOKENS) / 500), "low", "lost-in-long-chats",
                "The end of the instructions is lost in a long chat",
                f"When a chat gets long, Claude Code shortens it and keeps about the first {KEPT_TOKENS} tokens of "
                f"each skill. These are about {tokens}, so everything from around line {line} can disappear.",
                "Put the rules that always apply near the top, and move the rest into files it reads when needed.",
                line=line)
        prose = _without_code(body)
        headings = [h.strip("*:_# \t") for h in HEADING_RE.findall(prose)]
        when = re.compile(r"(when (to|should (you|i)) use( (this|it|the))?( skill)?|when to use (the )?"
                          + re.escape(skill.name) + r"( skill)?|use this skill when)$", re.I)
        if found := [h for h in headings if when.match(h)]:
            hit(4, "low", "when-to-use-in-body", "\"When to use\" is in the instructions",
                f"The section '{found[0]}' is only read after Claude has already chosen the skill, so it can't help "
                "Claude choose.",
                "Move anything the description doesn't say into the description, and delete the section.")
        if found := [h for h in headings if BOOKKEEPING_RE.match(h)]:
            hit(4, "low", "bookkeeping-in-body", "Bookkeeping in the instructions",
                f"The section '{found[0]}' is loaded on every use and doesn't help with the task.",
                "Move it to a separate file such as README.md.")
        code = len(body) - len(prose)
        if tokens > LARGE_BODY and code > 0.6 * len(body):
            hit(8, "low", "mostly-code", "Most of the instructions are code",
                f"About {round(100 * code / len(body))}% of the text is code blocks, read in full on every use.",
                "Move the code into files under scripts/ and have Claude run them: then only the output costs tokens.")

    @staticmethod
    def _repeats(skill: Skill, files: dict[str, str], hit) -> None:
        """Text the instructions say twice, or that a file repeats from them. Two files repeating each other is left
        alone: they may be read separately, each needing its own copy."""
        known: set[str] = set()
        repeats: list[tuple[str, str]] = []
        for p in _paragraphs(skill.body):
            if p in known:
                repeats.append(("SKILL.md", p))
            known.add(p)
        repeats += [(f, p) for f, text in files.items() for p in _paragraphs(text) if p in known]
        if repeats:
            tokens = sum(est_tokens(p) for _, p in repeats)
            count = f"{len(repeats)} paragraph{'s' if len(repeats) > 1 else ''}"
            hit(min(20.0, 5 + tokens / 200), "low", "repeated-text", "The same text appears twice",
                f"{count} of the instructions, about {tokens} tokens, said again in "
                f"{_names(sorted({f for f, _ in repeats}))}. The first starts \"{repeats[0][1][:60]}…\".",
                "Keep one copy. Where a file repeats the instructions, delete the copy in SKILL.md and point to it.",
                file=repeats[0][0])

    @staticmethod
    def _files(files: dict[str, str], via: dict[str, str], reached: list[str], hit) -> None:
        if via:
            first = min(via)
            hit(5, "low", "reached-through-another-file", "A file is only reached through another file",
                f"SKILL.md doesn't mention {_names(sorted(via))}. Claude learns of {first} from {via[first]}, and may "
                "read only part of a file it reaches that way.",
                "Name each file in SKILL.md and say when to read it.", file=first)
        bare = [f for f in reached if files[f].count("\n") > CONTENTS_AFTER
                and not CONTENTS_RE.search(files[f][:3000]) and len(ANCHOR_RE.findall(files[f])) < 3]
        if bare:
            hit(4, "low", "no-contents-list", "A long file has no contents list",
                f"{_names(bare)}: over {CONTENTS_AFTER} lines with no list of sections at the top. Claude often looks "
                "at the start of a long file first, so it may read all of it or miss the part it needs.",
                "Add a short contents list at the top of the file.", file=bare[0])
