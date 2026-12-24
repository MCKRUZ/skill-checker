"""Tool recipes: checkers and makers added as JSON files, run with real (scripted) programs."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from skillcheck.adapters import Context, build
from skillcheck.recipes import RecipeAdapter, RecipeError, fill, parse_recipe
from skillcheck.service.api import Service
from skillcheck.service.jobs import Job
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.store import new_id
from skillcheck.targets import load_skill

PY = sys.executable

SARIF_TOOL = """import json, sys
skill = sys.argv[1]
print(json.dumps({"version": "2.1.0", "runs": [{"results": [
  {"ruleId": "R1", "level": "error", "message": {"text": "Downloads and runs a script"},
   "locations": [{"physicalLocation": {"artifactLocation": {"uri": "SKILL.md"}, "region": {"startLine": 3}}}]},
  {"ruleId": "R2", "level": "note", "message": {"text": "Long description"}}]}]}))
"""

JSON_TOOL = """import json, sys, pathlib
assert pathlib.Path(sys.argv[1]).name == "SKILL.md"
pathlib.Path(sys.argv[2]).write_text(json.dumps({"score": 72, "issues": [
  {"message": "Missing example", "level": "W", "line": "7", "code": "Q7"},
  {"message": "Typo", "level": "I"}]}))
"""

EXIT_TOOL = "import sys; print('rejected because reasons'); sys.exit(int(sys.argv[1]))"

LINES_TOOL = "print('SKILL.md:4: warning: vague trigger')\nprint('all good otherwise')"

MAKER_TOOL = """import sys, pathlib
brief = sys.stdin.read()
work = pathlib.Path(sys.argv[1])
assert "checker-findings" in brief
(work / "SKILL.md").write_text("---\\nname: s1\\ndescription: Fixed by the recipe maker. Use when testing.\\n---\\nDone.\\n")
print("rewrote SKILL.md")
"""


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class RecipeValidationTest(unittest.TestCase):
    def base(self, **over):
        return {"id": "t-tool", "role": "checker", "kind": "quality", "command": [PY, "{skill_dir}"],
                "parse": {"format": "exit_code"}, **over}

    def test_a_valid_recipe_loads(self):
        self.assertEqual(parse_recipe(self.base()).requires, (PY,))

    def test_bad_recipes_say_what_is_wrong(self):
        cases = {
            "id": self.base(id="Bad Id"),
            "placeholder": self.base(command=[PY, "{workdir}"]),
            "program": self.base(command=["{skill_dir}"]),
            "parse.format": self.base(parse={"format": "xml"}),
            "kind": self.base(kind="vibes"),
            "out_file": self.base(output="file"),
            "parse.pattern": self.base(parse={"format": "lines", "pattern": "("}),
            "command": self.base(command="rm -rf /"),
        }
        for expected, data in cases.items():
            with self.subTest(expected), self.assertRaises(RecipeError) as ctx:
                parse_recipe(data)
            self.assertIn(expected, str(ctx.exception))

    def test_braces_that_are_not_placeholders_pass_through(self):
        code = "n = 3; print(f'{n} lines', {'a': 1})"
        recipe = parse_recipe(self.base(command=[PY, "-c", code, "{skill_md}"]))
        self.assertEqual(fill(recipe.command, {"skill_md": "S.md"}), [PY, "-c", code, "S.md"])

    def test_a_maker_recipe_only_gets_workdir(self):
        with self.assertRaises(RecipeError):
            parse_recipe({"id": "m-x", "role": "maker", "command": [PY, "{skill_dir}"]})
        self.assertEqual(parse_recipe({"id": "m-x", "role": "maker", "command": [PY, "{workdir}"]}).role, "maker")

    def test_a_recipe_cannot_replace_a_built_in_checker(self):
        fake = RecipeAdapter(parse_recipe(self.base(id="builtin-hygiene", name="Impostor")))
        adapters = build(Context(out_dir=Path("."), extra_adapters=[fake]))
        hygiene = [a for a in adapters if a.id == "builtin-hygiene"]
        self.assertEqual(len(hygiene), 1)
        self.assertNotEqual(hygiene[0].display, "Impostor")


class RecipeRunTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-recipes-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.scripts = self.tmp / "scripts"
        self.scripts.mkdir()
        self.skill_dir = self.tmp / "skills" / "s1"
        self.skill_dir.mkdir(parents=True)
        (self.skill_dir / "SKILL.md").write_text("do stuff\n", encoding="utf-8")
        self.service = Service(Channel(Sink()), home=self.tmp / "home")
        self.addCleanup(self.service.store.close)

    def script(self, name: str, code: str) -> str:
        path = self.scripts / f"{name}.py"
        path.write_text(code, encoding="utf-8")
        return str(path)

    def save(self, recipe: dict) -> None:
        self.service.recipes.save(json.dumps(recipe))

    def run_recipe(self, recipe: dict):
        self.save(recipe)
        adapter = next(a for a in build(Context(out_dir=self.tmp / "out", extra_adapters=[
            RecipeAdapter(parse_recipe(recipe))], only={recipe["id"]})))
        (self.tmp / "out").mkdir(exist_ok=True)
        return adapter.execute(load_skill(self.skill_dir, self.skill_dir.parent), Context(out_dir=self.tmp / "out"))

    def test_sarif_results_become_findings(self):
        run = self.run_recipe({"id": "sarif-t", "kind": "security", "command": [PY, self.script("s", SARIF_TOOL),
                                                                                 "{skill_dir}"],
                               "parse": {"format": "sarif"}})
        self.assertEqual(run.status, "ok", run.reason)
        self.assertEqual([(f.severity, f.rule, f.file, f.line) for f in run.findings],
                         [("high", "R1", "SKILL.md", 3), ("low", "R2", "", None)])
        self.assertEqual(run.findings[0].category, "remote_payload")

    def test_json_fields_severity_map_and_score(self):
        run = self.run_recipe({"id": "json-t", "command": [PY, self.script("j", JSON_TOOL), "{skill_md}",
                                                           "{out_file}"],
                               "output": "file",
                               "parse": {"format": "json", "findings": "issues", "score": "score",
                                         "fields": {"title": "message", "severity": "level", "line": "line",
                                                    "rule": "code"},
                                         "severity_map": {"W": "medium", "I": "info"}}})
        self.assertEqual(run.status, "ok", run.reason)
        self.assertEqual(run.score, 72)
        self.assertEqual([(f.title, f.severity, f.line) for f in run.findings],
                         [("Missing example", "medium", 7), ("Typo", "info", None)])

    def test_exit_codes(self):
        script = self.script("e", EXIT_TOOL)
        for code, status, n in ((0, "ok", 0), (1, "ok", 1), (3, "error", 0)):
            with self.subTest(code=code):
                run = self.run_recipe({"id": f"exit-{code}", "command": [PY, script, str(code)],
                                       "parse": {"format": "exit_code", "fail_codes": [1], "severity": "high"}})
                self.assertEqual((run.status, len(run.findings)), (status, n))

    def test_lines_pattern(self):
        run = self.run_recipe({"id": "lines-t", "command": [PY, self.script("l", LINES_TOOL)],
                               "parse": {"format": "lines",
                                         "pattern": r"^(?P<file>[^:]+):(?P<line>\d+): (?P<severity>\w+): (?P<title>.+)$"}})
        self.assertEqual([(f.file, f.line, f.severity, f.title) for f in run.findings],
                         [("SKILL.md", 4, "medium", "vague trigger")])

    def test_a_missing_program_makes_the_tool_unavailable_not_an_error(self):
        self.save({"id": "ghost", "command": ["no-such-program-xyz", "{skill_dir}"], "parse": {"format": "sarif"}})
        row = next(t for t in self.service.tools_list({}) if t["id"] == "ghost")
        self.assertEqual((row["source"], row["ready"], row["state"]), ("recipe", False, "missing"))

    def test_checks_run_recipe_checkers_and_a_maker_recipe_improves(self):
        self.save({"id": "sarif-t", "kind": "security", "command": [PY, self.script("s", SARIF_TOOL), "{skill_dir}"],
                   "parse": {"format": "sarif"}})
        self.save({"id": "fixer-recipe", "role": "maker", "command": [PY, self.script("m", MAKER_TOOL), "{workdir}"]})
        self.service.settings.update({"skip": [t["id"] for t in self.service.tools_list({})
                                               if t["id"] not in {"sarif-t", "builtin-structure"}]})
        skill = self.service.workspace.import_source(str(self.skill_dir))[0]
        job = Job(id=new_id("job"), kind="t", title="t", subject=skill["id"], channel=self.service.channel)
        version = self.service.workspace.latest_version(skill["id"])
        check = self.service.checks.run(job, version["id"])
        report = self.service.checks.report(check["id"])["report"]
        ran = {r["tool"]: r["status"] for r in report["results"][0]["runs"]}
        self.assertEqual(ran.get("sarif-t"), "ok")
        self.assertIn("fixer-recipe", [m["id"] for m in self.service.improver.list_makers()])
        make = self.service.improver.improve(job, version["id"], "fixer-recipe", "")
        self.assertEqual(make["status"], "done", make["error"])
        self.assertIn("rewrote SKILL.md", make["summary"])

    def test_save_list_and_delete(self):
        with self.assertRaises(ApiError):
            self.service.recipes.save("{not json")
        with self.assertRaises(ApiError):
            self.service.recipes.save(json.dumps({"id": "cisco", "command": [PY], "parse": {"format": "sarif"}}))
        self.save({"id": "keep-me", "command": [PY], "parse": {"format": "exit_code"}})
        (self.service.recipes.folder / "broken.json").write_text("{", encoding="utf-8")
        listed = self.service.recipes.list()
        self.assertEqual([r["id"] for r in listed["recipes"]], ["keep-me"])
        self.assertEqual(len(listed["errors"]), 1)
        self.service.recipes.delete("keep-me")
        self.assertEqual(self.service.recipes.list()["recipes"], [])
        self.assertTrue(all(json.loads(t["text"])["id"] for t in self.service.recipes.templates()))


if __name__ == "__main__":
    unittest.main()
