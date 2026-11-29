import unittest

from app import build_document_blocks


class DocumentBlockTests(unittest.TestCase):
    def test_empty_bordered_table_is_omitted(self):
        blocks = [{
            "type": "table",
            "bordered": True,
            "rows": [[[
                {
                    "type": "paragraph",
                    "paragraph_index": 0,
                    "alignment": None,
                    "font_size": None,
                    "bold": False,
                }
            ]]],
        }]
        paragraphs = [{"has_text": False, "chunks": [], "style": "", "salutation": False}]

        self.assertEqual(build_document_blocks(blocks, paragraphs), [])

    def test_table_with_text_is_preserved(self):
        blocks = [{
            "type": "table",
            "bordered": True,
            "rows": [[[
                {
                    "type": "paragraph",
                    "paragraph_index": 0,
                    "alignment": None,
                    "font_size": None,
                    "bold": False,
                }
            ]]],
        }]
        paragraphs = [{"has_text": True, "chunks": [], "style": "", "salutation": False}]

        result = build_document_blocks(blocks, paragraphs)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "table")


if __name__ == "__main__":
    unittest.main()
