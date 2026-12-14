"""Checks that only make sense across several skills: description overlap, name clashes,
always-loaded metadata budget, and SkillGuard's cross-skill privilege chaining."""
from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from .adapters.base import Context
from .adapters.security import SkillGuard
from .models import Finding, Skill, categorize
from .runner import load_json, run

STOP = set("""a an the and or of to for in on with by from at as is are be this that these those it its use used using
when whenever user users asks ask wants want need needs skill skills you your can will should any all into about via
also not only e g eg etc such than then which who what how do does""".split())


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z][a-z0-9+#.-]{1,}", text.lower())
    out = []
    for w in words:
        w = w.strip(".-")
        if w in STOP or len(w) < 3:
            continue
        out.append(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def tfidf_matrix(docs: list[str]) -> list[list[float]]:
    toks = [tokens(d) for d in docs]
    df = Counter(t for ts in toks for t in set(ts))
    n = len(docs)
    vecs = []
    for ts in toks:
        tf = Counter(ts)
        v = {t: (c / max(1, len(ts))) * (math.log((1 + n) / (1 + df[t])) + 1) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / norm for t, x in v.items()})
    return [[round(sum(a.get(t, 0) * b.get(t, 0) for t in a), 3) for b in vecs] for a in vecs]


def analyze(skills: list[Skill], ctx: Context) -> tuple[dict, dict[str, list[Finding]]]:
    """Returns (library summary for the report, extra findings keyed by skill rel)."""
    extra: dict[str, list[Finding]] = {s.rel or s.name: [] for s in skills}
    names = [s.name for s in skills]
    docs = [f"{s.name.replace('-', ' ')} {s.frontmatter.get('description', '')}" for s in skills]
    sim = tfidf_matrix(docs) if len(skills) > 1 else [[1.0]]
    pairs = []
    for i in range(len(skills)):
        for j in range(i + 1, len(skills)):
            if sim[i][j] >= 0.30:
                pairs.append({"a": names[i], "b": names[j], "a_rel": skills[i].rel, "b_rel": skills[j].rel,
                              "similarity": sim[i][j]})
    pairs.sort(key=lambda p: -p["similarity"])
    for p in pairs:
        sev = "medium" if p["similarity"] >= 0.5 else "low"
        for me, other in ((p["a_rel"], p["b"]), (p["b_rel"], p["a"])):
            extra.setdefault(me, []).append(Finding(
                "library-overlap", sev, f"Description overlaps with '{other}'", "duplication", rule="overlap",
                message=f"Description similarity {p['similarity']:.2f}. Overlapping skills compete to trigger.",
                remediation="Narrow one description, or merge the two skills."))
    dup_names = [n for n, c in Counter(names).items() if c > 1]
    for s in skills:
        if s.name in dup_names:
            extra[s.rel or s.name].append(Finding("library-overlap", "high", "Duplicate skill name", "duplication",
                                                  rule="dup-name", message=f"More than one skill is named '{s.name}'."))
    meta_tokens = {s.rel or s.name: round(len(s.name + str(s.frontmatter.get("description", ""))) / 4) for s in skills}
    summary = {
        "skill_count": len(skills),
        "names": names,
        "rels": [s.rel or s.name for s in skills],
        "similarity": sim,
        "overlap_pairs": pairs[:200],
        "duplicate_names": dup_names,
        "metadata_tokens": meta_tokens,
        "metadata_tokens_total": sum(meta_tokens.values()),
    }
    # SkillGuard scan-set: privilege chaining across skills (e.g. one reads secrets, another posts to the network)
    sg = SkillGuard()
    ok, why = sg.available(ctx)
    if ok and len(skills) > 1 and "skillguard" not in ctx.skip:
        tmp = Path(tempfile.mkdtemp(prefix="sg-set-"))
        try:
            for s in skills:
                dest = tmp / re.sub(r"[^A-Za-z0-9._-]+", "_", s.rel or s.name)
                shutil.copytree(s.path, dest, symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules"))
            res = run([sg.binary(), "scan-set", str(tmp), "-f", "json"], timeout=ctx.timeout)
            data = load_json(res.stdout)
            chains = []
            if isinstance(data, dict):
                for f in data.get("findings", []) if isinstance(data.get("findings"), list) else []:
                    if str(f.get("ruleId", f.get("category", ""))).upper().startswith(("SG09", "SG-09")) or \
                            "chain" in str(f).lower():
                        chains.append({"rule": f.get("ruleId"), "severity": f.get("severity"),
                                       "message": f.get("message"), "file": f.get("file")})
                (ctx.out_dir / "raw").mkdir(parents=True, exist_ok=True)
                (ctx.out_dir / "raw" / "skillguard-scan-set.json").write_text(json.dumps(data, indent=1), "utf-8")
            summary["privilege_chains"] = chains
            summary["privilege_chain_status"] = "ok" if isinstance(data, dict) else "error"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        summary["privilege_chain_status"] = "skipped" if len(skills) > 1 else "n/a"
        summary["privilege_chain_reason"] = why
    return summary, extra
