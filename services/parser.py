from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph


def iter_document_paragraphs(document):
    """Возвращает параграфы документа в порядке их размещения, включая таблицы."""
    def iter_document_paragraphs_from_body(container):
        if hasattr(container, "element") and hasattr(container.element, "body"):
            children = container.element.body.iterchildren()
        elif hasattr(container, "element"):
            children = container.element.iterchildren()
        else:
            children = []
        for child in children:
            if getattr(child, "tag", "").endswith("}p"):
                yield Paragraph(child, container)
            elif getattr(child, "tag", "").endswith("}tbl"):
                table = Table(child, container)
                for row in table.rows:
                    for cell in row.cells:
                        yield from iter_document_paragraphs_from_body(cell)

    yield from iter_document_paragraphs_from_body(document)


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
    for para in iter_document_paragraphs(d):
        text = (para.text or "").replace("\t", " ")
        style = para.style.name if para.style else ""
        parts.append((text, style))

    doc.paragraphs = parts
    doc.text = "\n".join(t for t, _ in parts)
    return doc