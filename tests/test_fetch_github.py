"""A git clone that is stopped partway (its time limit, or the app closing) leaves a half-made folder in the
download cache. The zip fallback must replace it, not unpack inside it, or every later import reuses the
broken copy."""
import io
import os
import shutil
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from skillcheck import targets
from skillcheck.runner import ProcResult, remove_tree

SKILL_MD = "---\nname: tidy\ndescription: Tidies lists.\n---\nSort the list.\n"


def repo_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("tidy-main/SKILL.md", SKILL_MD)
    return buf.getvalue()


class StoppedCloneTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cache = Path(tempfile.mkdtemp(prefix="skillcheck-fetch-"))
        self.addCleanup(remove_tree, self.cache)

    def test_a_stopped_clone_is_replaced_by_the_zip_download(self):
        def stopped_clone(cmd, **kw):
            if "clone" not in cmd:                          # e.g. rev-parse HEAD: no real git here
                return ProcResult(1, "", "not a repository", 0.0)
            dest = Path(cmd[-1])
            (dest / ".git").mkdir(parents=True)
            (dest / "partial.txt").write_text("half", encoding="utf-8")
            pack = dest / ".git" / "pack.idx"           # git marks these read-only
            pack.write_text("x", encoding="utf-8")
            os.chmod(pack, stat.S_IREAD)
            return ProcResult(-1, "", "timed out after 300s", 300.0, timed_out=True)

        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = repo_zip()
        with mock.patch.object(targets, "CACHE_DIR", self.cache), \
                mock.patch.object(targets.shutil, "which", lambda name: "git"), \
                mock.patch.object(targets, "run", stopped_clone), \
                mock.patch.object(targets.urllib.request, "urlopen", lambda *a, **k: response), \
                mock.patch.object(targets, "_gh_api", lambda path: None):
            dest, _meta = targets.fetch_github({"owner": "o", "repo": "tidy", "ref": "", "sub": ""})

        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["SKILL.md"])


if __name__ == "__main__":
    unittest.main()
