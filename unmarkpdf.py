#!/usr/bin/env python3
"""Remove annotations and clear form fields from PDFs, back to a clean, unmarked copy.

Removes the markup that viewers add on top of the page (macOS Preview, Acrobat, iPad Markup /
Apple Pencil, PDF Expert, ...): pen strokes (Ink), highlights, underlines, sticky notes, text
boxes, shapes, stamps and signatures drawn as stamps, attachments, and their pop-ups. Links stay.
Values typed into form fields are cleared and the fields are kept, so the form can be filled in
again (--remove-fields deletes the fields instead).

Marks that were flattened into the page content (scans, "flattened" exports) are not touched.

Usage:
  python3 unmarkpdf.py in.pdf -o out.pdf
  python3 unmarkpdf.py ./pdfs/ -o ./clean/          # every PDF in a folder (recursively)
  python3 unmarkpdf.py in.pdf --dry-run             # show what would be removed, write nothing
  python3 unmarkpdf.py in.pdf -o out.pdf --only Ink,Highlight

Requires: pip install pikepdf
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

try:
    import pikepdf
    from pikepdf import Array, Dictionary, Name
except ImportError:
    sys.exit("pikepdf is required:  pip install pikepdf")

# Annotation subtypes that belong to the document itself rather than to a reader's markup.
DEFAULT_KEEP = {"Link"}
# Never removed as markup: handled by the form options.
FORM_SUBTYPES = {"Widget"}

FF_RADIO = 1 << 15
FF_PUSHBUTTON = 1 << 16


def parse_types(text):
    """'Ink, highlight' -> {'Ink', 'Highlight'} (case-insensitive, leading slash allowed)."""
    if not text:
        return set()
    known = {t.lower(): t for t in ["Text", "Link", "FreeText", "Line", "Square", "Circle", "Polygon", "PolyLine", "Highlight", "Underline", "Squiggly", "StrikeOut", "Stamp", "Caret", "Ink", "Popup", "FileAttachment", "Sound", "Movie", "Widget", "Screen", "PrinterMark", "TrapNet", "Watermark", "3D", "Redact", "Projection", "RichMedia"]}
    out = set()
    for t in text.split(","):
        t = t.strip().lstrip("/")
        if t:
            out.add(known.get(t.lower(), t))
    return out


def subtype(annot):
    st = annot.get("/Subtype")
    return str(st)[1:] if st is not None else "Unknown"


def same(a, b):
    """True if a and b are the same PDF object (indirect objects compared by object id)."""
    try:
        if a.is_indirect and b.is_indirect:
            return a.objgen == b.objgen
    except AttributeError:
        pass
    return a is b


# --------------------------------------------------------------------------- annotations

def remove_annotations(pdf, only=None, keep=DEFAULT_KEEP, dry_run=False):
    """Remove markup annotations from every page. Returns a Counter of removed subtypes."""
    removed = Counter()
    for page in pdf.pages:
        annots = page.obj.get("/Annots")
        if annots is None:
            continue
        annots = list(annots)

        def is_markup(a):
            st = subtype(a)
            if st in FORM_SUBTYPES:
                return False  # form fields: see clear_forms / remove_fields
            if st == "Popup":
                return False  # decided below, together with its parent
            if st in keep:
                return False
            return only is None or st in only

        gone = [a for a in annots if is_markup(a)]
        kept = []
        for a in annots:
            if any(same(a, g) for g in gone):
                continue
            if subtype(a) == "Popup":
                parent = a.get("/Parent")
                if parent is not None:
                    if any(same(parent, g) for g in gone):
                        gone.append(a)
                        continue
                elif "Popup" not in keep and (only is None or "Popup" in only):
                    gone.append(a)  # orphan pop-up
                    continue
            kept.append(a)

        if not gone:
            continue
        removed.update(subtype(a) for a in gone)
        if dry_run:
            continue
        # drop the back-reference from kept annotations to removed pop-ups
        for a in kept:
            p = a.get("/Popup")
            if p is not None and any(same(p, g) for g in gone):
                del a["/Popup"]
        if kept:
            page.obj["/Annots"] = Array(kept)
        else:
            del page.obj["/Annots"]
    return removed


# --------------------------------------------------------------------------- forms

def inherited(field, key):
    """Field attribute, looked up through /Parent like the spec says (FT, Ff, V, DV, DA)."""
    node, depth = field, 0
    while node is not None and depth < 64:
        if key in node:
            return node[key]
        node, depth = node.get("/Parent"), depth + 1
    return None


def terminal_fields(acroform):
    """Yield (field, widgets) for every terminal field in the field tree."""
    seen = set()

    def walk(node, depth=0):
        if depth > 64:
            return
        if node.is_indirect:
            if node.objgen in seen:
                return
            seen.add(node.objgen)
        kids = node.get("/Kids")
        # kids that have a /T are fields; kids without one are this field's widgets
        child_fields = [k for k in kids if "/T" in k] if kids is not None else []
        if child_fields:
            for k in child_fields:
                yield from walk(k, depth + 1)
            return
        widgets = list(kids) if kids is not None else [node]  # merged field/widget dictionary
        yield node, widgets

    for f in acroform.get("/Fields", []):
        yield from walk(f)


def widget_state(widget, value):
    """Appearance state a checkbox/radio widget shows for a field value: the value if the widget
    has an 'on' appearance with that name, otherwise Off."""
    ap = widget.get("/AP")
    normal = ap.get("/N") if ap is not None else None
    if value is not None and value != Name.Off and isinstance(normal, Dictionary) and value in normal:
        return value
    return Name.Off


def text_value(v):
    if v is None:
        return b""
    if isinstance(v, pikepdf.String):
        return bytes(v)
    if isinstance(v, Array):
        return b"\0".join(text_value(x) for x in v)
    return str(v).encode()


def is_filled(field, ft, widgets):
    """True if the field differs from its default (/DV, or empty / Off when there is none)."""
    dv = inherited(field, "/DV")
    if ft == "Btn":
        v = inherited(field, "/V")
        default = dv if dv is not None else Name.Off
        if (v if v is not None else Name.Off) != default:
            return True
        return any(w.get("/AS", Name.Off) != widget_state(w, default) for w in widgets)
    return text_value(field.get("/V")) != text_value(dv)


def clear_forms(pdf, dry_run=False):
    """Clear values of form fields, keep the fields. Returns (cleared, skipped_signatures, notes)."""
    notes = []
    root = pdf.Root
    acro = root.get("/AcroForm")
    if acro is None:
        return 0, 0, notes
    cleared = skipped_sig = 0
    need_appearances = False
    for field, widgets in terminal_fields(acro):
        ft = inherited(field, "/FT")
        ft = str(ft)[1:] if ft is not None else ""
        if ft == "Sig":
            if field.get("/V") is not None:
                skipped_sig += 1
            continue
        flags = int(inherited(field, "/Ff") or 0)
        if ft == "Btn" and flags & FF_PUSHBUTTON:
            continue
        if not is_filled(field, ft, widgets):
            continue
        cleared += 1
        if dry_run:
            continue
        dv = inherited(field, "/DV")
        if ft == "Btn":
            default = dv if dv is not None else Name.Off
            field["/V"] = default
            for w in widgets:
                w["/AS"] = widget_state(w, default)
        else:  # Tx, Ch
            if dv is not None:
                field["/V"] = dv
            elif "/V" in field:
                del field["/V"]
            for k in ("/RV", "/I"):
                if k in field:
                    del field[k]
            # the text shown on the page lives in the widget's appearance stream, which still
            # holds the old value: it is redrawn below (qpdf replaces only the /Tx BMC..EMC
            # text part, so borders and backgrounds stay)
            need_appearances = True
    if need_appearances and not dry_run:
        acro["/NeedAppearances"] = True
        try:
            pdf.generate_appearance_streams()
        except Exception as e:  # noqa: BLE001 - viewers regenerate them anyway (NeedAppearances)
            notes.append(f"could not regenerate field appearances ({e}); viewers will redraw them")
    if "/XFA" in acro:
        if len(acro.get("/Fields", [])) > 0:
            if not dry_run:
                del acro["/XFA"]  # stale XFA data would show the old values in Acrobat
            notes.append("dropped the XFA form data (the regular form fields are kept)")
        else:
            notes.append("XFA-only form: its values are not cleared")
    if skipped_sig:
        notes.append(f"kept {skipped_sig} signed signature field(s); use --remove-fields to drop them")
    return cleared, skipped_sig, notes


def remove_fields(pdf, dry_run=False):
    """Delete the form entirely: widgets on every page and the AcroForm. Returns field count."""
    acro = pdf.Root.get("/AcroForm")
    n = sum(1 for _ in terminal_fields(acro)) if acro is not None else 0
    if not dry_run:
        for page in pdf.pages:
            annots = page.obj.get("/Annots")
            if annots is None:
                continue
            kept = [a for a in annots if subtype(a) not in FORM_SUBTYPES]
            if len(kept) != len(annots):
                if kept:
                    page.obj["/Annots"] = Array(kept)
                else:
                    del page.obj["/Annots"]
        if acro is not None:
            del pdf.Root["/AcroForm"]
    return n


# --------------------------------------------------------------------------- driver

def unmark(src, dst, args):
    """Process one file. Returns a one-line summary."""
    only = parse_types(args.only) or None
    keep = parse_types(args.keep) if args.keep is not None else set(DEFAULT_KEEP)
    with pikepdf.open(src, password=args.password or "", allow_overwriting_input=args.in_place) as pdf:
        removed = remove_annotations(pdf, only=only, keep=keep, dry_run=args.dry_run)
        notes = []
        cleared = deleted = 0
        if args.remove_fields:
            deleted = remove_fields(pdf, dry_run=args.dry_run)
        elif not args.keep_forms:
            cleared, _, notes = clear_forms(pdf, dry_run=args.dry_run)
        parts = [f"{len(pdf.pages)} pages"]
        n = sum(removed.values())
        detail = ", ".join(f"{k} {v}" for k, v in removed.most_common())
        parts.append(f"{'would remove' if args.dry_run else 'removed'} {n} annotation(s)"
                     + (f" ({detail})" if detail else ""))
        if args.remove_fields:
            parts.append(f"{'would delete' if args.dry_run else 'deleted'} {deleted} form field(s)")
        elif not args.keep_forms:
            parts.append(f"{'would clear' if args.dry_run else 'cleared'} {cleared} form field(s)")
        if pdf.is_encrypted:
            notes.append("the input was encrypted; the output is not")
        if not args.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            # full rewrite (not an incremental update), so earlier revisions holding the
            # removed annotations are not carried over
            pdf.save(dst)
    line = f"{src}: " + ", ".join(parts) + ("" if args.dry_run else f" -> {dst}")
    return line, notes


def collect(inputs):
    """[(source, relative path)] for files, and PDFs inside folders (recursively)."""
    out = []
    for i in inputs:
        p = Path(i).expanduser()
        if p.is_dir():
            files = sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() == ".pdf"
                           and not any(part.startswith(".") for part in f.relative_to(p).parts))
            out += [(f, f.relative_to(p)) for f in files]
        elif p.is_file():
            out.append((p, Path(p.name)))
        else:
            sys.exit(f"not found: {i}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="PDF files or folders")
    ap.add_argument("-o", "--output", help="output PDF, or output folder for several inputs / a folder")
    ap.add_argument("--dry-run", action="store_true", help="show what would be removed, write nothing")
    ap.add_argument("--in-place", action="store_true", help="overwrite the input files")
    ap.add_argument("--only", metavar="TYPES",
                    help="remove only these annotation types, comma separated (e.g. Ink,Highlight)")
    ap.add_argument("--keep", metavar="TYPES",
                    help="annotation types to keep (default: Link). Pass '' to remove links too")
    forms = ap.add_mutually_exclusive_group()
    forms.add_argument("--remove-fields", action="store_true",
                       help="delete form fields entirely instead of clearing their values")
    forms.add_argument("--keep-forms", action="store_true", help="leave form fields and their values alone")
    ap.add_argument("--password", help="password for encrypted PDFs")
    args = ap.parse_args(argv)

    if args.dry_run and args.in_place:
        ap.error("--dry-run and --in-place cannot be combined")
    if not args.dry_run and not args.in_place and not args.output:
        ap.error("-o/--output is required (or use --dry-run / --in-place)")
    if args.output and args.in_place:
        ap.error("-o/--output and --in-place cannot be combined")

    files = collect(args.inputs)
    if not files:
        sys.exit("no PDF files found")
    to_dir = args.output and (len(files) > 1 or any(Path(i).is_dir() for i in args.inputs)
                              or Path(args.output).is_dir())
    failed = 0
    for src, rel in files:
        if args.in_place:
            dst = src
        elif args.dry_run:
            dst = None
        else:
            dst = Path(args.output) / rel if to_dir else Path(args.output)
            if dst.resolve() == src.resolve():
                sys.exit(f"output would overwrite the input: {src} (use --in-place)")
        try:
            line, notes = unmark(src, dst, args)
        except pikepdf.PasswordError:
            print(f"{src}: encrypted, pass --password", file=sys.stderr)
            failed += 1
            continue
        except pikepdf.PdfError as e:
            print(f"{src}: cannot read PDF ({e})", file=sys.stderr)
            failed += 1
            continue
        print(line)
        for n in notes:
            print(f"  note: {n}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
