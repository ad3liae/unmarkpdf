# unmarkpdf

Remove annotations (Preview, Acrobat, Apple Pencil markup) and clear filled-in form fields to get a clean, unmarked PDF.

```
python3 unmarkpdf.py in.pdf -o out.pdf
```

## Install

```
pip install -r requirements.txt
```

Only [pikepdf](https://github.com/pikepdf/pikepdf) (built on qpdf) is needed.

## What it removes

Viewers such as macOS Preview, Adobe Acrobat, iPad Markup (Apple Pencil) and PDF Expert save your markup
as annotations: separate objects on top of the page. unmarkpdf deletes them and leaves the page itself untouched.

| Removed by default | Kept by default |
|---|---|
| Pen strokes (`Ink`), highlights, underlines, strike-outs (`Highlight`, `Underline`, `StrikeOut`, `Squiggly`) | Links (`Link`) |
| Sticky notes and their pop-ups (`Text`, `Popup`), text boxes (`FreeText`) | Form fields (their values are cleared, see below) |
| Shapes and lines (`Square`, `Circle`, `Line`, `Polygon`, `PolyLine`), `Caret` | Page content, bookmarks, metadata |
| Stamps, including signatures that Preview adds as a stamp or ink (`Stamp`, `Ink`) | Attachments of the document itself (not annotation attachments) |
| Attached files and sounds on annotations (`FileAttachment`, `Sound`), unapplied `Redact` marks | |

Form fields:

- By default the values are cleared and the fields stay, so the PDF is a blank fillable form again.
  Text and choice fields go back to their default value (or empty), checkboxes and radio buttons to off.
  The visible text in each field is redrawn too, with the field's border and background kept.
- `--remove-fields` deletes the form entirely, so the page has no input boxes.
- Signed signature fields are kept by default (the tool says so). `--remove-fields` removes them.
- Hybrid Acrobat forms that also carry XFA data: the XFA part is dropped, because Acrobat would otherwise
  show the old values from it. XFA-only forms are left as they are.

The output is a full rewrite of the file, not an incremental update, so earlier saved revisions that still
held the annotations are not carried over.

## Usage

```
python3 unmarkpdf.py in.pdf -o out.pdf                  # remove markup, clear the form
python3 unmarkpdf.py ./pdfs/ -o ./clean/                # every PDF in a folder (recursively), same layout
python3 unmarkpdf.py a.pdf b.pdf -o ./clean/            # several files into a folder
python3 unmarkpdf.py in.pdf --dry-run                   # show what would be removed, write nothing
python3 unmarkpdf.py in.pdf --in-place                  # overwrite the input
python3 unmarkpdf.py in.pdf -o out.pdf --only Ink       # only pen strokes
python3 unmarkpdf.py in.pdf -o out.pdf --remove-fields  # delete form fields instead of clearing them
```

```
$ python3 unmarkpdf.py form.pdf -o clean.pdf
form.pdf: 3 pages, removed 12 annotation(s) (Ink 8, Highlight 2, Text 1, Popup 1), cleared 4 form field(s) -> clean.pdf
```

| Option | Default | Description |
|---|---|---|
| inputs (positional) | required | PDF files or folders. Folders are searched recursively; hidden files are skipped |
| `-o`, `--output` | required unless `--dry-run` / `--in-place` | Output PDF. For a folder or several inputs, an output folder |
| `--dry-run` | off | Print what would be removed and cleared, write nothing |
| `--in-place` | off | Overwrite the input files |
| `--only TYPES` | all | Remove only these annotation types, comma separated, e.g. `Ink,Highlight` (case-insensitive). Pop-ups of removed annotations go too |
| `--keep TYPES` | `Link` | Annotation types to keep. `--keep ""` removes links too |
| `--remove-fields` | off | Delete form fields entirely instead of clearing them |
| `--keep-forms` | off | Leave form fields and their values alone |
| `--password PW` | | Password for encrypted PDFs. The output is written without encryption |

## Limits

- Markup that was flattened into the page (a scan, a "flattened" export, print to PDF) is part of the page
  content and cannot be told apart from it. This tool does not touch it.
- Document metadata (author, XMP edit history) is not changed.

## Development

```
pip install -r requirements-dev.txt
python3 -m pytest tests
```

The tests build their PDFs in code (`tests/make_fixtures.py`). Do not commit real PDFs: they may contain
private data (`*.pdf` is in `.gitignore`).

## License

MIT ([LICENSE](LICENSE)).
