import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import call_engines as ce  # noqa: E402
import check as cr  # noqa: E402
import features  # noqa: E402
from layout import clean_env, work_tree  # noqa: E402

OLD = {"engine_version": 16, "calls": [
    {"type": "git_action", "since_engine": 9, "keys": [{"key": "push"}]},
    {"type": "tracker_action", "since_engine": 9, "keys": [{"key": "labels.write"}, {"key": "tracker.issue.comment", "since_engine": 14}]},
    {"type": "verify_gate", "since_engine": 9, "checks": ["tests"]}]}
NEW = {"engine_version": 23, "calls": [
    {"type": "forge_action", "since_engine": 21, "keys": [{"key": "forge.pr.comment", "since_engine": 21}, {"key": "plain"}]},
    {"type": "git_action", "since_engine": 9, "keys": [{"key": "push"}, {"key": "merge_pull_request", "since_engine": 18}]},
    {"type": "tracker_action", "since_engine": 9, "keys": [
        {"key": "tracker.issue.comment", "since_engine": 14},
        {"key": "forge.pr.comment", "since_engine": 14, "moved_to": {"type": "forge_action", "engine": 21}},
        {"key": "local_flow.run", "since_engine": 19, "flows": [{"flow": "run.first", "since_engine": 19}, {"flow": "run.later", "since_engine": 25}]}]},
    {"type": "verify_gate", "since_engine": 9}]}
TABLE = ce.combined([OLD, NEW])
PINS = {"released": "a" * 40, "next": "b" * 40, "main": "c" * 40}


def one(kind, engine=9, **key) -> dict:
    """A catalog of one call type, with one key."""
    return {"calls": [{"type": kind, "since_engine": engine, "keys": [key]}]}


def pins(**commits) -> bytes:
    return json.dumps({"sources": {"brain": {"tooling": {"repository": "Tam-ma/tamma", **commits}}}}).encode()


def flow(engine, *calls, after=False, activity=False) -> bytes:
    """A Brain version whose step makes these calls. An engine of None declares none."""
    stages = [{"stage_id": f"s{n}", **({"after": [c]} if after else {"call": c})} for n, c in enumerate(calls)]
    doc = {"definitionId": "alpha", "requires": {} if engine is None else {"engine": engine}, "customProperties": {}}
    if activity:
        doc["root"] = {"activities": [{"type": features.INIT_CATALOG_FLOW, "specJson": {
            "expression": {"type": "Literal", "value": json.dumps({"stages": stages})}}}]}
    else:
        doc["customProperties"]["tamma:catalogSpec"] = {"stages": stages}
    return json.dumps(doc).encode()


def tree(data=None, table=TABLE, commits=PINS) -> dict:
    return {"flows.json": pins(released=PINS["released"], next=PINS["next"]), ce.FILE: ce.table_bytes(commits, table),
            **({"brain/alpha/1.0.0.json": data} if data is not None else {})}


def call(kind, key=None, **params) -> dict:
    return {"type": kind, **({"key": key} if key else {}), **({"params": params} if params else {})}


class Table(unittest.TestCase):
    def test_every_catalog_counts(self):
        self.assertEqual(TABLE["calls"]["forge_action"], {"engine": 21, "keys": {"forge.pr.comment": 21, "plain": 21}})
        self.assertEqual(TABLE["calls"]["tracker_action"]["keys"], {
            "forge.pr.comment": 14, "labels.write": 9, "local_flow.run": 19, "tracker.issue.comment": 14})
        self.assertEqual(TABLE["calls"]["verify_gate"], {"engine": 9, "keys": {}})
        self.assertEqual(TABLE["local_flows"], {"tracker_action": {"local_flow.run": {"run.first": 19, "run.later": 25}}})
        self.assertEqual(TABLE["moved"], {"tracker_action": {"forge.pr.comment": {"type": "forge_action", "engine": 21}}})

    def test_catalogs_that_differ_count_the_higher_engine(self):
        higher = one("git_action", 10, key="push", since_engine=11)
        for order in ([OLD, higher], [higher, OLD]):
            self.assertEqual(ce.combined(order)["calls"]["git_action"], {"engine": 10, "keys": {"push": 11}})

    def test_catalogs_that_differ_on_a_move_count_the_earlier_one(self):
        """From there on one of them refuses the old type."""
        sooner = one("tracker_action", key="forge.pr.comment", since_engine=14, moved_to={"type": "forge_action", "engine": 20})
        for order in ([NEW, sooner], [sooner, NEW]):
            self.assertEqual(ce.combined(order)["moved"]["tracker_action"]["forge.pr.comment"], {"type": "forge_action", "engine": 20})
        with self.assertRaises(ce.Invalid):
            ce.combined([NEW, one("tracker_action", key="forge.pr.comment", since_engine=14, moved_to={"type": "git_action", "engine": 21})])

    def test_a_type_or_a_catalog_without_an_engine_is_refused(self):
        for bad in ({}, {"calls": []}, {"calls": [{"type": "git_action", "keys": [{"key": "push"}]}]},
                    {"calls": [{"type": "git_action", "since_engine": 9, "keys": [{"key": "push", "since_engine": "x"}]}]},
                    one("git_action", key="push", moved_to={"type": "x_action"}), one("git_action", key="push", moved_to={"engine": 21})):
            with self.subTest(bad=bad), self.assertRaises(ce.Invalid):
                ce.combined([bad])


class Calls(unittest.TestCase):
    def fails(self, data, **kw):
        failed, notes = ce.problems({}, tree(data, **kw))
        self.assertEqual(notes, [])
        return [f.split(": ", 1)[1] for f in failed]

    def test_the_engine_of_each_call(self):
        for c, need in ((call("git_action", "push"), 9), (call("git_action", "merge_pull_request"), 18),
                        (call("tracker_action", "tracker.issue.comment"), 14), (call("forge_action", "forge.pr.comment"), 21),
                        (call("verify_gate"), 9)):
            for where in ({}, {"after": True}, {"activity": True}):
                with self.subTest(call=c, where=where):
                    name = " ".join(c[k] for k in ("type", "key") if k in c)
                    self.assertEqual(self.fails(flow(f">={need - 1}", c, **where)), [
                        f"uses the call {name}, from engine {need}; its requires.engine is >={need - 1}"])
                    self.assertEqual(self.fails(flow(f">={need}", c, **where)), [])

    def test_a_key_without_an_engine_takes_its_types(self):
        for c, need in ((call("forge_action", "plain"), 21), (call("tracker_action", "labels.write"), 9)):
            self.assertEqual(len(self.fails(flow(f">={need - 1}", c))), 1)
            self.assertEqual(self.fails(flow(f">={need}", c)), [])

    def test_a_shared_flow_a_call_runs(self):
        later = call("tracker_action", "local_flow.run", flow="run.later")
        self.assertEqual(self.fails(flow(">=24", later)), [
            "uses the call tracker_action local_flow.run of run.later, from engine 25; its requires.engine is >=24"])
        self.assertEqual(self.fails(flow(">=25", later)), [])
        self.assertEqual(self.fails(flow(">=19", call("tracker_action", "local_flow.run", flow="run.first"))), [])

    def test_any_key_with_shared_flows_needs_the_flows_engine(self):
        table = ce.combined([NEW, one("x_action", key="go", flows=[{"flow": "run.other", "since_engine": 24}])])
        c = call("x_action", "go", flow="run.other")
        self.assertEqual(self.fails(flow(">=23", c), table=table), [
            "uses the call x_action go of run.other, from engine 24; its requires.engine is >=23"])
        self.assertEqual(self.fails(flow(">=24", c), table=table), [])
        # a flow of another key is not one of this key
        self.assertEqual(len(self.fails(flow(">=99", call("x_action", "go", flow="run.first")), table=table)), 1)

    def test_a_key_that_moved_is_refused_under_its_old_type(self):
        """As tamma's OldCallProblems: from the engine it moved in, not before."""
        old, new = call("tracker_action", "forge.pr.comment"), call("forge_action", "forge.pr.comment")
        for where in ({}, {"after": True}, {"activity": True}):
            self.assertEqual(self.fails(flow(">=20", old, **where)), [])
            for have in (21, 23):
                self.assertEqual(self.fails(flow(f">={have}", old, **where)), [
                    "uses the call tracker_action forge.pr.comment, which is a forge_action from engine 21 on; "
                    f"its requires.engine is >={have}"])
            self.assertEqual(self.fails(flow(">=21", new, **where)), [])

    def test_the_real_keys_that_moved(self):
        table = json.loads((ROOT / ce.FILE).read_bytes())
        for key, kind in (("forge.pr.comment", "forge_action"), ("forge.pr.review.comment", "forge_action"), ("git.branch.delete.local", "git_action")):
            with self.subTest(key=key):
                self.assertEqual(len(ce.version_problems(json.loads(flow(">=21", call("tracker_action", key))), table)), 1)
                self.assertEqual(ce.version_problems(json.loads(flow(">=20", call("tracker_action", key))), table), [])
                self.assertEqual(ce.version_problems(json.loads(flow(">=21", call(kind, key))), table), [])

    def test_every_call_of_one_after_counts(self):
        low, high = call("git_action", "push"), call("forge_action", "plain")
        for order in ([low, high], [high, low]):
            doc = json.loads(flow(">=9", low, after=True))
            doc["customProperties"]["tamma:catalogSpec"]["stages"][0]["after"] = order
            self.assertEqual(self.fails(json.dumps(doc).encode()), ["uses the call forge_action plain, from engine 21; its requires.engine is >=9"])

    def test_every_spec_of_a_version_counts(self):
        low, high = call("git_action", "push"), call("forge_action", "plain")
        for prop, activity in ((low, high), (high, low)):
            doc = json.loads(flow(">=9", activity, activity=True))
            doc["customProperties"] = json.loads(flow(">=9", prop))["customProperties"]
            self.assertEqual(self.fails(json.dumps(doc).encode()), ["uses the call forge_action plain, from engine 21; its requires.engine is >=9"])

    def test_engines_are_read_as_tamma_reads_them(self):
        c = call("tracker_action", "tracker.issue.comment")
        self.assertEqual(self.fails(flow(">=13.1", c)), [])  # takes 14
        self.assertEqual(self.fails(flow(None, c)), ["uses the call tracker_action tracker.issue.comment, from engine 14; its requires.engine is >=1"])

    def test_every_call_that_is_too_new_is_named_once(self):
        got = self.fails(flow(">=9", call("git_action", "merge_pull_request"), call("git_action", "merge_pull_request"), call("forge_action", "plain")))
        self.assertEqual(len(got), 2)

    def test_a_call_no_catalog_has_is_never_no_requirement(self):
        for c, name in ((call("git_action", "gone"), "git_action gone"), (call("new_action", "x"), "new_action x"),
                        (call("git_action"), "git_action"), (call("git_action", "Not a key {{x}}"), "a stage makes"),
                        (call("tracker_action", "local_flow.run", flow="run.gone"), "tracker_action local_flow.run of run.gone"),
                        (call("tracker_action", "local_flow.run"), "tracker_action local_flow.run")):
            with self.subTest(call=c):
                got = self.fails(flow(">=99", c))
                self.assertEqual(len(got), 1)
                self.assertIn(name, got[0])
                self.assertNotIn("{{", got[0])

    def test_a_published_version_is_a_note(self):
        head = tree(flow(">=9", call("forge_action", "plain")))
        failed, notes = ce.problems(head, head)
        self.assertEqual((failed, notes), ([], ["brain/alpha/1.0.0.json: uses the call forge_action plain, from engine 21; "
                                                "its requires.engine is >=9 (published)"]))


class File(unittest.TestCase):
    def test_it_is_for_the_pins(self):
        moved = {**tree(), "flows.json": pins(released="d" * 40, next=PINS["next"])}
        self.assertEqual(ce.problems({}, moved)[0], [f"{ce.FILE} is not for the released commit in flows.json: run tools/call_engines.py"])
        gone = {**tree(), "flows.json": pins(released=PINS["released"])}
        self.assertEqual(ce.problems({}, gone)[0], [f"{ce.FILE} is not for the next commit in flows.json: run tools/call_engines.py"])
        self.assertEqual(ce.problems({}, tree()), ([], []))

    def test_it_is_as_the_tool_writes_it(self):
        for bad in (b"x", b"[]", b'{"schema": "x"}', tree()[ce.FILE].replace(b'"keys"', b'"kyes"'), tree()[ce.FILE].replace(b": 21", b': "21"'),
                    tree()[ce.FILE] + b"\n"):
            with self.subTest(bad=bad[:20]):
                got = ce.problems({}, {**tree(flow(">=9", call("forge_action", "plain"))), ce.FILE: bad})[0]
                self.assertEqual(got, [f"{ce.FILE} is not as tools/call_engines.py writes it"])

    def test_it_names_whole_commits(self):
        for bad in ("c" * 39, "c" * 41, "main", "C" * 40):
            with self.subTest(bad=bad), self.assertRaises(ce.Invalid):
                ce.read(ce.table_bytes({**PINS, "main": bad}, TABLE))
        self.assertEqual(ce.read(ce.table_bytes(PINS, TABLE))["tamma"]["commits"], PINS)

    def test_it_is_not_removed(self):
        without = {k: v for k, v in tree().items() if k != ce.FILE}
        self.assertEqual(len(ce.problems(tree(), without)[0]), 1)
        self.assertEqual(ce.problems({}, without), ([], []))  # a made-up tree

    def test_the_real_one(self):
        """The table here is for the pins. What a published version does is a note, here as in check.py: tamma may drop
        a call that one makes."""
        here = work_tree(ROOT)
        self.assertEqual(ce.problems(here, here)[0], [])

    def test_the_structure_check_runs_it(self):
        self.assertIn(ce.FILE, cr.CHECKER)
        self.assertIn("tools/call_engines.py", cr.CHECKER)
        with unittest.mock.patch.object(cr.call_engines, "problems", return_value=(["XX too low"], ["YY note"])), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cr.main(["--structure-only", "--base", "HEAD"]), 1)
        self.assertIn("FAIL  XX too low", err.getvalue())
        self.assertIn("note  YY note", err.getvalue())


class Tamma(unittest.TestCase):
    """Compared with tamma's own catalogs, where there is a clone: the product check, and TAMMA_DIR here."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clone = Path(tmp.name)
        self.git("init", "-q")

    def git(self, *args) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
                              cwd=self.clone, env=clean_env(), check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, catalog) -> str:
        f = self.clone / ce.PATH
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(catalog), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def head(self, table=TABLE, **commits) -> dict:
        return {"flows.json": pins(released=commits["released"], next=commits["next"]), ce.FILE: ce.table_bytes(commits, table)}

    def test_the_table_is_what_its_commits_say(self):
        old, new = self.commit(OLD), self.commit(NEW)
        at = {"released": old, "next": new, "main": new}
        self.assertEqual(ce.tamma_problems(self.head(**at), self.clone, new), ([], []))
        for table, said in ((ce.combined([OLD]), "it lacks forge_action, forge_action forge.pr.comment"),
                            ({**TABLE, "local_flows": {"tracker_action": {"local_flow.run": {"run.first": 19}}}},
                             "it lacks tracker_action local_flow.run of run.later"),
                            ({**TABLE, "moved": {}}, "it lacks tracker_action forge.pr.comment moved to forge_action"),
                            (ce.combined([OLD, NEW, {"calls": [{"type": "git_action", "since_engine": 9, "keys": [{"key": "more"}]}]}]),
                             "no catalog has git_action more"),
                            (ce.combined([OLD, NEW, {"calls": [{"type": "git_action", "since_engine": 9, "keys": [{"key": "push", "since_engine": 12}]}]}]),
                             "git_action push is from engine 9, not 12")):
            with self.subTest(said=said):
                failed, _ = ce.tamma_problems(self.head(table, **at), self.clone, new)
                self.assertEqual(len(failed), 1)
                self.assertIn(said, failed[0])

    def test_a_later_main_is_a_note(self):
        old, new = self.commit(OLD), self.commit(NEW)
        later = self.commit({"calls": NEW["calls"] + [{"type": "x_action", "since_engine": 24, "keys": [{"key": "y"}]}]})
        failed, notes = ce.tamma_problems(self.head(released=old, next=new, main=new), self.clone, later)
        self.assertEqual(failed, [])
        self.assertEqual(notes, [f"{ce.FILE}: tamma's main {later[:12]} differs: it lacks x_action, x_action y; run tools/call_engines.py to take that in"])

    def test_a_catalog_that_cannot_be_read_fails(self):
        old = self.commit(OLD)
        for commits, main in (({"released": old, "next": "0" * 40, "main": old}, old), ({"released": old, "next": old, "main": old}, "0" * 40)):
            failed, _ = ce.tamma_problems(self.head(ce.combined([OLD]), **commits), self.clone, main)
            self.assertEqual(len(failed), 1)
            self.assertIn("000000000000", failed[0])

    def test_the_tool_writes_it(self):
        old, new = self.commit(OLD), self.commit(NEW)
        self.assertEqual(ce.written(pins(released=old, next=old), self.clone, new), ce.table_bytes({"released": old, "next": old, "main": new}, TABLE))
        self.assertEqual(ce.written(pins(released=old), self.clone, new), ce.table_bytes({"released": old, "main": new}, TABLE))

    def test_the_real_table_at_each_pin(self):
        clone = os.environ.get("TAMMA_DIR")
        if not clone:
            self.skipTest("TAMMA_DIR names no tamma clone")
        head = work_tree(ROOT)
        failed, _ = ce.tamma_problems(head, Path(clone), json.loads(head[ce.FILE])["tamma"]["commits"]["main"])
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
