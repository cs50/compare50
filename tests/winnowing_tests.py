import unittest
import tempfile
import os
import sys

import compare50._api as api
import compare50.comparators._winnowing as winnowing
import compare50._data as data
import compare50.preprocessors as preprocessors

class TestCase(unittest.TestCase):
    def setUp(self):
        self.working_directory = tempfile.TemporaryDirectory()
        self._wd = os.getcwd()
        os.chdir(self.working_directory.name)

    def tearDown(self):
        self.working_directory.cleanup()
        os.chdir(self._wd)

class TestCompareIndexIgnoreTokens(TestCase):
    def setUp(self):
        super().setUp()
        self.content = "def bar():\n"\
                       "    print('qux')\n"

        with open("foo.py", "w") as f:
            f.write(self.content)

        self.file = data.Submission(".", ["foo.py"]).files[0]

    def test_no_ignore(self):
        tokens = list(self.file.tokens())
        ignored_index = winnowing.CompareIndex(k=2)
        relevant_token_lists = ignored_index.unignored_tokens(self.file, tokens=tokens)
        self.assertEqual(len(relevant_token_lists), 1)
        self.assertEqual(relevant_token_lists[0], tokens)

    def test_ignore_all(self):
        tokens = list(self.file.tokens())
        ignored_index = winnowing.CompareIndex(k=2)
        ignored_index.include(self.file, tokens=tokens)
        relevant_token_lists = ignored_index.unignored_tokens(self.file, tokens=tokens)
        self.assertEqual(relevant_token_lists, [])

    def test_ignore_half(self):
        ignore_content = self.content.split("\n")[0]
        with open("ignore.py", "w") as f:
            f.write(ignore_content)
        ignored_file = data.Submission(".", ["ignore.py"]).files[0]
        ignored_index = winnowing.CompareIndex(k=2)
        ignored_index.include(ignored_file)

        relevant_token_lists = ignored_index.unignored_tokens(self.file)

        end = list(ignored_file.tokens())[-1].end
        expected_tokens = [t for t in self.file.tokens() if t.start >= end]

        self.assertEqual(len(relevant_token_lists), 1)
        self.assertEqual(relevant_token_lists[0], expected_tokens)


class TestScore(TestCase):
    def setUp(self):
        super().setUp()
        api.progress_bar(disable=True)

    def score(self, *submissions, archive=()):
        """Score submissions, each a list of files' contents."""
        def create(name, contents):
            os.mkdir(name)
            files = []
            for i, content in enumerate(contents):
                files.append(f"{i}.txt")
                with open(os.path.join(name, files[-1]), "w") as f:
                    f.write(content)
            return data.Submission(name, files, preprocessor=preprocessors.split_on_whitespace)

        submissions = [create(f"submission{i}", contents) for i, contents in enumerate(submissions)]
        archive = [create(f"archive{i}", contents) for i, contents in enumerate(archive)]
        return winnowing.Winnowing(k=2, t=3).score(submissions, archive, [])

    def test_repeated_content_within_submission(self):
        content = "foo bar baz qux quux corge"
        once, = self.score([content], [content])
        self.assertGreater(once.score, 0)

        for copies in range(2, 6):
            with self.subTest(copies=copies), tempfile.TemporaryDirectory() as dir:
                os.chdir(dir)
                try:
                    repeated, = self.score([content] * copies, [content] * copies)
                finally:
                    os.chdir(self.working_directory.name)
                self.assertAlmostEqual(repeated.score, once.score)

    def test_repeated_content_matches_archive(self):
        content = "foo bar baz qux quux corge"
        score, = self.score([content] * 4, archive=[[content] * 4])
        self.assertGreater(score.score, 0)


if __name__ == "__main__":
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    unittest.TextTestRunner(verbosity=2).run(suite)
