"""Which version of a skill is yours, whether a newer one waits for your choice, and the "nothing worth changing" mark.

The mark is written on your version, when Improve found nothing to change in it or you kept it over a new one. It holds
until the skill or skillcheck's own checks change; until then a workflow skips the skill and improving it again needs a
clear yes. A changed skill is a new version, which has no mark. The mark remembers which checks it was made with, so
going back to those checks brings it back. A newer release of an outside scanner is not noticed.
"""
from __future__ import annotations

import hashlib
import json
from functools import cache
from pathlib import Path
from typing import Callable

from .checks import Checks
from .protocol import ApiError
from .settings import Settings
from .stages import restage
from .store import Store, now
from .workspace import Workspace

_PACKAGE = Path(__file__).resolve().parents[1]
_DECIDES = ("scoring.py", "models.py", "recipes.py", "skill_listing.py", "skill_settings.py", "tool_names.py",
            "service/briefs.py", "service/looks.py", "service/marks.py", "service/second_look.py")
CHECK_CODE = (*sorted((_PACKAGE / "adapters").glob("*.py")), *(_PACKAGE / name for name in _DECIDES))
CHECK_OPTIONS = ("llm", "live", "upload", "skip", "llm_model")


@cache
def _code_key() -> str:
    """The checks' own code, as it was when this process started using it. Line endings don't count."""
    h = hashlib.sha256()
    for path in CHECK_CODE:
        h.update(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


class Settled:
    def __init__(self, store: Store, workspace: Workspace, checks: Checks, settings: Settings) -> None:
        self.store = store
        self.workspace = workspace
        self.checks = checks
        self.settings = settings

    def handlers(self, free: Callable[[str], None], changed: Callable[[str], None]) -> dict[str, Callable]:
        """skills.keep and skills.reconsider; `free` refuses while a job holds the skill, `changed` tells the app."""
        def run(action: Callable[[str], None]) -> Callable[[dict], dict]:
            def handle(p: dict) -> dict:
                skill = self.workspace.skill(str(p.get("skill_id") or ""))
                free(skill["id"])
                action(skill["id"])
                changed(skill["id"])
                return self.state(skill["id"])
            return handle
        return {"skills.keep": run(self.keep), "skills.reconsider": run(self.reconsider)}

    # ------------------------------------------------------------------ what is true now
    def checks_key(self) -> str:
        """Identifies the checks a skill would get now: their code, your own checkers, and the settings they use."""
        options = self.settings.check_options({})
        used = {k: sorted(options[k]) if k == "skip" else options[k] for k in CHECK_OPTIONS}
        h = hashlib.sha256(f"{_code_key()}\0{json.dumps(used, sort_keys=True)}".encode())
        folder = Path(self.checks.recipes_dir)
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            h.update(b"\0" + path.name.encode() + b"\0" + path.read_bytes())
        return h.hexdigest()

    def holds(self, version_id: str) -> bool:
        """Whether this version is marked, and nothing the mark rests on has changed."""
        mark = self.workspace.version(version_id)["settled"]
        return bool(mark and mark["checks"] == self.checks_key())

    def refuse(self, version_id: str) -> None:
        if self.holds(version_id):
            raise ApiError("There was nothing worth changing the last time, and nothing has changed since. "
                           "Improve it again only if you mean to.")

    def state(self, skill_id: str, checks_key: str | None = None) -> dict:
        """What the app shows for a skill: `state` is waiting (a new version needs your choice), nothing or kept (the
        mark), or open; `why` says what cleared the mark: skill, checks, installed, or '' if it was never improved."""
        versions = self._versions(skill_id)
        yours, offered = self._yours(skill_id, versions), None
        if yours is None:
            return {"state": "open", "why": "", "yours": None, "offered": None, "at": "", "cost_usd": None,
                    "summary": ""}
        mark, why = yours["settled"], ""
        newest = next(v for v in versions if not v["turned_down_at"])
        if newest["number"] > yours["number"]:
            state, offered = "waiting", newest
        elif mark and mark["checks"] == (checks_key or self.checks_key()):
            state = mark["how"]
            offered = next((v for v in versions if v["id"] == mark.get("turned_down")), None)
        else:
            state, why = "open", self._why_open(yours, mark, versions)
        run = self._run_that_made(offered) if offered else None
        shown = run or self._last_look(yours, versions) or {}
        return {"state": state, "why": why, "yours": self._brief(yours), "offered": self._brief(offered),
                "at": mark["at"] if state in ("nothing", "kept") else shown.get("finished_at") or "",
                "cost_usd": shown.get("cost_usd"), "summary": shown.get("summary") or ""}

    def _versions(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM versions WHERE skill_id = ? ORDER BY number DESC", skill_id)

    def _installed(self, skill_id: str) -> set[str]:
        return {r["version_id"] for r in self.store.all(
            "SELECT version_id FROM installs WHERE skill_id = ? AND removed_at IS NULL", skill_id)}

    def _yours(self, skill_id: str, versions: list[dict]) -> dict | None:
        """The newest version you brought in, installed or had in the skill's own folder. The rest are offers."""
        installed = self._installed(skill_id)
        return next((v for v in versions if not v["turned_down_at"] and (
            v["created_by"] == "import" or not v["parent_id"] or v["in_use_at"] or v["id"] in installed)), None)

    def _why_open(self, yours: dict, mark: dict | None, versions: list[dict]) -> str:
        if mark:
            return "checks"
        if yours["created_by"] != "import" and yours["parent_id"]:
            return "installed"
        return "skill" if self._last_look(yours, versions) else ""

    def _last_look(self, yours: dict, versions: list[dict]) -> dict | None:
        """The last finished Improve run on your version or one before it."""
        ids = [v["id"] for v in versions if v["number"] <= yours["number"]]
        marks = ",".join("?" * len(ids))
        return self.store.one(f"SELECT * FROM makes WHERE from_version_id IN ({marks}) AND status IN "
                              "('done', 'no_change') ORDER BY finished_at DESC, rowid DESC LIMIT 1", *ids)

    def _run_that_made(self, version: dict) -> dict | None:
        return self.store.one("SELECT * FROM makes WHERE to_version_id = ?", version["id"])

    def _brief(self, version: dict | None) -> dict | None:
        if not version:
            return None
        check = self.checks.latest_for_version(version["id"])
        return {"id": version["id"], "number": version["number"], "verdict": check["verdict"] if check else "",
                "scores": check["scores"] if check else None}

    # ------------------------------------------------------------------ what changes it
    def nothing(self, version_id: str, make: dict) -> None:
        """An Improve run read this version and found nothing worth changing."""
        self.store.update("versions", version_id, {"settled": {
            "how": "nothing", "at": make["finished_at"], "checks": self.checks_key()}})

    def keep(self, skill_id: str) -> None:
        """Your version stays; every version offered since is turned down and stops counting as the newest."""
        versions = self._versions(skill_id)
        yours = self._yours(skill_id, versions)
        offers = [v for v in versions if yours and v["number"] > yours["number"] and not v["turned_down_at"]]
        if not yours or not offers:
            raise ApiError("There is no new version waiting for your choice")
        ts = now()
        for v in offers:
            self.store.update("versions", v["id"], {"turned_down_at": ts})
        self.store.update("versions", yours["id"], {"settled": {
            "how": "kept", "at": ts, "checks": self.checks_key(), "turned_down": offers[0]["id"]}})
        self._restage(skill_id)

    def reconsider(self, skill_id: str) -> None:
        """The version you last turned down is offered again."""
        versions = self._versions(skill_id)
        yours = self._yours(skill_id, versions)
        mark = (yours or {}).get("settled") or {}
        if not yours or mark.get("how") != "kept":
            raise ApiError("There is no turned-down version to look at again")
        self.store.update("versions", mark["turned_down"], {"turned_down_at": None})
        self.store.update("versions", yours["id"], {"settled": None})
        self._restage(skill_id)

    def _restage(self, skill_id: str) -> None:
        """Where the skill sits in the workflow follows the version that now counts as its newest."""
        restage(self.store, self.workspace.latest_version(skill_id))
