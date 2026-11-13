"""Synthetic PDFs built in memory; no research papers or binary fixtures tracked."""

from io import BytesIO
import textwrap

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def make_pdf(pages, *, columns=False, password=None):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        operations = []
        for index, paragraph in enumerate(text.split("\n\n")):
            x = 330 if columns and index % 2 else 40
            y = 740 - (index // 2 if columns else index) * 100
            lines = textwrap.wrap(paragraph, 40 if columns else 90) or [""]
            operations.append(f"BT /F1 10 Tf 12 TL {x} {y} Td")
            for line in lines:
                escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                operations.append(f"({escaped}) Tj T*")
            operations.append("ET")
        stream.set_data("\n".join(operations).encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    if password:
        writer.encrypt(password, algorithm="RC4-128")
    buffer = BytesIO()
    writer.write(buffer)
    writer.close()
    return buffer.getvalue()
