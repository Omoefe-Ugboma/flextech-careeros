"""Synthetic documents for test_cv_parse_memory.py: crafted files that
exhaust an unlimited parser, and realistic CVs near the upload limits.

Written by hand, because PDF writers do not produce the crafted shapes.
Nothing here comes from a real person or a real file.
"""

import io
import random
import zipfile
import zlib

from docx import Document

STREAM_BYTES = 64 * 1024 * 1024  # just under pypdf's 75 MB per-stream limit
CMAP_BYTES = 60 * 1000 * 1000
HELVETICA = b"/Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding"


def _stream(data: bytes, extra: bytes = b"") -> bytes:
    packed = zlib.compress(data, 9)
    return b"<<%s/Filter/FlateDecode/Length %d>>stream\n%s\nendstream" % (extra, len(packed), packed)


def _pdf(objects: dict[int, bytes], in_streams: dict[int, int] | None = None) -> bytes:
    """Objects by number; ``in_streams`` maps an object number to the
    object stream that holds it."""

    in_streams = in_streams or {}
    out = bytearray(b"%PDF-1.5\n")
    offsets = {}
    for number, body in objects.items():
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    size = max([*objects, *in_streams]) + 2
    offsets[size - 1] = len(out)

    def row(number):
        if number in offsets:
            return b"\1" + offsets[number].to_bytes(4, "big") + b"\0\0"
        if number in in_streams:
            return b"\2" + in_streams[number].to_bytes(4, "big") + b"\0\0"
        return b"\0" * 7

    rows = b"".join(row(number) for number in range(size))
    out += b"%d 0 obj\n<</Type/XRef/Size %d/W[1 4 2]/Root 1 0 R/Length %d>>stream\n" % (size - 1, size, len(rows))
    out += rows + b"\nendstream\nendobj\nstartxref\n%d\n%%%%EOF" % offsets[size - 1]
    return bytes(out)


def _one_page(fonts: dict[bytes, int], content: bytes, xobjects: bytes = b"") -> dict[int, bytes]:
    names = b"".join(b"/%s %d 0 R" % item for item in fonts.items())
    return {
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        3: b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Resources<</Font<<%s>>%s>>/Contents 4 0 R>>"
        % (names, xobjects),
        4: b"<</Length %d>>stream\n%s\nendstream" % (len(content), content),
    }


def _cmap_pdf(cmap: bytes) -> bytes:
    objects = _one_page({b"F1": 5}, b"BT /F1 12 Tf 10 100 Td (Synthetic) Tj ET")
    objects[5] = b"<<%s/ToUnicode 6 0 R>>" % HELVETICA
    objects[6] = _stream(cmap)
    return _pdf(objects)


def _many_streams_pdf(kind: str, count: int = 40) -> bytes:
    """CVE-2026-156183: many small streams that each decode to 64 MB."""

    show = b" ".join(b"/F%d 12 Tf (S) Tj" % i for i in range(count))
    objects = _one_page({b"F%d" % i: 100 + i for i in range(count)}, b"BT 10 100 Td " + show + b" ET")
    padding = b" " * STREAM_BYTES
    in_streams = {}

    if kind == "to_unicode":
        shared = _stream(b"1 beginbfchar\n<53> <0053>\nendbfchar\n%" + padding + b"x")
    elif kind == "type1_font":
        shared = _stream(b"/Encoding 256 array\ndup 83 /S put\nreadonly def\neexec\n" + padding)

    for i in range(count):
        if kind == "object_stream":
            header = b"%d 0 " % (100 + i)
            objects[1000 + i] = _stream(
                header + b"<<%s>>" % HELVETICA + padding, b"/Type/ObjStm/N 1/First %d" % len(header)
            )
            in_streams[100 + i] = 1000 + i
        elif kind == "to_unicode":
            objects[100 + i] = b"<<%s/ToUnicode %d 0 R>>" % (HELVETICA, 1000 + i)
            objects[1000 + i] = shared
        else:
            objects[100 + i] = b"<</Type/Font/Subtype/Type1/BaseFont/S%d/FontDescriptor %d 0 R>>" % (i, 2000 + i)
            objects[2000 + i] = b"<</Type/FontDescriptor/FontName/S%d/FontFile %d 0 R>>" % (i, 1000 + i)
            objects[1000 + i] = shared
    return _pdf(objects, in_streams)


# name -> (advisory, builder)
HOSTILE_PDFS = {
    "range_tokens": (
        "CVE-2026-150312",
        lambda: _cmap_pdf(b"beginbfrange\n<0000> <FFFF> [" + b"41 " * (CMAP_BYTES // 3) + b"]\nendbfrange"),
    ),
    "char_tokens": (
        "CVE-2026-150312",
        lambda: _cmap_pdf(b"beginbfchar\n" + b"41 " * (CMAP_BYTES // 3) + b"\nendbfchar"),
    ),
    "open_brackets": (
        "GHSA-q6rc-4jr6-xr5p",
        lambda: _cmap_pdf(b"beginbfchar\n" + b"<41>" * (CMAP_BYTES // 4) + b"\nendbfchar"),
    ),
    "many_ranges": (
        "GHSA-q6rc-4jr6-xr5p",
        lambda: _cmap_pdf(b"beginbfrange\n" + b"<41> <41> <0041>\n" * (CMAP_BYTES // 17) + b"endbfrange"),
    ),
    "object_streams": ("CVE-2026-156183", lambda: _many_streams_pdf("object_stream")),
    "to_unicode_streams": ("CVE-2026-156183", lambda: _many_streams_pdf("to_unicode")),
    "type1_fonts": ("CVE-2026-156183", lambda: _many_streams_pdf("type1_font")),
}


def hostile_docx() -> bytes:
    """Within every archive limit (36 MB of XML, ratio 8), but far
    larger once parsed into an XML tree."""

    rng = random.Random(7)
    source = io.BytesIO()
    Document().save(source)
    out = io.BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename != "word/document.xml":
                archive.writestr(entry.filename, data)
                continue
            start, end = data.split(b"<w:body>", 1)
            with archive.open(entry.filename, "w") as document:
                document.write(start + b"<w:body>")
                for _ in range(2900):  # in parts, to keep the test itself small
                    document.write(b"".join(b'<w:p a="%02x"/>' % rng.getrandbits(8) for _ in range(1000)))
                document.write(end)
    return out.getvalue()


def _noise_image(width: int, height: int) -> bytes:
    return random.Random(11).randbytes(width * height * 3)


def realistic_pdf(pages: int, image: tuple[int, int] | None = None) -> bytes:
    """A CV-like PDF: two fonts with /ToUnicode maps, dense text on every
    page, and optionally an incompressible photo."""

    cmap = b"1 beginbfrange\n<20> <7e> <0020>\nendbfrange"
    kids = b" ".join(b"%d 0 R" % (100 + 2 * i) for i in range(pages))
    objects = {
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[%s]/Count %d>>" % (kids, pages),
        5: b"<<%s/ToUnicode 6 0 R>>" % HELVETICA,
        6: _stream(cmap),
        7: b"<<%s/ToUnicode 6 0 R>>" % HELVETICA.replace(b"Helvetica", b"Times-Roman"),
    }
    photo = b""
    if image:
        size = b"/Width %d/Height %d" % image
        objects[8] = _stream(
            _noise_image(*image), b"/Type/XObject/Subtype/Image" + size + b"/ColorSpace/DeviceRGB/BitsPerComponent 8"
        )
        photo = b"/XObject<</Im1 8 0 R>>"
    for i in range(pages):
        lines = b"".join(
            b"0 -14 Td /F%d 10 Tf (Synthetic role %d.%d: Python and SQL delivery) Tj " % (1 + n % 2, i + 1, n)
            for n in range(30)
        )
        draw = b"q 200 0 0 200 350 550 cm /Im1 Do Q " if image and i == 0 else b""
        objects[100 + 2 * i] = (
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]"
            b"/Resources<</Font<</F1 5 0 R/F2 7 0 R>>%s>>/Contents %d 0 R>>" % (photo, 101 + 2 * i)
        )
        objects[101 + 2 * i] = _stream(draw + b"BT 40 780 Td " + lines + b"ET")
    return _pdf(objects)


def _png(width: int, height: int) -> bytes:
    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    raw, stride = _noise_image(width, height), width * 3
    rows = b"".join(b"\0" + raw[y * stride : (y + 1) * stride] for y in range(height))
    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\0\0\0"
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b"")


def realistic_docx(paragraphs: int, image: tuple[int, int] | None = None) -> bytes:
    document = Document()
    document.add_heading("Synthetic Candidate", 0)
    if image:
        document.add_picture(io.BytesIO(_png(*image)))
    for i in range(paragraphs):
        document.add_paragraph(f"Synthetic role {i}: Python and SQL delivery", style="List Bullet")
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


_VALID = realistic_pdf(1)
MALFORMED_PDFS = {
    "header_only": b"%PDF-1.4\n",
    "random_bytes": b"%PDF-1.4\n" + random.Random(3).randbytes(200_000),
    "truncated": _VALID[: len(_VALID) // 2],
    "missing_end": _VALID[:-40],
    "bad_xref_offset": _VALID.replace(b"startxref\n", b"startxref\n9999999", 1),
    "no_pages": _pdf({1: b"<</Type/Catalog>>"}),
    "page_tree_loop": _pdf(
        {1: b"<</Type/Catalog/Pages 2 0 R>>", 2: b"<</Type/Pages/Parent 2 0 R/Kids[2 0 R]/Count 1>>"}
    ),
    "corrupt_stream": _VALID.replace(b"x\xda", b"zz"),
}
