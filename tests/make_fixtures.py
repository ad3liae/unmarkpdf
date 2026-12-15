"""Build test PDFs in code (no binary fixtures in the repo)."""
import io

import pikepdf
from pikepdf import Array, Dictionary, Name, String
from reportlab.pdfgen import canvas


def form_pdf(filled=True):
    """One page with a text field, a checkbox, a radio group, a choice field (reportlab)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(400, 400))
    c.drawString(20, 370, "Original page text")
    f = c.acroForm
    f.textfield(name="name", value="Alice Example" if filled else "", x=20, y=300, width=200, height=20)
    f.checkbox(name="agree", checked=filled, x=20, y=260, size=16)
    f.radio(name="color", value="red", selected=filled, x=20, y=220, size=16)
    f.radio(name="color", value="blue", selected=False, x=60, y=220, size=16)
    f.choice(name="city", value="Tokyo" if filled else "", options=["", "Tokyo", "Osaka"],
             x=20, y=180, width=120, height=20)
    c.showPage()
    c.save()
    pdf = pikepdf.open(io.BytesIO(buf.getvalue()))
    # reportlab stores the value as the default (/DV) too; a form filled in a viewer keeps the
    # author's default, so drop it to get a realistic "filled by a user" form
    for f in pdf.Root.AcroForm.Fields:
        if "/DV" in f:
            del f["/DV"]
    return pdf


def annot(pdf, subtype, rect=(10, 10, 50, 50), **extra):
    d = Dictionary(Type=Name.Annot, Subtype=Name("/" + subtype), Rect=Array(list(rect)), **extra)
    return pdf.make_indirect(d)


def add_markup(pdf, page_index=0):
    """Ink, Highlight, Text + Popup, FreeText, Stamp, an orphan Popup and a Link."""
    page = pdf.pages[page_index].obj
    annots = list(page.get("/Annots", []))
    ink = annot(pdf, "Ink", InkList=Array([Array([10, 10, 20, 20, 30, 15])]))
    hl = annot(pdf, "Highlight", QuadPoints=Array([10, 30, 60, 30, 10, 20, 60, 20]))
    note = annot(pdf, "Text", Contents=String("my note"))
    popup = annot(pdf, "Popup", Parent=note)
    note["/Popup"] = popup
    free = annot(pdf, "FreeText", Contents=String("typed on top"), DA=String("/Helv 12 Tf 0 g"))
    stamp = annot(pdf, "Stamp", Name=Name.Approved)
    orphan = annot(pdf, "Popup")
    link = annot(pdf, "Link", A=Dictionary(S=Name.URI, URI=String("https://example.com")))
    annots += [ink, hl, note, popup, free, stamp, orphan, link]
    page["/Annots"] = Array(annots)
    return pdf


def add_signature(pdf, signed=True):
    """A signature field (its widget on page 1), signed or empty."""
    page = pdf.pages[0].obj
    sig = pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Widget, FT=Name.Sig, T=String("sig1"),
        Rect=Array([200, 20, 300, 60]), P=page))
    if signed:
        sig["/V"] = pdf.make_indirect(Dictionary(Type=Name.Sig, Filter=Name("/Adobe.PPKLite"),
                                                 Contents=String(b"\x00" * 16)))
    page["/Annots"] = Array([*list(page.get("/Annots", [])), sig])
    acro = pdf.Root.get("/AcroForm")
    if acro is None:
        pdf.Root["/AcroForm"] = acro = Dictionary(Fields=Array())
    acro["/Fields"].append(sig)
    return pdf


def blank_pdf(pages=2):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(300, 300))
    return pdf
