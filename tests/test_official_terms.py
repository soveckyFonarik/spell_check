import unittest

from services import nlp


class OfficialTermsTests(unittest.TestCase):
    def test_terms_are_loaded_without_database_warm_up(self):
        result = nlp.check_text("с. Ларьяк")

        self.assertIn("с. ларьяк", nlp.DICTS.official_terms)
        self.assertEqual(result["misspelled"], [])

    def test_comma_in_official_name_is_not_treated_as_a_separator(self):
        phrase = (
            "Департамент государственной гражданской службы, "
            "кадровой политики и профилактики коррупции"
        )
        result = nlp.check_text(phrase)

        self.assertIn(nlp._normalize(phrase), nlp.DICTS.official_terms)
        self.assertEqual(result["misspelled"], [])

    def test_typo_in_a_long_official_name_suggests_the_full_name(self):
        phrase = (
            "Департамент государственной гражданской службы, "
            "кадровой политики и профилакции коррупции"
        )
        canonical = (
            "Департамент государственной гражданской службы, "
            "кадровой политики и профилактики коррупции"
        )
        result = nlp.check_text(phrase)

        self.assertEqual(len(result["misspelled"]), 1)
        self.assertEqual(result["misspelled"][0]["word"], phrase)
        self.assertIn(canonical, result["misspelled"][0]["suggestions"])

    def test_adjacent_transposition_suggests_the_full_official_name(self):
        phrase = "Департамент сцоиального развития"
        canonical = "Департамент социального развития"

        result = nlp.check_text(phrase)

        self.assertEqual(len(result["misspelled"]), 1)
        self.assertEqual(result["misspelled"][0]["word"], phrase)
        self.assertIn(canonical, result["misspelled"][0]["suggestions"])

    def test_typo_in_official_term_is_still_reported(self):
        result = nlp.check_text("с. Ларьякк")

        self.assertEqual(len(result["misspelled"]), 1)
        error = result["misspelled"][0]
        self.assertEqual(error["word"], "с. Ларьякк")
        self.assertIn("с. Ларьяк", error["suggestions"])

    def test_official_term_is_suggested_for_a_misspelling(self):
        result = nlp.check_text("2. с. Ларрьяк")

        self.assertEqual(len(result["misspelled"]), 1)
        error = result["misspelled"][0]
        self.assertEqual(error["word"], "с. Ларрьяк")
        self.assertIn("с. Ларьяк", error["suggestions"])
        phrase_tokens = [token for token in result["tokens"] if token["pos"] == "PHRASE"]
        self.assertEqual(len(phrase_tokens), 1)
        self.assertEqual(phrase_tokens[0]["text"], "с. Ларрьяк")


if __name__ == "__main__":
    unittest.main()
