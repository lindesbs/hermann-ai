"""Erzeugt kleine Testdokumente (PDF von Hand, DOCX/ODT/XLSX mit den Parser-Bibliotheken)."""
import io


def make_pdf(pages: list[str], title: str | None = None) -> bytes:
    """Minimales PDF mit Textebene (Helvetica, WinAnsi). Leerer Seitentext = Seite ohne Text (wie ein Scan)."""
    objs: list[bytes] = []
    n_pages = len(pages)
    page_ids = [4 + 2 * i for i in range(n_pages)]
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {n_pages} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for i, text in enumerate(pages):
        lines = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in text.splitlines()]
        body = "BT /F1 11 Tf 14 TL 50 800 Td " + " ".join(f"({ln}) Tj T*" for ln in lines) + " ET" if lines else ""
        stream = body.encode("cp1252")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {page_ids[i] + 1} 0 R >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    info_id = None
    if title:
        objs.append(f"<< /Title ({title}) >>".encode("cp1252"))
        info_id = len(objs)
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for num, obj in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % num + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    trailer = f"<< /Size {len(objs) + 1} /Root 1 0 R" + (f" /Info {info_id} 0 R" if info_id else "") + " >>"
    out.write(f"trailer\n{trailer}\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_docx() -> bytes:
    import docx

    d = docx.Document()
    d.core_properties.title = "Handbuch Heizung"
    d.add_heading("Handbuch Heizung", level=1)
    d.add_paragraph("Einleitung zur Heizungsanlage im Keller.")
    d.add_heading("Wartung", level=2)
    d.add_paragraph("Der Brenner wird jährlich im Oktober gewartet.")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Teil", "Intervall"
    table.cell(1, 0).text, table.cell(1, 1).text = "Filter", "halbjährlich"
    d.add_heading("Störungen", level=2)
    d.add_paragraph("Bei Fehler F28 den Gasdruck prüfen.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_odt() -> bytes:
    from odf.opendocument import OpenDocumentText
    from odf.text import H, P

    d = OpenDocumentText()
    d.text.addElement(H(outlinelevel=1, text="Reiseplanung"))
    d.text.addElement(P(text="Wir fahren im Juni an die Ostsee."))
    d.text.addElement(H(outlinelevel=2, text="Packliste"))
    d.text.addElement(P(text="Sonnencreme, Badehose und Fahrradhelm."))
    buf = io.BytesIO()
    d.write(buf)
    return buf.getvalue()


def make_xlsx() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws.append(["Posten", "Betrag"])
    ws.append(["Miete", 950])
    ws.append(["Strom", 80.5])
    ws2 = wb.create_sheet("Leer")
    ws2.append([None])
    ws3 = wb.create_sheet("Konten")
    ws3.append(["Girokonto", "Sparkasse"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
