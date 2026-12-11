import io
import zipfile

from campusbot.extract import extract


def make_pdf(lines):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.showPage()
    c.drawString(72, 800, "Page two: transport layer")
    c.save()
    return buf.getvalue()


def make_office(path, xml):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(path, xml)
    return buf.getvalue()


def test_pdf():
    text = extract(make_pdf(["Computer Networks", "Unit 1: OSI model"]), "cn.pdf")
    assert "OSI model" in text and "transport layer" in text


def test_docx_and_pptx_and_xlsx():
    docx = make_office("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Normalization &amp; BCNF"
                       "</w:t></w:r></w:p><w:p><w:r><w:t>Second line</w:t></w:r></w:p></w:body></w:document>")
    assert extract(docx, "notes.docx") == "Normalization & BCNF\nSecond line"
    pptx = make_office("ppt/slides/slide1.xml", "<p:sld><a:p><a:r><a:t>Deadlocks</a:t></a:r></a:p></p:sld>")
    assert "Deadlocks" in extract(pptx, "os.pptx")
    xlsx = make_office("xl/sharedStrings.xml", "<sst><si><t>Room 204</t></si></sst>")
    assert "Room 204" in extract(xlsx, "seating.xlsx")


def test_text_and_garbage_never_raise():
    assert extract(b"hello\n\n\nworld", "a.txt") == "hello\nworld"
    assert extract(b"%PDF-1.4 broken", "bad.pdf") == ""
    assert extract(b"PK\x03\x04 not a zip", "bad.docx") == ""
    assert extract(b"\x89PNG....", "photo.png") == ""
