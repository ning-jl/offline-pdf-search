import unittest

from server import bigrams, fuzzy_score, make_snippet, normalize


class SearchLogicTests(unittest.TestCase):
    def test_normalize_chinese_and_punctuation(self):
        self.assertEqual(normalize("品牌 定位：核心！"), "品牌定位核心")

    def test_bigrams(self):
        self.assertEqual(bigrams("综合测评"), {"综合", "合测", "测评"})

    def test_fuzzy_score_tolerates_one_ocr_error(self):
        score = fuzzy_score("亲密关系导致破裂", "亲密关系会导致关系的破裂")
        self.assertGreaterEqual(score, 0.54)

    def test_short_query_tolerates_one_wrong_character(self):
        score = fuzzy_score("亲蜜关系", "在一段亲密关系中会导致关系破裂")
        self.assertGreaterEqual(score, 0.62)

    def test_unrelated_text_is_rejected(self):
        self.assertEqual(fuzzy_score("品牌定位", "亲密关系与社会现象"), 0)

    def test_snippet_finds_matching_line(self):
        text = "第一行\n品牌定位的核心是什么\n选项 A\n选项 B"
        self.assertIn("品牌定位", make_snippet(text, "品牌定位", normalize("品牌定位")))


if __name__ == "__main__":
    unittest.main()
