import sys
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Name

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_fixtures as fx

import unmarkpdf


def subtypes(pdf, page=0):
    return [str(a.Subtype)[1:] for a in pdf.pages[page].obj.get("/Annots", [])]


def fields(pdf):
    return {str(f.get("/T")): (f, w) for f, w in unmarkpdf.terminal_fields(pdf.Root.AcroForm)}


def all_text(path):
    """Every string and stream in the file, to check that nothing of the old data is left."""
    out = []
    with pikepdf.open(path) as pdf:
        for obj in pdf.objects:
            if isinstance(obj, pikepdf.Stream):
                try:
                    out.append(obj.read_bytes())
                except pikepdf.PdfError:
                    pass
            out.append(repr(obj).encode())
    return b"\n".join(out)


@pytest.fixture
def marked(tmp_path):
    pdf = fx.add_signature(fx.add_markup(fx.form_pdf()))
    p = tmp_path / "marked.pdf"
    pdf.save(p)
    return p


def run(*argv):
    return unmarkpdf.main([str(a) for a in argv])


def test_default_removes_markup_keeps_links_and_fields(marked, tmp_path):
    out = tmp_path / "out.pdf"
    assert run(marked, "-o", out) == 0
    with pikepdf.open(out) as pdf:
        st = subtypes(pdf)
        assert "Link" in st
        assert st.count("Widget") == 6  # text, checkbox, 2 radios, choice, signature
        assert not set(st) - {"Link", "Widget"}


def test_form_values_cleared(marked, tmp_path):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out)
    with pikepdf.open(out) as pdf:
        f = fields(pdf)
        assert "/V" not in f["name"][0]
        assert "/V" not in f["city"][0]
        assert f["agree"][0].V == Name.Off
        assert all(w.AS == Name.Off for w in f["agree"][1])
        assert f["color"][0].V == Name.Off
        assert all(w.AS == Name.Off for w in f["color"][1])
        # the visible text is gone from the appearance stream, the border is kept
        ap = f["name"][1][0].AP.N.read_bytes()
        assert b"Alice" not in ap
        assert b" re" in ap
    data = all_text(out)
    for old in (b"Alice Example", b"my note", b"typed on top"):
        assert old not in data


def test_signature_kept_by_default(marked, tmp_path, capsys):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out)
    assert "signature" in capsys.readouterr().out
    with pikepdf.open(out) as pdf:
        assert "/V" in fields(pdf)["sig1"][0]


def test_default_value_is_restored(tmp_path):
    pdf = fx.form_pdf()
    f = pdf.Root.AcroForm.Fields[0]  # "name"
    f["/DV"] = pikepdf.String("default text")
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    pdf.save(src)
    run(src, "-o", out)
    with pikepdf.open(out) as pdf:
        assert str(fields(pdf)["name"][0].V) == "default text"


def test_remove_fields(marked, tmp_path):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out, "--remove-fields")
    with pikepdf.open(out) as pdf:
        assert subtypes(pdf) == ["Link"]
        assert "/AcroForm" not in pdf.Root


def test_keep_forms(marked, tmp_path):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out, "--keep-forms")
    with pikepdf.open(out) as pdf:
        assert str(fields(pdf)["name"][0].V) == "Alice Example"
        assert set(subtypes(pdf)) == {"Link", "Widget"}


def test_only(marked, tmp_path):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out, "--only", "ink,Highlight", "--keep-forms")
    with pikepdf.open(out) as pdf:
        st = subtypes(pdf)
        assert "Ink" not in st and "Highlight" not in st
        assert {"Text", "FreeText", "Stamp", "Popup", "Link"} <= set(st)


def test_popup_follows_parent(marked, tmp_path):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out, "--keep", "Text,Link", "--keep-forms")
    with pikepdf.open(out) as pdf:
        st = subtypes(pdf)
        assert st.count("Text") == 1
        assert st.count("Popup") == 1  # the note's pop-up stays, the orphan goes


def test_keep_empty_removes_links(marked, tmp_path):
    out = tmp_path / "out.pdf"
    run(marked, "-o", out, "--keep", "")
    with pikepdf.open(out) as pdf:
        assert "Link" not in subtypes(pdf)


def test_dry_run_writes_nothing(marked, tmp_path, capsys):
    before = marked.read_bytes()
    assert run(marked, "--dry-run") == 0
    text = capsys.readouterr().out
    assert "would remove 7 annotation(s)" in text
    assert "would clear 4 form field(s)" in text
    assert marked.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["marked.pdf"]


def test_in_place(marked):
    assert run(marked, "--in-place") == 0
    with pikepdf.open(marked) as pdf:
        assert set(subtypes(pdf)) == {"Link", "Widget"}


def test_folder_to_folder(tmp_path):
    src = tmp_path / "in"
    (src / "sub").mkdir(parents=True)
    fx.add_markup(fx.blank_pdf()).save(src / "a.pdf")
    fx.add_markup(fx.blank_pdf(), page_index=1).save(src / "sub" / "b.PDF")
    (src / "note.txt").write_text("x")
    out = tmp_path / "out"
    assert run(src, "-o", out) == 0
    with pikepdf.open(out / "a.pdf") as pdf:
        assert subtypes(pdf) == ["Link"]
    with pikepdf.open(out / "sub" / "b.PDF") as pdf:
        assert subtypes(pdf, 1) == ["Link"]
        assert subtypes(pdf, 0) == []


def test_refuses_to_overwrite_input(marked):
    with pytest.raises(SystemExit):
        run(marked, "-o", marked)


def test_no_markup_is_a_no_op(tmp_path, capsys):
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    fx.blank_pdf().save(src)
    assert run(src, "-o", out) == 0
    assert "removed 0 annotation(s)" in capsys.readouterr().out
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 2


def test_xfa_dropped_when_acroform_fields_exist(tmp_path, capsys):
    pdf = fx.form_pdf()
    pdf.Root.AcroForm["/XFA"] = pdf.make_stream(b"<xdp:xdp>Alice Example</xdp:xdp>")
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    pdf.save(src)
    run(src, "-o", out)
    assert "XFA" in capsys.readouterr().out
    with pikepdf.open(out) as pdf:
        assert "/XFA" not in pdf.Root.AcroForm


def test_encrypted_needs_password(tmp_path, capsys):
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    fx.add_markup(fx.blank_pdf()).save(src, encryption=pikepdf.Encryption(owner="o", user="u"))
    assert run(src, "-o", out) == 1
    assert "--password" in capsys.readouterr().err
    assert run(src, "-o", out, "--password", "u") == 0
    with pikepdf.open(out) as pdf:
        assert subtypes(pdf) == ["Link"]
