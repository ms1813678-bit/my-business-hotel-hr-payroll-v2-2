# Direct print (optional, off by default)

Browser print (the print button, the browser dialog) always works and is not replaced.

## Turn it on
1. A printer must be installed in Windows on the hotel laptop (it must appear in Settings > Printers).
2. Put `DIRECT_PRINT_ENABLED=true` in `.env` and restart the program.
3. Optional, recommended for PDF: install the free SumatraPDF (https://www.sumatrapdfreader.org). If it is not in its usual folder, set `SUMATRA_PDF_PATH` in `.env`. Without it the program uses the Windows "print to" action of the program that opens PDF files; the Edge viewer alone is not reliable for that.
4. Word and Excel files print through Word/Excel or WPS if one of them registers the Windows "print to" action.

## What happens
The "Direct print" button fetches the same export the download link gives, stages it in `var/print-spool`, and opens ONE confirm page (document name, type, printer list). Nothing prints until "Print now" is pressed. Staged files are deleted when cancelled, expired (10 minutes) or about 3 minutes after printing. An audit row records who, the document name, type and printer, never the content. If anything fails, the browser opens the file so the normal print path still works.

## Limits
Local only, no cloud, no new package. Windows only (other systems show a message). Windows behavior has not been run on a real printer by the author of this change.
