#!/usr/bin/env python3
"""Run every test, a few at a time: most of the time goes to starting Node. Exit 1 if any fails."""
import io
import sys
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def ids(suite):
    for t in suite:
        yield from ids(t) if isinstance(t, unittest.TestSuite) else [t.id()]


def one(test_id: str):
    out = io.StringIO()
    result = unittest.TextTestRunner(stream=out, buffer=True).run(unittest.defaultTestLoader.loadTestsFromName(test_id))
    return test_id, result.testsRun == 1 and result.wasSuccessful(), out.getvalue()


if __name__ == "__main__":
    tests = sorted(ids(unittest.defaultTestLoader.discover(str(HERE))))
    with ProcessPoolExecutor(4) as pool:
        done = list(pool.map(one, tests))
    failed = [d for d in done if not d[1]]
    for _, _, out in failed:
        print(out)
    print(f"{len(done) - len(failed)} of {len(done)} tests passed")
    sys.exit(1 if failed or not done else 0)
