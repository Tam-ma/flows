"""Both test-writing prompts say to leave an existing test file's shared code alone (tamma-desktop#1275), once."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SENTENCE = ("Leave the shared code of an existing test file or inline test module as it is: give a new test its own helpers, "
            "constants and setup inside the test itself, or put the new tests and their helpers together in a new test "
            "file that the project's test command runs.")


class SharedTestCode(unittest.TestCase):
    def test_both_prompts_say_it_once_before_they_say_to_run_the_tests(self):
        for path, after in (("developer/implement-tdd", "Run the project's test command."),
                            ("tester/write-tests", "When you can run the tests,")):
            text = (ROOT / f"prompts/{path}.md").read_text(encoding="utf-8")
            self.assertEqual(text.count(SENTENCE), 1, path)
            self.assertLess(text.index(SENTENCE), text.index(after), path)


if __name__ == "__main__":
    unittest.main()
