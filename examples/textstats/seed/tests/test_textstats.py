import unittest

from textstats import word_count


class WordCount(unittest.TestCase):
    def test_simple_sentence(self):
        self.assertEqual(word_count("the quick brown fox"), 4)

    def test_empty_text(self):
        self.assertEqual(word_count(""), 0)
