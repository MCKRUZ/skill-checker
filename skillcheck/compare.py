"""Side-by-side comparison of two or three skills (mine / theirs / merged).

Breaks each SKILL.md into instruction units (list items, sentences under headings) and matches them,
so the report can show what only A has, what only B has, what they share, and where they disagree."""
from __future__ import annotations

import re

from .library import tfidf_matrix, tokens
from .models import Skill

NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")


def units(skill: Skill) -> list[dict]:
    out, section = [], "(intro)"
    in_code = False
    for raw in skill.body.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line.strip():
            continue
        h = re.match(r"^(#{1,6})\s+(.*)", line)
        if h:
            section = h.group(2).strip()
            continue
        text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).strip()
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)          # [label](link) -> label
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z`*])", text)
        for p in parts:
            p = p.strip()
            if len(tokens(p)) >= 2:
                out.append({"section": section, "text": p})
    return out


def _sim(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    # Blend Jaccard with the overlap coefficient so a terse rule ("Inspect `git diff --staged`") still matches a
    # wordier one that says the same thing.
    return 0.5 * inter / len(ta | tb) + 0.5 * inter / min(len(ta), len(tb))


def compare(skills: list[Skill]) -> dict:
    labels = [s.label or chr(65 + i) for i, s in enumerate(skills)]
    us = [units(s) for s in skills]
    a, b = us[0], us[1]
    matched_b: set[int] = set()
    shared, conflicts, only_a = [], [], []
    for ua in a:
        best, best_j = 0.0, -1
        for j, ub in enumerate(b):
            s = _sim(ua["text"], ub["text"])
            if s > best:
                best, best_j = s, j
        if best >= 0.5:
            matched_b.add(best_j)
            ub = b[best_j]
            na, nb = set(NUM_RE.findall(ua["text"])), set(NUM_RE.findall(ub["text"]))
            row = {"a": ua["text"], "b": ub["text"], "similarity": round(best, 2), "section_a": ua["section"],
                   "section_b": ub["section"]}
            (conflicts if na and nb and na != nb else shared).append(row)
        elif best >= 0.3 and best_j >= 0:
            ub = b[best_j]
            na, nb = set(NUM_RE.findall(ua["text"])), set(NUM_RE.findall(ub["text"]))
            if na and nb and na != nb:
                matched_b.add(best_j)
                conflicts.append({"a": ua["text"], "b": ub["text"], "similarity": round(best, 2),
                                  "section_a": ua["section"], "section_b": ub["section"]})
            else:
                only_a.append(ua)
        else:
            only_a.append(ua)
    only_b = [ub for j, ub in enumerate(b) if j not in matched_b]
    descs = [f"{s.name} {s.frontmatter.get('description', '')}" for s in skills]
    dsim = tfidf_matrix(descs)
    bodies = tfidf_matrix([s.body for s in skills])
    merged_cov = None
    if len(skills) >= 3:   # how much of A and B survived into C (the merge)
        c = us[2]

        def covered(src: list[dict]) -> float:
            if not src:
                return 1.0
            return sum(1 for u in src if any(_sim(u["text"], x["text"]) >= 0.5 for x in c)) / len(src)
        merged_cov = {"from_a": round(covered(a), 2), "from_b": round(covered(b), 2),
                      "only_a_kept": round(covered(only_a), 2), "only_b_kept": round(covered(only_b), 2),
                      "dropped_a": [u for u in only_a if not any(_sim(u["text"], x["text"]) >= 0.5 for x in c)],
                      "dropped_b": [u for u in only_b if not any(_sim(u["text"], x["text"]) >= 0.5 for x in c)],
                      "conflict_resolution": [
                          {**cf, "c": next((x["text"] for x in c if _sim(cf["a"], x["text"]) >= 0.5 or
                                            _sim(cf["b"], x["text"]) >= 0.5), "")} for cf in conflicts]}
    return {
        "labels": labels,
        "names": [s.name for s in skills],
        "rels": [s.rel or s.name for s in skills],
        "unit_counts": [len(x) for x in us],
        "shared": shared,
        "conflicts": conflicts,
        "only_a": only_a,
        "only_b": only_b,
        "description_similarity": dsim,
        "body_similarity": bodies,
        "merge_coverage": merged_cov,
        "descriptions": [str(s.frontmatter.get("description", "")) for s in skills],
    }
