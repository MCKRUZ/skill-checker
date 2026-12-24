"""What a review of instruction files is expected to cost, step by step.

Set from the two real reviews of Dec 23, 2026 (Opus 5.5 reviewing, Fable 5.2 checking): $1.26 for research, then
$4.12 for the review and check of 76 pieces and $6.48 for 115. Cost followed the number of pieces, not how much there
was to read, so most of it is what Claude thinks and writes about each piece. Those runs kept only their totals: the
split between review and check is assumed. Each review now stores what every step cost (`step_usd`), to correct it."""
from __future__ import annotations

from .. import claude_models as cm

OUT_PER_PIECE = {"review": 1400, "check": 475}              # tokens, thinking included
RESEARCH_IN_CHARS, RESEARCH_OUT = 1_200_000, 6000           # every page fetched, read again on each turn


def steps(first: str, second: str, chars: int, pieces: int, research: bool) -> list[dict]:
    """Each paid step with its model and expected dollars. `chars` is what the reviewer has to read; `research` is
    False when kept research is reused, which costs nothing."""
    out = [{"step": "research", "model": first, "usd": cm.estimate_usd(first, RESEARCH_IN_CHARS, RESEARCH_OUT)}] \
        if research else []
    return out + [{"step": step, "model": model,
                   "usd": cm.estimate_usd(model, chars, OUT_PER_PIECE[step] * pieces)}
                  for step, model in (("review", first), ("check", second))]
