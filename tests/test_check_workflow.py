"""The rules check.yml keeps: what a PR's jobs may do, which caches they read and write, and that `ok` hears from every
part of the check.

The job and step conditions are evaluated, not matched as text: `evaluate` reads the part of GitHub's expression
language the file uses, and `runs` applies GitHub's rule that a condition without a status function also needs the
earlier jobs (or steps) to have succeeded.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from test_ci_setup import active, jobs  # noqa: E402
import ci_report  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / ".github/workflows/check.yml").read_text(encoding="utf-8")
JOBS = jobs("check.yml")
BRAIN_PARTS = [{"n": 0, "tier": "brain", "main": "m" * 40, "part": "tests"},
               *({"n": 1 + k, "tier": "brain", "main": "m" * 40, "part": f"{k}/6", "shard": k} for k in range(6))]
LITE = json.dumps([{"n": 7, "tier": "lite", "main": "l" * 40}])


# --- the workflow file ---------------------------------------------------------------------------------------------

def steps(job: str) -> list[str]:
    """A job's steps, each as its active text."""
    return re.split(r"^      - ", JOBS[job].split("\n    steps:\n", 1)[1], flags=re.M)[1:]


def field(text: str, name: str, indent: int) -> str | None:
    m = re.search(rf"(?:^|\n){' ' * indent}{name}: (.+)", text)
    return m and m[1].strip()


def block(text: str, name: str, indent: int) -> dict[str, str]:
    """The `name:` mapping at this indent (or a step's first line), as key: raw value."""
    m = re.search(rf"(?:^|\n{' ' * indent}){name}:\n((?:{' ' * (indent + 2)}\S.*\n?)+)", text)
    return dict(line.strip().split(": ", 1) for line in m[1].splitlines()) if m else {}


def needs(job: str) -> list[str]:
    raw = field(JOBS[job], "needs", 4) or ""
    return [n.strip() for n in raw.strip("[]").split(",") if n.strip()]


def step_if(step: str) -> str | None:
    return field(step, "if", 0) or field(step, "if", 8)


def key(step: str) -> str | None:
    return field(step, "key", 10)


def script(step: str) -> str:
    m = re.search(r"run: \|\n((?: {10}.*\n?|\n)+)", step)
    return "\n".join(line[10:] for line in m[1].splitlines()) if m else field(step, "run", 8)


# --- GitHub's expressions --------------------------------------------------------------------------------------------

TOKEN = re.compile(r"\s*(?:('(?:[^']|'')*')|(&&|\|\||==|!=|!|\(|\)|,|\[\d+\])|(\.[\w-]+)|([A-Za-z_][\w.*-]*))")
STATUS = re.compile(r"\b(success|failure|cancelled|always)\(")


def unwrap(value: str) -> str | None:
    """The expression of a `${{ ... }}` value; None for a literal."""
    m = re.fullmatch(r"\$\{\{\s*(.+?)\s*\}\}", value.strip())
    return m and m[1]


def evaluate(expr: str, context: dict, success: bool = True):
    def lookup(path: str):
        if "*" in path:
            pattern = re.escape(path).replace(r"\*", r"[^.]+")
            return [v for k, v in context.items() if re.fullmatch(pattern, k)]
        return context.get(path, "")
    functions = {"success": lambda: success and not context.get("cancelled"), "failure": lambda: not success,
                 "cancelled": lambda: bool(context.get("cancelled")), "always": lambda: True,
                 "contains": lambda seq, item: item in seq, "fromJSON": json.loads}
    out, pos = [], 0
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            if expr[pos:].strip():
                raise ValueError(f"cannot read {expr[pos:]!r}")
            break
        pos = m.end()
        literal, op, attr, name = m.groups()
        if literal:
            out.append(repr(literal[1:-1].replace("''", "'")))
        elif op:
            out.append({"&&": " and ", "||": " or ", "!": " not "}.get(op, op))
        elif attr:
            out.append(f"[{attr[1:]!r}]")
        elif expr[pos:].lstrip().startswith("("):
            out.append(f"F[{name!r}]")
        else:
            out.append(f"C({name!r})")
    return eval("".join(out), {"F": functions, "C": lookup})  # noqa: S307: our own workflow file


def condition(expr: str | None, context: dict, success: bool) -> bool:
    expr = unwrap(expr) or expr if expr else "success()"
    if not STATUS.search(expr):
        expr = f"success() && ({expr})"
    return bool(evaluate(expr, context, success))


def job_runs(job: str, context: dict) -> bool:
    """Whether the job runs, by its `if` and the results of the jobs it needs (needs.<job>.result in context)."""
    return condition(field(JOBS[job], "if", 4), context, all(context.get(f"needs.{n}.result") == "success" for n in needs(job)))


def env_of(job: str, context: dict, step: str | None = None) -> dict:
    env = {}
    for source in (block(JOBS[job], "env", 4), block(step, "env", 8) if step else {}):
        for name, raw in source.items():
            e = unwrap(raw)
            env[name] = raw if e is None else evaluate(e, {**context, **{f"env.{k}": v for k, v in env.items()}})
    return {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in env.items()}


def step_runs(job: str, step: str, context: dict) -> bool:
    env = env_of(job, context)
    return condition(step_if(step), {**context, **{f"env.{k}": v for k, v in env.items()}}, True)


def scenario(event="workflow_dispatch", ref="refs/heads/main", part="0/6", steps_say="", products="[]", **results) -> dict:
    """A run: its event and ref, the results of the jobs (all passed unless named), and what earlier steps output."""
    context = {"github.event_name": event, "github.ref": ref, "github.sha": "s" * 40, "github.run_id": "1",
               "github.run_attempt": "1", "github.event.pull_request.number": "7" if event == "pull_request" else "",
               "matrix.part": part, "matrix.shard": part.split("/")[0] if "/" in part else "", "matrix.n": "1",
               "matrix.main": "m" * 40, "matrix.tier": "lite",
               "needs.structure.outputs.brain": json.dumps(BRAIN_PARTS), "needs.structure.outputs.jobs": json.dumps(BRAIN_PARTS),
               "needs.structure.outputs.products": products, "needs.structure.outputs.windows": "false",
               "needs.brain-runners.outputs.main": "p" * 40, "needs.brain-runners.outputs.skip": "false"}
    for job in JOBS:
        context[f"needs.{job}.result"] = "success"
    context["needs.windows.result"] = "skipped"
    context["needs.product.result"] = "skipped"
    for name, result in results.items():
        if name == "cancelled":
            context["cancelled"] = result
        else:
            context[f"needs.{name.replace('_', '-')}.result"] = result
    for job in JOBS:
        for step in steps(job):
            for ref_ in re.findall(r"steps\.([\w-]+\.outputs\.[\w-]+)", step):
                context.setdefault(f"steps.{ref_}", steps_say)
    return context


def main_only_writes() -> list[tuple[str, str]]:
    """(job, step) of each step that writes what runs of main read: their caches, the pointer, the weekly markers."""
    found = []
    for job in JOBS:
        for step in steps(job):
            k = key(step) or ""
            if ("actions/cache/save@" in step and k.startswith(("flows-main-brain-", "flows-brain-runs-", "weekly-"))) \
                    or re.search(r">\s*\"?brain-main/main", step):
                found.append((job, step))
    return found


# --- the tests -------------------------------------------------------------------------------------------------------

class Workflow(unittest.TestCase):
    def test_the_evaluator_reads_what_the_file_says(self):
        c = scenario()
        self.assertTrue(evaluate("!cancelled() && needs.structure.outputs.brain != '[]'", c))
        self.assertEqual(evaluate("fromJSON(needs.structure.outputs.brain)[0].main", c), "m" * 40)
        self.assertEqual(evaluate("needs.nothing.outputs.main || matrix.main", c), "m" * 40)
        self.assertFalse(evaluate("contains(needs.*.result, 'cancelled')", c))
        self.assertTrue(evaluate("contains(needs.*.result, 'cancelled')", scenario(brain="cancelled")))
        # Every condition in the file can be read.
        for job in JOBS:
            job_runs(job, c)
            for step in steps(job):
                step_runs(job, step, c)

    def test_no_pr_job_gets_a_secret_or_the_base_repository_s_rights(self):
        self.assertNotIn("pull_request_target", TEXT)
        self.assertIn("pull_request:", TEXT)
        self.assertNotIn("secrets.", active(TEXT))
        self.assertIn("permissions:\n  contents: read\n", TEXT)

    def test_every_action_is_pinned_by_its_commit(self):
        for use in re.findall(r"uses:\s*(\S+)", active(TEXT)):
            if not use.startswith("./"):
                self.assertRegex(use, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", use)

    def test_main_only_writes_happen_on_main_alone(self):
        writes = main_only_writes()
        self.assertEqual({job for job, _ in writes}, {"product", "brain", "brain-main"})
        for job, step in writes:
            with self.subTest(job=job, key=key(step)):
                # A run of main writes them (each step can run there) ...
                main = scenario(event="schedule" if job == "product" else "workflow_dispatch", products=LITE)
                self.assertTrue(job_runs(job, main) and step_runs(job, step, main))
                # ... and nothing else does, whatever its earlier steps said.
                for event, ref in (("workflow_dispatch", "refs/heads/feature"), ("workflow_dispatch", "refs/tags/v1"),
                                   ("pull_request", "refs/pull/7/merge")):
                    for said in ("", "true", "false"):
                        c = scenario(event=event, ref=ref, steps_say=said, products=LITE)
                        self.assertFalse(job_runs(job, c) and step_runs(job, step, c), (event, ref, said))

    def test_only_brain_main_moves_the_tamma_main_prs_check_against(self):
        self.assertEqual([job for job, step in main_only_writes() if "brain-main/main" in step], ["brain-main"])

    def test_brain_main_runs_when_every_part_passed_even_without_brain_runners(self):
        for runners in ("success", "failure"):
            c = scenario(brain_runners=runners)
            if runners == "failure":
                c["needs.brain-runners.outputs.main"] = ""
            self.assertTrue(job_runs("brain-main", c), runners)
            # The commit the parts checked at, by the same expression as theirs.
            want = "p" * 40 if runners == "success" else "m" * 40
            self.assertEqual(env_of("brain-main", c)["MAIN"], want)
            part = steps("brain")[[i for i, s in enumerate(steps("brain")) if "tools/check.py" in s][0]]
            self.assertEqual(env_of("brain", c, part)["MAIN"], want)
        for other in ({"brain": "failure"}, {"brain": "cancelled"}, {"cancelled": True},
                      {"event": "pull_request", "ref": "refs/pull/7/merge"}, {"ref": "refs/heads/feature"}):
            self.assertFalse(job_runs("brain-main", scenario(**other)), other)
        skipped = scenario()
        skipped["needs.brain-runners.outputs.skip"] = "true"
        self.assertFalse(job_runs("brain-main", skipped))

    def test_the_parts_run_without_brain_runners_and_never_after_a_failed_structure(self):
        for part in ("tests", "0/6"):
            self.assertTrue(job_runs("brain", scenario(part=part, brain_runners="failure")))
            self.assertFalse(job_runs("brain", scenario(part=part, structure="failure")))
        c = scenario()
        c["needs.structure.outputs.brain"] = "[]"
        self.assertFalse(job_runs("brain", c))
        self.assertFalse(job_runs("brain-runners", c))

    def test_a_pr_saves_its_runs_under_its_own_name_and_reads_main_s_then_its_own(self):
        brain = steps("brain")

        def at(predicate) -> int:
            found = [i for i, s in enumerate(brain) if predicate(s)]
            self.assertEqual(len(found), 1)
            return found[0]
        mains = at(lambda s: "actions/cache/restore@" in s and key(s).startswith("flows-brain-runs-"))
        listed = at(lambda s: "> main-runs.list" in s)
        own = at(lambda s: "actions/cache/restore@" in s and key(s).startswith("flows-pr-brain-"))
        merged = at(lambda s: "cp -Rp brain-pr/runs/." in s)
        check = at(lambda s: "tools/check.py" in s)
        delta = at(lambda s: "comm -13 main-runs.list" in s)
        pr_save = at(lambda s: "actions/cache/save@" in s and key(s).startswith("flows-pr-brain-"))
        main_save = at(lambda s: "actions/cache/save@" in s and key(s).startswith("flows-brain-runs-"))
        self.assertEqual(sorted([mains, listed, own, merged, check, delta, pr_save]), [mains, listed, own, merged, check, delta, pr_save])
        self.assertLess(check, main_save)
        self.assertEqual(field(brain[mains], "restore-keys", 10), "flows-brain-runs-s${{ matrix.shard }}-")
        self.assertEqual(field(brain[own], "restore-keys", 10),
                         "flows-pr-brain-${{ github.event.pull_request.number }}-s${{ matrix.shard }}-")
        self.assertIn("github.event.pull_request.number", key(brain[pr_save]))
        pr = scenario(event="pull_request", ref="refs/pull/7/merge", steps_say="true")
        for i in (listed, own, merged, delta, pr_save):
            self.assertTrue(step_runs("brain", brain[i], pr), brain[i][:60])
            self.assertFalse(step_runs("brain", brain[i], scenario(steps_say="true")), brain[i][:60])
            self.assertFalse(step_runs("brain", brain[i], scenario(event="pull_request", part="tests", steps_say="true")))
        # No key of main's starts with a PR's prefix, so a PR never reads its own as main's.
        for job in JOBS:
            for s in steps(job):
                if "actions/cache/" in s and not key(s).startswith("flows-pr-"):
                    for prefix in filter(None, [field(s, "restore-keys", 10)]):
                        self.assertFalse("flows-pr-brain-".startswith(prefix.split("$")[0]), prefix)
        # The PR cache holds only what main's did not: runs of the PR's own, never main's pointer.
        self.assertNotIn("brain-pr/main", JOBS["brain"])

    def test_the_runner_is_built_once_and_handed_to_the_parts(self):
        self.assertIn("--build-runners", JOBS["brain-runners"])
        self.assertIn("name: brain-runners", JOBS["brain-runners"])
        self.assertIn("actions/download-artifact@", JOBS["brain"])
        self.assertEqual(needs("brain"), ["structure", "brain-runners"])
        self.assertIn("--part \"$PART\"", JOBS["brain"])

    def test_ok_waits_for_every_part(self):
        self.assertEqual(set(needs("ok")), {"structure", "windows", "product", "brain-runners", "brain"})
        for result in ("success", "failure", "cancelled", "skipped"):
            self.assertTrue(job_runs("ok", scenario(brain=result)))


@unittest.skipIf(os.name == "nt" or not (shutil.which("bash") and shutil.which("jq")), "needs bash and jq, as CI's Linux has")
class OkFails(unittest.TestCase):
    """ok's own steps, run: the report from tools/ci_report.py, then its last step's script."""

    def ok(self, context: dict, reports: dict[int, bool]) -> int:
        ok_steps = steps("ok")
        with tempfile.TemporaryDirectory() as tmp:
            for n, passed in reports.items():
                part = Path(tmp) / f"parts/check-part-{n}"
                part.mkdir(parents=True)
                (part / "report.json").write_text(json.dumps({"ok": passed, "only_results_differ": False}), encoding="utf-8")
            report = next(s for s in ok_steps if "tools/ci_report.py" in s)
            if step_runs("ok", report, context):
                env = env_of("ok", context, report)
                ci_report.combine(json.loads(env["JOBS"]), Path(tmp) / "parts", [env["WINDOWS"], env["CANCELLED"]], Path(tmp) / "out")
            last = ok_steps[-1]
            env = {k: str(v) for k, v in env_of("ok", context, last).items()}
            return subprocess.run(["bash", "-e", "-c", script(last)], cwd=tmp, env={**os.environ, **env},
                                  capture_output=True).returncode

    def test_ok_passes_when_every_part_passed(self):
        self.assertEqual(self.ok(scenario(event="pull_request"), {n: True for n in range(7)}), 0)

    def test_a_failed_or_cancelled_shard_fails_ok(self):
        for result in ("failure", "cancelled"):
            c = scenario(event="pull_request", brain=result)
            self.assertNotEqual(self.ok(c, {n: n != 3 for n in range(7)}), 0, result)
            self.assertNotEqual(self.ok(c, {n: True for n in range(7)}), 0, result)  # the job's result alone

    def test_a_missing_report_fails_ok(self):
        self.assertNotEqual(self.ok(scenario(event="pull_request"), {n: True for n in range(7) if n != 4}), 0)

    def test_a_part_that_says_it_failed_fails_ok(self):
        self.assertNotEqual(self.ok(scenario(event="pull_request"), {n: n != 0 for n in range(7)}), 0)


if __name__ == "__main__":
    unittest.main()
