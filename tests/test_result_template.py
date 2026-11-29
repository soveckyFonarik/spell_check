import re
import unittest

from flask import render_template

from app import app


class ResultTemplateTests(unittest.TestCase):
    def test_error_markup_does_not_add_line_breaks_to_document_text(self):
        paragraph = {
            "style": "Normal",
            "alignment": None,
            "bold": False,
            "salutation": False,
            "visible": True,
            "chunks": [
                {"type": "text", "value": "2. с. "},
                {
                    "type": "token",
                    "text": "Ларрьяк",
                    "ok": False,
                    "start": 10,
                    "stop": 17,
                    "suggestions": ["Ларьяк"],
                },
            ],
        }
        document_blocks = [{
            "type": "paragraph",
            "paragraph": paragraph,
        }]

        with app.test_request_context("/"):
            rendered = render_template(
                "result.html",
                filename="T082.docx",
                report_id=1,
                time_sec=None,
                position_errors=[],
                entities=[],
                misspelled=[],
                paragraphs=[paragraph],
                document_blocks=document_blocks,
            )

        self.assertRegex(
            rendered,
            re.compile(
                r'2\. с\. <span class="err-wrap"[^>]*>'
                r'<span class="err-word">Ларрьяк</span>'
                r'<span class="err-popup"',
            ),
        )


if __name__ == "__main__":
    unittest.main()
