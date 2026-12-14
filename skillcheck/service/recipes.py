"""The Tool recipes page: list, validate, save and delete recipe files in `<home>/recipes/`.

Recipes run programs on this computer, so they only come from this folder: written here by the user, or copied
in by hand. The app never fetches one from the internet.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..adapters import ALL_ADAPTERS
from ..recipes import ID, RecipeError, load_recipes, parse_recipe
from .makers import BUILTIN_MAKERS
from .protocol import ApiError

TEMPLATES = [
    {"title": "Checker that prints SARIF", "recipe": {
        "id": "my-sarif-scanner", "name": "My SARIF scanner", "role": "checker", "kind": "security",
        "description": "What this scanner looks for.",
        "command": ["my-scanner", "scan", "{skill_dir}", "--format", "sarif"],
        "parse": {"format": "sarif"}}},
    {"title": "Checker that prints JSON", "recipe": {
        "id": "my-json-linter", "name": "My JSON linter", "role": "checker", "kind": "quality",
        "command": ["my-linter", "--json", "{skill_md}"],
        "parse": {"format": "json", "findings": "issues",
                  "fields": {"title": "message", "severity": "level", "file": "path", "line": "line",
                             "rule": "code"},
                  "severity_map": {"E": "high", "W": "medium", "I": "info"}, "score": "score"}}},
    {"title": "Checker that passes or fails", "recipe": {
        "id": "my-validator", "name": "My validator", "role": "checker", "kind": "quality",
        "command": ["my-validator", "{skill_dir}"],
        "parse": {"format": "exit_code", "fail_codes": [1], "severity": "high",
                  "title": "My validator rejects this skill"}}},
    {"title": "Maker", "recipe": {
        "id": "my-maker", "name": "My maker", "role": "maker",
        "description": "Edits the skill in {workdir}; the brief with the findings arrives on stdin.",
        "command": ["my-maker", "--in-place", "{workdir}"], "timeout": 900}},
]


class Recipes:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def list(self) -> dict:
        recipes, errors = load_recipes(self.folder)
        return {"folder": str(self.folder),
                "recipes": [{**r.to_dict(), "path": r.path,
                             "text": Path(r.path).read_text(encoding="utf-8")} for r in recipes],
                "errors": errors}

    def templates(self) -> list[dict]:
        return [{"title": t["title"], "text": json.dumps(t["recipe"], indent=2)} for t in TEMPLATES]

    def save(self, text: str) -> dict:
        try:
            recipe = parse_recipe(json.loads(text))
        except json.JSONDecodeError as e:
            raise ApiError(f"Not valid JSON: {e}") from None
        except RecipeError as e:
            raise ApiError(f"Recipe not saved: {e}") from None
        taken = {cls.id for cls in ALL_ADAPTERS} | {m.id for m in BUILTIN_MAKERS}
        if recipe.id in taken:
            raise ApiError(f"{recipe.id} is a built-in tool; pick another id")
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{recipe.id}.json"
        others = [r for r in load_recipes(self.folder)[0] if r.id == recipe.id and Path(r.path) != path]
        if others:
            raise ApiError(f"{others[0].path} already uses the id {recipe.id}")
        path.write_text(json.dumps(json.loads(text), indent=2) + "\n", encoding="utf-8")
        return {**recipe.to_dict(), "path": str(path)}

    def delete(self, recipe_id: str) -> dict:
        if not ID.match(recipe_id):
            raise ApiError("Invalid recipe id")
        matches = [r for r in load_recipes(self.folder)[0] if r.id == recipe_id]
        if not matches:
            raise ApiError(f"No recipe {recipe_id}")
        path = Path(matches[0].path)
        if self.folder.resolve() not in path.resolve().parents:
            raise ApiError("That recipe is not in the recipes folder")
        path.unlink()
        return {"deleted": recipe_id}
