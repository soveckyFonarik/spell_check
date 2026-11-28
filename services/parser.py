from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


def iter_document_blocks(document):
    """Возвращает блоки документа, сохраняя структуру таблиц."""

    def iter_textboxes(element):
        for child in element.iterchildren():
            if child.tag == qn("w:txbxContent"):
                yield child
            else:
                yield from iter_textboxes(child)

    def walk_blocks(element, container):
        for child in element.iterchildren():
            if child.tag == qn("w:p"):
                yield {"type": "paragraph", "paragraph": Paragraph(child, container)}
                for textbox in iter_textboxes(child):
                    yield from walk_blocks(textbox, container)
            elif child.tag == qn("w:tbl"):
                table = Table(child, container)
                rows = [
                    [list(walk_container(cell)) for cell in row.cells]
                    for row in table.rows
                ]
                yield {"type": "table", "rows": rows}

    def walk_container(container):
        element = getattr(container, "_element", None)
        if element is None:
            element = getattr(container, "element", None)
        body = getattr(element, "body", None)
        if element is not None:
            yield from walk_blocks(body if body is not None else element, container)

    yield from walk_container(document)


def iter_document_paragraphs(document):
    """Возвращает параграфы документа в порядке их размещения."""

    def walk(blocks):
        for block in blocks:
            if block["type"] == "paragraph":
                yield block["paragraph"]
            else:
                for row in block["rows"]:
                    for cell in row:
                        yield from walk(cell)

    yield from walk(iter_document_blocks(document))


class ParsedDocument:
    def __init__(self):
        self.text = ""
        self.paragraphs = []   # все параграфы (включая пустые)
        self.blocks = []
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

    def add_block(block):
        if block["type"] == "paragraph":
            para = block["paragraph"]
            text = (para.text or "").replace("\t", " ")
            style = para.style.name if para.style else ""
            paragraph_index = len(parts)
            parts.append((text, style))
            return {"type": "paragraph", "paragraph_index": paragraph_index}

        return {
            "type": "table",
            "rows": [
                [[add_block(nested) for nested in cell] for cell in row]
                for row in block["rows"]
            ],
        }

    blocks = [add_block(block) for block in iter_document_blocks(d)]

    doc.paragraphs = parts
    doc.blocks = blocks
    doc.text = "\n".join(t for t, _ in parts)
    return doc