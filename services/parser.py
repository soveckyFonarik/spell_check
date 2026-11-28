from docx import Document
from docx.opc.exceptions import PackageNotFoundError


class ParsedDocument:
    def __init__(self):
        self.text = ""
        self.paragraphs = []   # список (text, style)
        self.error = None


def parse_docx(path: str) -> ParsedDocument:
    doc = ParsedDocument()
    try:
        d = Document(path)
    except PackageNotFoundError:
        doc.error = "Не удалось открыть файл. Возможно, это не DOCX."
        return doc
    except Exception as e:
        doc.error = f"Ошибка чтения файла: {e}"
        return doc

    parts = []
    for p in d.paragraphs:
        text = p.text or ""
        style = p.style.name if p.style else ""
        parts.append((text, style))
        if text:
            doc.paragraphs.append((text, style))

    doc.text = "\n".join(t for t, _ in parts)
    return doc
    