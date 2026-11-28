from docx import Document


def normalized_text(text):
    return (text or "").replace("\t", " ")


def iter_document_paragraphs(document):
    """Итерирует параграфы основного текста документа, включая ячейки таблиц."""

    def walk(container):
        if hasattr(container, "element") and hasattr(container.element, "body"):
            children = container.element.body.iterchildren()
        elif hasattr(container, "element"):
            children = container.element.iterchildren()
        else:
            children = []
        for child in children:
            tag = getattr(child, "tag", "")
            if tag.endswith("}p"):
                from docx.text.paragraph import Paragraph

                yield Paragraph(child, container)
            elif tag.endswith("}tbl"):
                from docx.table import Table

                table = Table(child, container)
                for row in table.rows:
                    for cell in row.cells:
                        yield from walk(cell)

    yield from walk(document)


def replace_in_paragraph(paragraph, local_start, local_stop, correction):
    """Replace one range while keeping the formatting of existing runs."""
    runs = list(paragraph.runs)
    if not runs:
        return

    parts = []
    run_offsets = []
    cursor = 0
    for run in runs:
        text = normalized_text(run.text)
        run_offsets.append((cursor, cursor + len(text)))
        parts.append(text)
        cursor += len(text)

    current = "".join(parts)
    if local_start < 0 or local_stop > len(current):
        return

    first_run = None
    last_run = None
    for index, (start, stop) in enumerate(run_offsets):
        if local_start < stop and local_stop > start:
            if first_run is None:
                first_run = index
            last_run = index

    if first_run is None:
        return

    first_start = run_offsets[first_run][0]
    first_text = normalized_text(runs[first_run].text)
    prefix_length = max(0, local_start - first_start)

    last_start, last_stop = run_offsets[last_run]
    last_text = normalized_text(runs[last_run].text)
    suffix_length = max(0, last_stop - local_stop)

    if first_run == last_run:
        runs[first_run].text = (
            first_text[:prefix_length] + correction + first_text[-suffix_length:]
            if suffix_length
            else first_text[:prefix_length] + correction
        )
        return

    runs[first_run].text = first_text[:prefix_length] + correction
    for index in range(first_run + 1, last_run):
        runs[index].text = ""
    runs[last_run].text = last_text[-suffix_length:] if suffix_length else ""


def save_corrected_docx(source_path, output_path, fixes):
    """Сохраняет исправления в копию DOCX, не пересоздавая оформление документа."""
    document = Document(source_path)
    paragraphs = list(iter_document_paragraphs(document))

    offset = 0
    for paragraph in paragraphs:
        paragraph_text = normalized_text(paragraph.text)
        paragraph_start = offset
        paragraph_end = offset + len(paragraph_text)
        local_fixes = []

        for fix in fixes:
            try:
                start = int(fix["start"])
                stop = int(fix["stop"])
            except (KeyError, TypeError, ValueError):
                continue
            correction = str(fix.get("correction", "")).strip()
            if not correction or start < paragraph_start or stop > paragraph_end:
                continue
            original = str(fix.get("original", ""))
            local_start = start - paragraph_start
            local_stop = stop - paragraph_start
            if 0 <= local_start < local_stop <= len(paragraph_text):
                if original and paragraph_text[local_start:local_stop] != original:
                    continue
                local_fixes.append((local_start, local_stop, correction))

        for local_start, local_stop, correction in sorted(local_fixes, reverse=True):
            replace_in_paragraph(paragraph, local_start, local_stop, correction)

        offset = paragraph_end + 1

    document.save(output_path)
    return output_path
