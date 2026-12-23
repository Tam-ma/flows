import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import brain_tools as bt  # noqa: E402
import layout  # noqa: E402

RELEASED = "2fcde781b2f6fb9d93cca58116c9efc777b3a16d"


def desktop_file(accepted=("read", "grep", "bash", "forge_read", "git_read"), no_tool_yet=("deploy_production",)) -> bytes:
    return (json.dumps({"schema": "tamma.brain-allowed-tools.v1", "format": 1, "matrix_version": 6, "harness_tools": [],
                        "matrix_actions": [], "accepted_names": sorted(accepted), "no_tool_yet_names": sorted(no_tool_yet)},
                       indent=2) + "\n").encode()


def pin(data: bytes, commit=RELEASED, **more) -> bytes:
    return json.dumps({"schema": bt.SCHEMA, "desktop": {"repository": "Tam-ma/tamma-desktop", "path": bt.PATH,
                                                         "commit": commit, "sha256": hashlib.sha256(data).hexdigest(), **more}}).encode()


def flows_json(released=RELEASED) -> bytes:
    tooling = {"repository": "Tam-ma/tamma-desktop", "released": released}
    return json.dumps({"sources": {"shared": {"path": "shared", "tooling": tooling}, "local": {"path": "local", "tooling": tooling}}}).encode()


def flow(*tools, as_string=False) -> bytes:
    spec = {"stages": [{"stage_id": "look", "kind": "work", "allowed_tools": list(tools)}, {"stage_id": "ok", "kind": "gate"}]}
    return json.dumps({"customProperties": {"tamma:catalogSpec": json.dumps(spec) if as_string else spec}}).encode()


def tree(data=None, **files) -> dict:
    data = desktop_file() if data is None else data
    return {"flows.json": flows_json(), bt.FILE: pin(data), bt.COPY: data, **files}


class BrainStepTools(unittest.TestCase):
    """Desktop resolves a Brain step's allowed_tools by brain-allowed-tools.v1.json's accepted_names
    (tamma-desktop crates/tamma-workflows/src/brain_tools.rs resolve_step_tools at 2fcde781, v0.1.69): any other name,
    no_tool_yet or unknown, stops the step."""

    def test_a_new_version_names_only_tools_the_released_desktop_runs(self):
        base = tree()
        self.assertEqual(bt.problems(base, {**base, "brain/a/1.0.0.json": flow("read", "forge_read")}), [])
        self.assertEqual(bt.problems(base, {**base, "brain/a/1.0.0.json": flow("read", "deploy_production", "teleport")}),
                         ["brain/a/1.0.0.json: step look: allowed_tools names deploy_production, which the released Desktop "
                          f"marks no_tool_yet in {bt.COPY}: the step would stop",
                          "brain/a/1.0.0.json: step look: allowed_tools names teleport, which the released Desktop does not "
                          f"know ({bt.COPY}): the step would stop"])
        self.assertEqual(len(bt.problems(base, {**base, "brain/a/1.0.0.json": flow("teleport", as_string=True)})), 1,
                         "a spec written as a string is read too")
        self.assertEqual(bt.problems(base, {**base, "brain/a/1.0.0.json": flow(3)}),
                         ["brain/a/1.0.0.json: step look: allowed_tools holds a value that is not a name"])

    def test_a_published_version_is_left_as_it_is(self):
        base = tree(**{"brain/a/1.0.0.json": flow("deploy_production")})
        self.assertEqual(bt.problems(base, base), [])
        self.assertEqual(len(bt.problems(base, {**base, "brain/a/1.1.0.json": flow("deploy_production")})), 1)

    def test_only_brain_versions(self):
        base = tree()
        self.assertEqual(bt.problems(base, {**base, "shared/a/1.0.0.json": flow("teleport"), "lite/a/1.0.0.json": flow("teleport")}), [])

    def test_the_copy_is_the_file_pinned_for_the_released_desktop(self):
        data = desktop_file()
        self.assertEqual(bt.problems({}, {**tree(), bt.COPY: desktop_file(accepted=("read",))}),
                         [f"{bt.COPY}: not the file {bt.FILE} pins (its sha256 differs)"])
        self.assertEqual(bt.problems({}, {**tree(), bt.FILE: pin(data, commit="0" * 40)}),
                         [f"{bt.FILE}: desktop.commit is {'0' * 40}, and flows.json releases shared and local flows "
                          f"against {RELEASED}: copy Desktop's file at that commit"])
        self.assertEqual(bt.problems({}, {"brain/a/1.0.0.json": flow("teleport")}), [], "a tree without the pin")
        gone = tree()
        del gone[bt.FILE]
        self.assertEqual(bt.problems(tree(), gone), [f"{bt.FILE} was removed: it says which tools a Brain step may list"])
        missing = tree()
        del missing[bt.COPY]
        self.assertEqual(bt.problems({}, missing), [f"{bt.COPY}: missing"])
        for bad in (b"[]", json.dumps({"schema": bt.SCHEMA, "desktop": None}).encode(), pin(data, extra="x"),
                    json.dumps({"schema": bt.SCHEMA, "desktop": {**json.loads(pin(data))["desktop"], "path": "../x.json"}}).encode()):
            with self.subTest(bad=bad):
                found = bt.problems({}, {**tree(), bt.FILE: bad})
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(f"{bt.FILE}: "), found)
        other = json.dumps({"schema": bt.SCHEMA, "desktop": {**json.loads(pin(data))["desktop"], "repository": "Other/Repo"}}).encode()
        self.assertEqual(bt.problems({}, {**tree(), bt.FILE: other}),
                         [f"{bt.FILE}: desktop.repository is Other/Repo; the file is tamma-desktop's, Tam-ma/tamma-desktop"])
        self.assertEqual(bt.desktop_problems({bt.FILE: other}, Path(".")),
                         [f"{bt.FILE}: desktop.repository is Other/Repo; the file is tamma-desktop's, Tam-ma/tamma-desktop"])
        wrong = json.dumps({"schema": "x"}).encode()
        self.assertEqual(bt.problems({}, {**tree(wrong)}),
                         [f"{bt.COPY}: not tamma.brain-allowed-tools.v1 with accepted_names and no_tool_yet_names, lists of names"])

    def test_at_the_released_commit_the_copy_is_desktops_file(self):
        with tempfile.TemporaryDirectory() as d:
            clone = Path(d)
            self.assertEqual(bt.desktop_problems(tree(), clone), [f"Desktop has no file at {bt.PATH}, which {bt.FILE} pins"])
            (clone / bt.PATH).parent.mkdir(parents=True)
            (clone / bt.PATH).write_bytes(desktop_file())
            self.assertEqual(bt.desktop_problems(tree(), clone), [])
            (clone / bt.PATH).write_bytes(desktop_file(accepted=("read",)))
            self.assertEqual(bt.desktop_problems(tree(), clone), [f"Desktop's file at {bt.PATH} is not the copy {bt.FILE} pins"])

    def test_this_repository(self):
        """The copy is Desktop's file at the pinned release, and every Brain version written after this check came in
        names only tools it runs. Versions published before it are left as they are."""
        head = layout.work_tree(ROOT)
        self.assertEqual(bt.problems(head, head), [])
        self.assertEqual(json.loads(head[bt.FILE])["desktop"]["commit"], json.loads(head["flows.json"])["sources"]["shared"]["tooling"]["released"])
        names = bt.names(head)
        for tool in ("forge_read", "tracker_read", "git_read", "web_fetch", "test_run", "read", "grep", "glob", "bash"):
            with self.subTest(tool=tool):
                self.assertIn(tool, names[0], "v0.1.69 runs it")


if __name__ == "__main__":
    unittest.main()
