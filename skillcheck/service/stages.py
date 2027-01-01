"""Where a skill sits in the workflow, worked out from the version that counts as its newest."""
from __future__ import annotations

from .store import Store, now

STAGE_FOR_VERDICT = {"PASS": "approved", "REVIEW": "needs_review", "BLOCK": "blocked", "INCOMPLETE": "needs_review"}

# A check run with `only` (trying one checker) is partial: it keeps its report but never decides a skill's verdict.
FULL_CHECK = "COALESCE(json_array_length(json_extract(options_json, '$.only')), 0) = 0"


def restage(store: Store, version: dict) -> None:
    """Put the skill where this version belongs: installed, by the verdict of its last full check, or unchecked."""
    installed = store.one("SELECT id FROM installs WHERE version_id = ? AND removed_at IS NULL", version["id"])
    check = store.one(f"SELECT verdict FROM checks WHERE version_id = ? AND status = 'done' AND {FULL_CHECK} "
                      "ORDER BY started_at DESC LIMIT 1", version["id"])
    stage = "installed" if installed else \
        STAGE_FOR_VERDICT.get(check["verdict"], "needs_review") if check else "imported"
    store.update("skills", version["skill_id"], {"stage": stage, "updated_at": now()})
