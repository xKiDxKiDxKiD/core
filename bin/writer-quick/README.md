# Writer Quick

A lightweight Korean-language text editor that opens a copy of your draft
in LibreOffice Writer on demand. This optional companion runs from the
source tree and does not change the default Writer executable or file associations.

## Run

Use Python 3.10+ with Tk. On Windows, run `python quick.py` or
`pythonw quick.py`. On Linux, run `python3 quick.py` with Tk available.
Pass a text file as the first argument to open it at launch.

- Ctrl+N, Ctrl+O, Ctrl+S and Ctrl+Shift+S create, open, save and save as.
- Ctrl+F searches from the cursor and wraps around.
- Ctrl+Enter or **Writer로 복사** creates a new ODT under
  `~/Writer Quick/` from the current text, including unsaved edits.
  The original stays open. The ODT and text file have separate edit histories.
  Use Writer for styles, images, tables, page layout and Save As DOCX.
- Opening ODT, OTT, FODT, DOC, DOCX or RTF sends it directly to Writer.
- Set `WRITER_QUICK_SOFFICE` to the absolute path of a trusted soffice
  executable to select a specific installation or a build under instdir.
  The ODT is retained if launching fails. Open that file manually after
  correcting the path. Copies accumulate until you manage them.

The text editor supports UTF-8 TXT, MD, LOG, TEXT and extensionless files.
It preserves a UTF-8 BOM and uniform CRLF, LF or CR endings. Mixed line
endings and NUL bytes are refused. Use local regular files. Atomic replacement
can change metadata and hard links. External modification checks use metadata
and do not lock out concurrent writers.

## Verify

Run `python -B -m unittest -v` in this directory. A display is required for
the Tk integration test. Test the handoff manually by editing a note without
saving, pressing Ctrl+Enter and checking both documents. Launching a process
alone does not prove the document opened.

The normal text path loads neither UNO nor the ODT exporter. To measure
startup, compare process launch to a responsive editing window and record
working set under the same machine, input and cache conditions. Test Writer
separately without an existing background instance.
