from .base import Adapter, Context
from .builtin import BuiltinHygiene, BuiltinStructure
from .live import SkillEvaluatorT3, SkillScanTest, TriggerTest
from .quality import SkillEvaluatorT1, SkillEvaluatorT2, SkillsRef, SkillValidator
from .reputation import GitHubReputation, SkillsShAudit
from .security import Cisco, SkillGuard, SkillScan, SkillScanPredict, SkillSpector, SnykAgentScan

# Order here is the order tools appear in the dashboard.
ALL_ADAPTERS: list[type[Adapter]] = [
    # security
    BuiltinHygiene, Cisco, SkillSpector, SkillGuard, SkillScan, SkillScanPredict, SnykAgentScan,
    # structure & quality
    BuiltinStructure, SkillsRef, SkillValidator, SkillEvaluatorT1,
    # duplication
    SkillEvaluatorT2,
    # reputation
    GitHubReputation, SkillsShAudit,
    # live
    SkillScanTest, SkillEvaluatorT3, TriggerTest,
]


def build(ctx: Context) -> list[Adapter]:
    out = []
    builtin_ids = {cls.id for cls in ALL_ADAPTERS}
    extras = [a for a in ctx.extra_adapters if a.id not in builtin_ids]   # a recipe can't replace a built-in
    for a in [cls() for cls in ALL_ADAPTERS] + extras:
        if ctx.only and a.id not in ctx.only:
            continue
        if a.id in ctx.skip:
            continue
        out.append(a)
    return out


__all__ = ["ALL_ADAPTERS", "Adapter", "Context", "build"]
