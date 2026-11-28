from docx import Document
from docx.opc.exceptions import PackageNotFoundError


class ParsedDocument:
    def __init__(self):
        self.text = ""
        self.paragraphs = []   # все параграфы (включая пустые)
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
    for para in d.paragraphs:
        text = (para.text or "").replace("\t", " ")
        style = para.style.name if para.style else ""
        parts.append((text, style))

    doc.paragraphs = parts
    doc.text = "\n".join(t for t, _ in parts)
    return doc