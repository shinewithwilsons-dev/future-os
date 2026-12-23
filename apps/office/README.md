# Future Office 0.5 (Future Write, Sheets, Slides, Draw, Notes, Calendar and Mail)

- **Future Office hub** (`future-office`): one window with a tile for each app and a list of your recent documents.
- **Future Write** (`future-write`): the word processor.

## Future Write features
- Ribbon tabs: File, Home, Insert, Design, Layout, References, Review and View, with a quick-access bar, a status bar (page, word count, zoom slider) and real pages on screen.
- **Home:** paste, cut, copy, Format Painter; font, size, grow and shrink, change case, clear formatting; bold, italic, underline, strikethrough, subscript and superscript; text outline, highlight and font colour; bullets, numbering and letters; indent; sort; show ¶ marks; the four alignments; line spacing; shading and borders; styles (Normal, No Spacing, Heading 1-3, Title, Subtitle, Quote); Find, Replace and Select all.
- **Insert:** page break, table (header row, banded rows), pictures (stored inside the file), horizontal line, hyperlink, date and time, text box, symbols.
- **Design:** heading colour themes, page colour, watermark.
- **Layout:** margins, orientation, page size (A4, Letter, A5, Legal), paragraph indent and spacing, table rows and columns, merging cells.
- **References:** table of contents built from your headings, footnotes.
- **Review:** word count (pages, words, characters, paragraphs), Read Aloud, comments, restrict editing.
- **View:** zoom (25-400 %, Ctrl+mouse wheel), page width, dark page, focus mode.
- **Files:**
  - Saves to **.mydoc**, a ZIP holding `mimetype`, `meta.json`, `content.html` and `media/`. Pictures are kept inside the file.
  - Can also save as .odt, .docx (through LibreOffice), .html, .md and .txt, and can export to PDF and print.
  - Opens .docx, .doc, .odt and .rtf (through LibreOffice), plus .html, .md and .txt.
  - Saves a recovery copy every 2 minutes to `~/.local/share/future-office/recovery/`.
- Keyboard shortcuts work as you'd expect: Ctrl+B, I, U, L, E, R and J; Ctrl+] and Ctrl+[; Ctrl+Enter for a page break; Ctrl+K for a link; Ctrl+F and Ctrl+H; Ctrl+Alt+1, 2 and 3 for headings.

## Added in Phase 2
- **Spell check as you type** (Enchant/Hunspell, British English first). Mistakes get a red wavy underline. Right-click a word for suggestions, Ignore All or Add to Dictionary. Press F7 to jump to the next mistake. Your own words are saved to `~/.config/future-office/words.txt`.
- **Headers and footers** (Insert tab). Split the text into left, centre and right with `|`. The fields `{page}`, `{pages}`, `{date}` and `{title}` fill in automatically, and the Page Number button adds "Page N of M". They appear on screen, when printing and in PDFs.
- **Track Changes** (Review tab, Ctrl+Shift+T). New text shows in blue and underlined; deleted text shows in red and struck through. Accept All and Reject All resolve them. Tracked changes are saved in the .mydoc file.
- **Columns** (Layout tab). Puts text side by side in 2 or 3 columns. Text does not yet flow from one column into the next.
- **Mail merge** (Mailings tab):
  - Select Recipients takes a CSV file (save a spreadsheet as CSV).
  - Insert Merge Field adds a «Field» placeholder.
  - Preview Results shows the first recipient.
  - Finish & Merge makes one page per recipient.
  - Merge to PDF saves the merged pages as a PDF.

## Added in 0.2.1
- **Navigation pane** (View tab or Ctrl+F1) lists your headings. Click one to jump to it.
- **Read Mode** hides the ribbon and locks the text (Esc goes back). **Full Screen** is F11. **Print Preview** shows the real pages, with headers and footers.
- **Links**: Ctrl+click opens web and email links. Hovering shows where a link goes.
- Pressing Enter at the end of a title or heading starts a Normal paragraph.
- Word, OpenDocument, HTML and Markdown files keep the page margins when opened.
- **AutoRecover**: if Write closes unexpectedly, it offers to restore your unsaved work to Documents as "name (recovered).mydoc" next time.
- Saving flushes the file to disk before replacing the old copy.

## Not yet
- Grammar check
- Comments in a side panel
- Text flowing from one column into the next
- Different first-page headers

## Future Sheets (`future-sheets`)
- Ribbon tabs: Home, Insert, Formulas, Data and View, plus a name box and formula bar, sheet tabs and a live SUM/AVERAGE/COUNT readout in the status bar.
- **Formulas:** its own safe engine (nothing is passed to Python's `eval`).
  - References: A1, $A$1, ranges, other sheets (`Sheet2!A1`, `'My sheet'!A1:B3`).
  - Operators: + − * / ^ %, & for joining text, and comparisons.
  - About 40 functions, including SUM, AVERAGE, MIN, MAX, COUNT/COUNTA, IF, IFERROR, AND/OR, ROUND, SUMIF, COUNTIF, AVERAGEIF, VLOOKUP, text functions, and TODAY/NOW/DATE.
  - Errors: #DIV/0!, #REF!, #NAME?, #VALUE!, #CIRC! (circular references).
  - Copy/paste and Fill Down (Ctrl+D) shift relative references the way you'd expect.
  - Inserting or deleting rows and columns rewrites every formula that refers to the moved cells.
- **Formatting:** bold, italic, underline, size, font and fill colours, alignment, and number formats (number, £ currency, percentage, date, decimal places).
- **Data:** AutoSum (Alt+=), sort A→Z and Z→A (a bold header row stays at the top), find, insert and delete rows and columns, import CSV, multiple sheets (double-click a tab to rename it).
- **Charts:** column, bar, line or pie from the selected cells, saveable as a PNG.
- **Files:**
  - Saves to **.mysheet** (ZIP: mimetype, meta.json, sheets.json).
  - Opens and saves **Excel .xlsx**, keeping formulas, bold, colours and number formats.
  - Also handles CSV, opens .ods and .xls through LibreOffice, and can export to PDF and print.
- Undo and redo work for every change.

## Future Slides (`future-slides`)
- Slide panel on the left (drag to reorder; right-click for more), the slide in the middle, speaker notes underneath.
- Six layouts: Title Slide, Title and Content, Section Header, Two Content, Title Only and Blank. "Click to add…" boxes don't show in the slide show or exports until you type in them.
- Text boxes with fonts, sizes, bold, italic, underline, strikethrough, colours, bullets, numbering and alignment.
- Shapes (rectangle, rounded rectangle, oval, triangle, arrow, line) with fill and outline colours and text inside. Pictures, including pasted ones. Drag the corner handle to resize; Shift keeps the shape's proportions.
- Bring to front, send to back, rotate, copy, paste, duplicate (Ctrl+D), arrow keys to nudge, undo and redo.
- Six themes (Clean, Sunset, Midnight, Forest, Slate, Paper), widescreen or 4:3 slides, background colours.
- Transitions: Fade, Push and Wipe, per slide or for all slides.
- Slide show (F5, or Shift+F5 from the current slide): arrows, Space or click to move; B or W for a black or white screen; type a number and press Enter to jump; Esc to end.
- Files: its own **.myslides** format, PowerPoint **.pptx** (open and save), and .odp/.ppt through LibreOffice. Exports a PDF or one PNG picture per slide, and prints.

The .myslides format is a ZIP with `mimetype` (application/x-future-myslides), `meta.json`, `slides.json` and `media/`.
Slides are 1280 x 720 units (96 dpi), so 1 unit = 9525 EMU in PowerPoint and point sizes match.

## Future Draw (`future-draw`)
- Diagrams, flowcharts, flyers and posters on A4, A3, A5, Letter, A2 poster, square social-post or widescreen pages, portrait or landscape. Several pages per file.
- Ten shapes (including diamond, hexagon, parallelogram, star and speech bubble), lines with arrowheads at one or both ends, dashed lines, text boxes and pictures.
- Dot grid and snap-to-grid (View tab), Align and Distribute (Arrange), colour schemes and page colours.
- Saves **.mydraw** (same ZIP layout as .myslides with its own mimetype application/x-future-mydraw). Exports PDF, SVG and PNG, and saves .pptx. Opens SVG, PNG and JPEG pictures as a new drawing.
- Built on the same drawing engine as Future Slides, so fixes to one help both.

## Tests
    QT_QPA_PLATFORM=offscreen python3 -m pytest tests     # 48 tests

## Future Notes (added in 0.5)
`future-notes`: a notebook app. Screenshot: screenshot-notes.png.
- Notebooks with coloured **sections** (rename, recolour, reorder, delete) and **pages** (add, duplicate, reorder, move to another section).
- Rich text: size, bold, italic, underline, strikethrough, highlight, colour, two heading levels, bullets, numbering, tables, pictures (insert or paste) and a date stamp.
- **To-do boxes** (Ctrl+1). Click a box to tick it and the line is struck through. The page list shows "2/5 done".
- **Tags:** To do, Important, Question and Idea. Filter by tag, and **search every page** (Ctrl+E) with a snippet of each match.
- Saves by itself a second after you stop typing, and on close. Export a page to PDF, HTML or text.
- **.mynotes** format: a ZIP holding `mimetype`, `notebook.json` (sections, pages, tags), `pages/<id>.html` and `media/`. The default notebook is `~/Documents/Notebook.mynotes`.

## Future Calendar (added in 0.5)
`future-calendar`: screenshots screenshot-calendar.png (week) and screenshot-calendar-month.png.
- **Views:** Day, Week (hour grid, with all-day events across the top and a red line for now), Month and Agenda (the next 60 days). Keys: T for today, Left and Right to move, D, W, M and A to switch views.
- **Events:** title, calendar, all day, start and end (moving the start keeps the length), location and notes. Double-click an empty slot to add one; click an event to edit it.
- **Repeats:** daily, weekdays, weekly, every 2 weeks, monthly and yearly, forever or for N times or until a date. You can delete just one occurrence or all of them.
- **Reminders:** from "at the start" to a week before, shown as desktop notifications while the calendar is open.
- **Calendars:** Personal and Work to start, plus your own, each with a colour you can show or hide. **UK bank holidays** (England and Wales, with substitute days) are built in.
- **Standard .ics files** in `~/.local/share/future-office/calendars/`. Import an .ics file (for example from Google or Outlook; duplicates are skipped) and export any calendar. Search finds events by title, place or notes.

## Future Mail (added in 0.5)
`future-mail`: screenshots screenshot-mail.png and screenshot-mail-phishing.png.
- **Accounts:** any IMAP and SMTP account. Type your address and the server settings fill in for Gmail, Outlook.com and Hotmail, iCloud, Yahoo, AOL, GMX and BT. Gmail, iCloud and Yahoo need an app password, and the dialog says so. Passwords are kept in the desktop keyring (KWallet), never in plain settings.
- **Three panes:** folders with unread counts, the message list (sender, subject, preview, date, star, paperclip) and the reading pane. It checks for mail every 5 minutes and with Send / receive (F5).
- **Offline copy:** the newest 300 messages per folder, then everything new, are kept in `~/.local/share/future-office/mail/`, so mail can be read and searched without a connection. Search one folder or all folders.
- **Writing:** new mail, reply, reply all, forward (attachments included), Cc and Bcc (Bcc is never shown to the others), attachments and a signature. Sent mail is filed in Sent. If you're offline, the message waits in the Outbox and goes at the next sync.
- **Actions:** star, read and unread, move, and delete (to Trash). Keys: Ctrl+N, Ctrl+R, Ctrl+Shift+R, Ctrl+L, Delete, Ctrl+Q and Ctrl+U.
- **Safety:**
  - Pictures from the internet are blocked, so senders can't track when you open their mail.
  - Scripts, forms and frames are removed.
  - A red warning appears when a link's text shows one website but goes to another.
  - Programs and double extensions (invoice.pdf.exe) are flagged.
  - Attachments are virus-scanned with ClamAV before they open.
  - Clicking a link asks first and shows the real address.
