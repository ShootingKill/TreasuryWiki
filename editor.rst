Editing pages
=============

Choose Visual or Markdown
-------------------------

Press Ctrl+E to edit. Visual opens first. Select Markdown to edit the source directly. Press F6 to read the draft without saving it.

If Review visual conversion appears, open Show Details to compare the original and proposed text. Cancel to stay in Markdown. Switching views alone preserves the source, but editing in Visual can change spacing, list indentation, mixed styles or complex tables.

Undo (Ctrl+Z) and redo (Ctrl+Y) belong to each editing surface. Switching modes after edits can reset its undo history. Save a revision before major changes.

Format text and align images
----------------------------

Select text and right-click > Format, or use the toolbar above the editor. The first menu sets Normal text, a heading or Quote for whole lines, and shows the style at the cursor. B, I, U and the two list buttons sit beside it. Link adds a page or web link; Insert adds an image, table, infobox, reference or symbol. An Edit table menu appears while the cursor is in a table. If the window is narrow, the arrow at the end of the row holds the rest.

More holds font and size (choose an installed font and 6 to 144 pt), text colour, highlight, strikethrough, code, superscript, subscript, alignment and indentation. Underline, font, colours, superscript, subscript, alignment and indentation are available in Visual only.

Highlighted buttons and menu checkmarks show active formatting at the cursor. Click an active style again to turn it off. Superscript and subscript replace each other. In Markdown, inline buttons insert markup rather than switching typing modes.

The heading and Quote choices and the list buttons work on whole lines in both editors: choose once to apply and again to remove, or choose Normal text to clear a heading or quote. They are greyed out in Visual inside table cells, infoboxes and code blocks, which cannot hold that formatting.

To align text, click its paragraph and choose More > Align > Left, Center or Right. An image follows its paragraph. Put the image on its own line in a separate paragraph to center it independently.

To resize an image, point at it in Visual and drag the square in its bottom-right corner. The proportions stay the same, Esc cancels the drag and Ctrl+Z undoes it. This works in text, tables and infoboxes; an infobox widens to fit a larger picture. Right-click a resized image and choose Reset image size to restore it. Canvas pictures cannot be resized this way.

To resize a table in Visual, drag the line to the right of a column, or drag the square at the table's bottom-right corner to resize all columns together. Rows grow to fit their text. To resize an infobox, drag its edge nearest the text or the corner square; drag the line between labels and values to change the label width. Pictures shrink with a narrower column or box. Right-click and choose Reset table size or Reset infobox size to restore the default.

When editing Markdown, leave the wiki style comments in place to preserve extra formatting. Other readers may ignore these styles. If a font looks different on another PC, check whether it is installed there.

Quote or indent a paragraph
---------------------------

Choose Quote (Ctrl+Shift+Q) for quoted material. In Visual and View, a coloured bar, subtle shading and extra spacing distinguish the quotation. In Markdown it starts with >. Choose Quote again in Visual to remove it.

For an ordinary paragraph, use Indent (Ctrl+]) or Outdent (Ctrl+[) in Visual. These commands also appear under right-click > Format. Select several paragraphs to adjust them together. Indentation is independent of Quote and uses wiki style comments rather than Markdown code blocks.

Insert links and images
-----------------------

For a page link, select the words to display, press Ctrl+K and choose an existing page. Without a selection, the page title becomes the label. Follow the link in View or Visual. The "Linked pages and files" list below a page shows backlinks, broken links, attachments and related pages (other pages that share at least one tag with the current page). It is hidden when there is nothing to list.

For a website, select a phrase in one paragraph. Choose Web link (Ctrl+Shift+K) or right-click > Insert > Web link. Enter a full HTTPS or HTTP address. Click the linked words in View or Visual, check the destination and choose Open to launch your browser. Pasting an address alone leaves it as text.

For an image, first upload a PNG or JPEG with Library > Attach files. Return to Edit, place the cursor and choose Image (Ctrl+Shift+I). Select the uploaded image. Attaching a file alone does not put it in the page body.

In View, click an embedded image to open a larger preview. Use + and - to zoom, drag to pan, choose 100% for the original size or Fit to see the whole image. Press Esc to close. Preview zoom does not change page zoom.

If you see Image unavailable, check Browse files and insert the image again. The editor does not load remote images. HTML is shown as text and pasting inserts plain text.

Insert, resize or delete a table
--------------------------------

1. In Visual, place the cursor on a separate line and choose Table (Ctrl+Shift+T). Click a cell to edit it. The first row is the Markdown header.
2. Right-click a cell and open Edit table. Use Row above, Row below, Column left or Column right. The new cell receives the cursor.
3. To remove part of the table, choose Delete row or Delete column and confirm. Keep a header, one data row and one column.
4. To remove the whole table, choose Edit table > Delete table and confirm. Ctrl+Z restores the table and its contents before you leave the editor.

If the menu is missing, switch from View or Markdown to Visual and click inside a cell. Keep each cell to one paragraph.

Insert an infobox
------------------

1. In Visual, choose Infobox (Ctrl+Shift+B) or right-click > Insert > Infobox.
2. Choose Left or Right so the box floats beside the body text, which flows around it.
3. Optionally choose an already-uploaded image and type a sentence to appear below it, across the whole box.
4. Optionally enter facts as "Key: Value" lines, one per line, such as "Capital: Paris". A line without a colon is another full-width sentence.
5. Choose OK. The bordered box is inserted at the cursor.

To change a box, switch to Visual, click inside it and choose Infobox (Ctrl+Shift+B) again, or right-click > Edit infobox. The same window opens with the current side, image, sentence and facts. Make your changes and choose OK. Ctrl+Z undoes the whole change. Formatting inside the box appears there as Markdown codes; leave them in place to keep it. You can also type straight into the cells in Visual.

To remove the whole box, click inside it and use Edit table > Delete table. If a sentence you add in Markdown contains a colon followed by a space, start the line with ": " so it is not split into a key and value.

An infobox needs at least an image, sentence or fact; an empty one is not inserted. Facts accept Markdown such as bold or links. Images shrink to fit the box. An infobox always has two columns.

Add references
--------------

In Edit, place the cursor after a statement and choose Reference (Ctrl+Shift+R) or right-click > Insert > Reference. Enter the source or note. It appears as {{ref: your text}}, which you can edit like ordinary text. Markdown links such as [Title](https://example.org) work inside it.

In View, references become numbered markers and a References section is added at the end of the page. Numbers follow their order on the page. Click a marker to jump to its entry and click the arrow beside the entry to return. A reference must stay within one paragraph; text inside code is left unchanged.

Cite from your library
----------------------

In Edit, place the cursor and choose Insert > Citation from library (Ctrl+Shift+C). Filter by author, title or year, select one or more records and choose Cite. A marker such as {{cite:Smith2020-1a2b3c}} appears. Records come from Library > Research, including BibTeX import.

In View and in PDF export, citations are numbered with your other references and listed in full under References. Citing the same record again reuses its number, and the list updates when you edit the record. Leave the code after the dash unchanged; it is what finds the record. A missing record is shown as missing.

Check spelling
--------------

Misspelled words get a red wavy underline in Visual and Markdown. Right-click one for suggestions, Add to dictionary or Ignore. Ignore lasts until you close the app; added words are kept on this computer. Turn checking off with View > Spell check.

Checking is English only, accepts British and American spellings, and runs on this computer. Code, links and words with capitals inside them, such as DNA, are skipped. It does not check grammar. Names it does not know are underlined until you add them.

Browse the table of contents
-----------------------------

In View, a page with two or more headings shows an expandable table of contents beside the page text. Expand or collapse branches with the arrows, and click a heading to jump straight to it. The list hides automatically while editing or when a page has zero or one headings.

Fold sections while reading
----------------------------

In View, every heading shows a small triangle (▾ open, ▸ folded) to its left. Click anywhere on a heading line to fold or unfold everything beneath it, down to the next heading at the same or a higher level, Wikipedia-style. Folding a top-level heading folds its subsections with it; folding a subsection on its own leaves the rest of the page visible.

Jumping from the table of contents or a reference marker unfolds any folded section above the destination, without disturbing other folds. Folding is a reading convenience only: it is not saved, and reopening or editing a page always starts fully unfolded.

Draw on a canvas
----------------

Choose Page > New canvas for a new drawing page, or Page > Canvas (Ctrl+Shift+D) to add a drawing to the current page. A page holds one canvas. View shows it as a picture with an Edit canvas button above it. Click the picture to zoom in, or click a page card to open that page.

* Cards: double-click empty space, type, then press Ctrl+Enter or click elsewhere. Double-click a card or shape to write in it. Esc cancels.
* Arrows: choose Arrow (A) and drag from one card or shape to another. Connected arrows follow when you move either end. An arrow can also start or end on empty space.
* Page cards: choose the link button to add a card that points to another page. Right-click it and choose Open page. Page cards count as backlinks and appear in the graph.
* Move and size: drag items, or drag around several to select them. Drag the round handle to resize a card or shape. Items snap to a grid; hold Alt to place them freely. Arrow keys nudge the selection, with Shift for bigger steps.
* Colours and copies: pick a colour swatch for the selection and new items. Ctrl+D duplicates, Del deletes, Ctrl+Z and Ctrl+Y undo and redo. Right-click to bring items to the front or send them back.
* Moving around: scroll to move, hold Ctrl and scroll to zoom, or drag with the middle button, the Pan tool or Space. Fit shows everything.

Choose Apply to page, then press Ctrl+S. Cancel asks before discarding changes. The drawing follows your colour scheme.

The drawing is part of the page, so revisions, backups and Drive sync include it, and search finds card and shape text. Each saved revision keeps a full copy.

In Visual the canvas is a picture; deleting it deletes the drawing (Ctrl+Z restores it). Keep it in its own paragraph, outside lists and tables. In Markdown it is a wiki-canvas code block; leave that block unchanged.

Link and add pictures as you type
---------------------------------

In Visual or Markdown, type [[ and part of a page title. Choose a suggestion with the arrow keys and press Enter or Tab, or click it. Press Esc to keep the brackets as text.

Paste a screenshot or a copied image file with Ctrl+V, or drop PNG and JPEG files onto the editor. The picture is stored in the wiki, attached to the page and placed at the cursor. Storing it saves the file at once; the page text is saved when you press Ctrl+S.

Templates, daily notes and PDF
------------------------------

Add the tag "template" to any page to reuse it, then choose Page > New from template. In the template, {{title}} becomes the new title and {{date}} today's date.

Page > Today's note (Ctrl+Alt+T) opens a page named after today's date beneath Journal, creating it if needed. To give new notes a standard layout, make a template page titled "Daily note".

Page > Export page as PDF writes the current text, including unsaved edits, to a new A4 file. Folded sections are included. The PDF is not encrypted.

Find and replace on one page
----------------------------

Select a word and press Ctrl+Alt+F, or right-click > Find / replace. Next selects a match without regard to case. Replace changes the selected match and finds the next one. Replace all changes every match in the active tab as one undo step.

In Markdown, replacement can also affect links and formatting codes. Use Visual for ordinary prose. The word and character counts reflect the active tab, including markup in Markdown.

Keyboard shortcuts
------------------

* Shift+F1: user guide. F1 in the editor: formatting shortcuts.
* Ctrl+E: edit. F6: view. Ctrl+S: save. Ctrl+H: revisions.
* Ctrl+Z: undo. Ctrl+Y: redo. Ctrl+Alt+F: find and replace.
* Ctrl+B: bold. Ctrl+I: italic. Ctrl+U: underline in Visual.
* Ctrl+Shift+X: strikethrough. Ctrl+grave accent: code.
* Ctrl+1, Ctrl+2, Ctrl+3: headings. Repeat to remove a heading.
* Ctrl+Shift+8: bullets. Ctrl+Shift+7: numbering. Ctrl+Shift+Q: quote.
* Ctrl+K: page link. Ctrl+Shift+I: image. Ctrl+Shift+T: table. Ctrl+Shift+B: infobox. Ctrl+Shift+R: reference.
* Ctrl+Shift+D: canvas. Ctrl+G: graph view. Ctrl+Alt+T: today's note.
* [[ while editing: link a page.
* Ctrl+M: math, Greek, arrow and writing symbols.
* Ctrl+F in the wiki: search saved pages. Ctrl+Shift+J: AI chat.
* Ctrl+P: quick open a page. Alt+Left and Alt+Right: back and forward.
* Ctrl+Shift+C: cite from the library.
