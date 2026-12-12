"""The documentation check (tools/doc_coverage.py)."""
import importlib.util
import os
import textwrap
import unittest

# tools/ isn't a package: the script is loaded from its path.
_spec = importlib.util.spec_from_file_location(
    "doc_coverage", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools",
                                 "doc_coverage.py"))
doc_coverage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(doc_coverage)


def problems(source):
    """The check's messages for this source, without their line numbers."""
    return [message for _line, message in doc_coverage.check_source(textwrap.dedent(source))]


class Docstrings(unittest.TestCase):
    """Modules, classes and functions."""

    def test_everything_without_one_is_named(self):
        """Private, nested and async functions count too."""
        self.assertEqual(problems('''
            class A:
                def _b(self):
                    async def c():
                        pass
            '''), ["the module has no docstring", "A has no docstring", "_b has no docstring", "c has no docstring"])

    def test_documented_code_passes(self):
        """A one-line docstring is enough."""
        self.assertEqual(problems('''
            """Module."""
            def f():
                """Does it."""
            '''), [])


class Constants(unittest.TestCase):
    """Assignments in a module or class."""

    def test_a_comment_covers_the_lines_right_under_it(self):
        """A blank line ends the group."""
        self.assertEqual(problems('''
            """Module."""
            # Sizes.
            A = 1
            B = 2

            C = 3
            '''), ["C has no comment"])

    def test_a_section_divider_is_not_a_comment(self):
        """It names a part of the file, not the constant under it."""
        self.assertEqual(problems('''
            """Module."""
            # ------- sizes
            A = 1
            '''), ["A has no comment"])

    def test_class_constants_and_bot_state_are_checked(self):
        """Dunder names aren't, and a comment on the line counts."""
        self.assertEqual(problems('''
            """Module."""
            __all__ = []
            S.seen = False
            S.count = 0     # loops so far
            class A:
                """A."""
                X = 1
            '''), ["S.seen has no comment", "A.X has no comment"])


if __name__ == "__main__":
    unittest.main()
