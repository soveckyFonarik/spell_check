import tempfile
import unittest
from pathlib import Path

from docx import Document

from app import build_paragraph_chunks
from services import nlp
from services.docx_export import save_corrected_docx


class OfficialPhraseCorrectionTests(unittest.TestCase):
    def test_phrase_suggestion_replaces_the_full_phrase_in_docx(self):
        source_text = "2. с. Ларрьяк"
        result = nlp.check_text(source_text)
        error = result["misspelled"][0]
        paragraph = build_paragraph_chunks(
            [(source_text, "Normal")],
            result["tokens"],
        )[0]
        highlighted = [
            chunk
            for chunk in paragraph["chunks"]
            if chunk["type"] == "token" and not chunk["ok"]
        ]
        self.assertEqual(len(highlighted), 1)
        self.assertEqual(highlighted[0]["text"], error["word"])

        with tempfile.TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "source.docx"
            output_path = Path(temp_dir) / "corrected.docx"
            document = Document()
            document.add_paragraph(source_text)
            document.save(source_path)

            save_corrected_docx(
                source_path,
                output_path,
                [{
                    "start": error["position"],
                    "stop": error["stop"],
                    "original": error["word"],
                    "correction": error["suggestions"][0],
                }],
            )

            corrected = Document(output_path)

        self.assertEqual(corrected.paragraphs[0].text, "2. с. Ларьяк")


if __name__ == "__main__":
    unittest.main()
