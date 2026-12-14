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
    for cls in ALL_ADAPTERS:
        a = cls()
        if ctx.only and a.id not in ctx.only:
            continue
        if a.id in ctx.skip:
            continue
        out.append(a)
    return out


__all__ = ["ALL_ADAPTERS", "Adapter", "Context", "build"]
