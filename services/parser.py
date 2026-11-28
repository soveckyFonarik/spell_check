import base64

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


def iter_document_blocks(document):
    """Возвращает блоки документа, сохраняя таблицы и текстовые блоки."""

    def paragraph_block(element, container):
        paragraph = Paragraph(element, container)
        runs = [run for run in paragraph.runs if run.text.strip()]
        font_size = next(
            (run.font.size.pt for run in runs if run.font.size is not None),
            None,
        )
        return {
            "type": "paragraph",
            "paragraph": paragraph,
            "alignment": paragraph.alignment.name.lower() if paragraph.alignment else None,
            "font_size": font_size,
            "bold": any(run.bold is True for run in runs),
        }

    def textbox_position(anchor):
        position = next((node for node in anchor if node.tag == qn("wp:positionH")), None)
        extent = next((node for node in anchor if node.tag == qn("wp:extent")), None)
        width = int(extent.get("cx", "1")) if extent is not None else 1
        left = 0
        if position is not None and len(position):
            position_value = position[0]
            if position_value.tag == qn("wp:posOffset"):
                left = int(position_value.text or "0")
            elif position_value.tag == qn("wp:align"):
                left = {"left": 0, "center": 10**12, "right": 2 * 10**12}.get(
                    position_value.text, 0
                )
        return left, width

    def paragraph_images(element, container):
        for inline in element.iter(qn("wp:inline")):
            paragraph = inline.getparent()
            while paragraph is not None and paragraph.tag != qn("w:p"):
                paragraph = paragraph.getparent()
            if paragraph is not element:
                continue
            blip = next((node for node in inline.iter() if node.tag == qn("a:blip")), None)
            if blip is None:
                continue
            relationship_id = blip.get(qn("r:embed"))
            image = container.part.related_parts.get(relationship_id)
            if image is None:
                continue
            encoded = base64.b64encode(image.blob).decode("ascii")
            yield f"data:{image.content_type};base64,{encoded}"

    def table_has_borders(table):
        borders = table._tbl.tblPr.find(qn("w:tblBorders"))
        if borders is None and table.style is not None:
            style_properties = table.style._element.find(qn("w:tblPr"))
            if style_properties is not None:
                borders = style_properties.find(qn("w:tblBorders"))
        return borders is not None and any(
            border.get(qn("w:val"), "single") not in {"none", "nil"}
            for border in borders
        )

    def walk_blocks(element, container):
        for child in element.iterchildren():
            if child.tag == qn("w:p"):
                yield paragraph_block(child, container)
                boxes = []
                separators = 0
                for anchor in (node for node in child.iter() if node.tag == qn("wp:anchor")):
                    textbox = next(
                        (node for node in anchor.iter() if node.tag == qn("w:txbxContent")),
                        None,
                    )
                    if textbox is not None:
                        left, width = textbox_position(anchor)
                        boxes.append({
                            "left": left,
                            "width": width,
                            "blocks": list(walk_blocks(textbox, container)),
                        })
                    else:
                        extent = next(
                            (node for node in anchor if node.tag == qn("wp:extent")),
                            None,
                        )
                        if extent is not None and extent.get("cy") == "0":
                            separators += 1
                if boxes or list(child.iter(qn("wp:inline"))):
                    boxes.sort(key=lambda box: box["left"])
                    yield {
                        "type": "textbox_group",
                        "boxes": boxes,
                        "images": list(paragraph_images(child, container)),
                    }
                for _ in range(separators):
                    yield {"type": "separator"}
            elif child.tag == qn("w:tbl"):
                table = Table(child, container)
                rows = [
                    [list(walk_container(cell)) for cell in row.cells]
                    for row in table.rows
                ]
                yield {
                    "type": "table",
                    "rows": rows,
                    "bordered": table_has_borders(table),
                }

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
                if block["type"] == "table":
                    for row in block["rows"]:
                        for cell in row:
                            yield from walk(cell)
                elif block["type"] == "textbox_group":
                    for box in block["boxes"]:
                        yield from walk(box["blocks"])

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
            return {
                "type": "paragraph",
                "paragraph_index": paragraph_index,
                "alignment": block["alignment"],
                "font_size": block["font_size"],
                "bold": block["bold"],
            }

        if block["type"] == "table":
            return {
                "type": "table",
                "rows": [
                    [[add_block(nested) for nested in cell] for cell in row]
                    for row in block["rows"]
                ],
                "bordered": block["bordered"],
            }
        if block["type"] == "textbox_group":
            return {
                "type": "textbox_group",
                "boxes": [
                    {
                        "left": box["left"],
                        "width": box["width"],
                        "blocks": [add_block(nested) for nested in box["blocks"]],
                    }
                    for box in block["boxes"]
                ],
                "images": block["images"],
            }
        return {"type": "separator"}

    blocks = [add_block(block) for block in iter_document_blocks(d)]

    doc.paragraphs = parts
    doc.blocks = blocks
    doc.text = "\n".join(t for t, _ in parts)
    return doc