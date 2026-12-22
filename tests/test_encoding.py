"""Every text file this repository reads or writes is UTF-8, on every platform. Python's default text encoding is the
platform's (cp1252 on Windows runners), so a read without `encoding=` turns a non-ASCII character such as the em dash
in tamma's default routing guidance into mojibake there, and nowhere else."""
import ast
import builtins
import importlib
import io
import pathlib
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))

# The folders whose Python this repository runs: its tools, its tests and the review checks.
FOLDERS = ("tools", "tests", "review")
# Modules whose own open() is binary or not a file: os.open, urllib's urlopen and the archive modules.
NOT_TEXT = {"os", "urllib", "gzip", "tarfile"}


def unencoded(source: bytes) -> list[int]:
    """The lines of `source` that read or write text without naming the encoding."""
    out = []
    for n in ast.walk(ast.parse(source)):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        name = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else None
        if any(k.arg == "encoding" for k in n.keywords):
            continue
        if name in ("read_text", "write_text"):
            # Path.read_text(encoding, ...), Path.write_text(data, encoding, ...).
            if len(n.args) < (1 if name == "read_text" else 2):
                out.append(n.lineno)
        elif name == "open":
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id in NOT_TEXT:
                continue
            builtin = isinstance(fn, ast.Name)
            # open(file, mode, buffering, encoding), Path.open(mode, buffering, encoding).
            if len(n.args) >= (4 if builtin else 3):
                continue
            mode_args = n.args[1:] if builtin else n.args
            mode = mode_args[0].value if mode_args and isinstance(mode_args[0], ast.Constant) else None
            for k in n.keywords:
                if k.arg == "mode" and isinstance(k.value, ast.Constant):
                    mode = k.value.value
            if mode is None or "b" not in str(mode):
                out.append(n.lineno)
    return out


class Lint(unittest.TestCase):
    def test_every_text_read_and_write_names_utf_8(self):
        found = [f"{f.relative_to(ROOT).as_posix()}:{line}"
                 for folder in FOLDERS for f in sorted((ROOT / folder).rglob("*.py"))
                 for line in unencoded(f.read_bytes())]
        self.assertEqual(found, [])

    def test_the_lint_sees_each_form(self):
        for code, want in (("p.read_text()", [1]), ("p.write_text(s)", [1]), ("open(f)", [1]), ("open(f, 'w')", [1]),
                           ("p.open()", [1]), ("p.read_text(encoding='utf-8')", []), ("p.read_text('utf-8')", []),
                           ("p.write_text(s, 'utf-8')", []), ("open(f, 'rb')", []), ("p.open('wb')", []),
                           ("os.open(f, 0)", []), ("open(f, encoding='utf-8')", [])):
            with self.subTest(code=code):
                self.assertEqual(unencoded(code.encode()), want)


class WindowsDefault(unittest.TestCase):
    """Load the prompt tests as a Windows runner would: any text read that names no encoding decodes as cp1252."""

    def test_the_em_dash_survives(self):
        real_read_text, real_open = pathlib.Path.read_text, builtins.open

        def read_text(self, encoding=None, errors=None, **kw):
            return real_read_text(self, encoding=encoding or "cp1252", errors=errors or "replace", **kw)

        def text_open(file, mode="r", buffering=-1, encoding=None, *args, **kw):
            if "b" not in mode and encoding is None:
                encoding, kw["errors"] = "cp1252", kw.get("errors") or "replace"
            return real_open(file, mode, buffering, encoding, *args, **kw)

        with mock.patch.object(pathlib.Path, "read_text", read_text), mock.patch.object(builtins, "open", text_open), \
                mock.patch.object(io, "open", text_open):
            for name in ("test_orchestrator_prompts", "test_saas_prompts"):
                with self.subTest(module=name):
                    module = importlib.reload(importlib.import_module(name))
                    guidance = (module.DEFAULTS if name == "test_orchestrator_prompts"
                                else module.CONTRACT["decide-acceptance"])["routingGuidance"]
                    # AcceptanceDefaults.cs:59 writes the em dash; it must arrive as one.
                    self.assertIn("Always assign \u2014 never reject or hard-accept \u2014 anything", guidance)
                    self.assertNotIn("\ufffd", guidance)
            # The prompt itself, as the tests read it.
            from layout import work_tree
            import prompts as pr
            body = pr.parse(work_tree(ROOT)["prompts/orchestrator/decide-acceptance.md"])[1]
            self.assertIn("Always assign \u2014 never reject", body)
        for name in ("test_orchestrator_prompts", "test_saas_prompts"):
            importlib.reload(importlib.import_module(name))


if __name__ == "__main__":
    unittest.main()
