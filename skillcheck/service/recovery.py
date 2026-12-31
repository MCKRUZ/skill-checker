"""Settle work a previous engine left unfinished. Jobs live in memory, so when the engine stops (the window
closed, a crash, a restart) every row it had marked running is orphaned. Run once at startup, before any job."""
from __future__ import annotations

from .checks import FULL_CHECK, STAGE_FOR_VERDICT
from .store import Store, now
from .workspace import Workspace
from ..runner import remove_tree

INTERRUPTED = "Interrupted: the engine stopped while this was running"
WORKING_STAGES = ("checking", "improving")


def recover(store: Store, workspace: Workspace) -> None:
    ts = now()
    for row in store.all("SELECT id FROM checks WHERE status = 'running'"):
        store.update("checks", row["id"], {"status": "interrupted", "finished_at": ts})
    for row in store.all("SELECT id FROM makes WHERE status = 'running'"):
        store.update("makes", row["id"], {"status": "error", "error": INTERRUPTED, "finished_at": ts})
    for row in store.all("SELECT id FROM trials WHERE status = 'running'"):
        store.update("trials", row["id"], {"status": "error", "error": INTERRUPTED, "finished_at": ts})
    for row in store.all("SELECT id FROM pipelines WHERE status = 'running'"):
        store.update("pipelines", row["id"], {"status": "cancelled", "finished_at": ts})
    placeholders = ",".join("?" * len(WORKING_STAGES))
    for skill in store.all(f"SELECT id FROM skills WHERE stage IN ({placeholders})", *WORKING_STAGES):
        check = store.one("SELECT c.verdict FROM checks c JOIN versions v ON v.id = c.version_id "
                          f"WHERE v.skill_id = ? AND v.turned_down_at IS NULL AND c.status = 'done' AND {FULL_CHECK} "
                          "ORDER BY v.number DESC, c.started_at DESC LIMIT 1", skill["id"])
        stage = STAGE_FOR_VERDICT.get(check["verdict"], "needs_review") if check else "imported"
        store.update("skills", skill["id"], {"stage": stage, "updated_at": ts})
    for scratch in workspace.root.glob("*/scratch"):
        remove_tree(scratch)
    remove_tree(workspace.root / "_new")
