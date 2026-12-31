Editing pages
=============

Choose Visual or Markdown
-------------------------

Press Ctrl+E to edit. Visual opens first. Select Markdown to edit the source directly. Press F6 to read the draft without saving it.

If Review visual conversion appears, open Show Details to compare the original and proposed text. Cancel to stay in Markdown. Switching views alone preserves the source, but editing in Visual can change spacing, nested lists, mixed styles or complex tables.

Undo (Ctrl+Z) and redo (Ctrl+Y) belong to each editing surface. Switching modes after edits can reset its undo history. Save a revision before major changes.

Format text and align images
----------------------------

Select text and right-click > Format, or use the toolbar. In Visual, choose an installed font and a size from 6 to 144 pt. U toggles underline, A changes text colour, Mark highlights, and the two x buttons apply superscript or subscript.

Highlighted buttons and menu checkmarks show active formatting at the cursor. Click an active style again to turn it off. Superscript and subscript replace each other. In Markdown, inline buttons insert markup rather than switching typing modes.

To align text, click its paragraph and choose Align > Left, Center or Right. An image follows its paragraph. Put the image on its own line in a separate paragraph to center it independently.

When editing Markdown, leave the wiki style comments in place to preserve extra formatting. Other readers may ignore these styles. If a font looks different on another PC, check whether it is installed there.

Quote or indent a paragraph
---------------------------

Choose Quote (Ctrl+Shift+Q) for quoted material. In Visual and View, a coloured bar, subtle shading and extra spacing distinguish the quotation. In Markdown it starts with >. Choose Quote again in Visual to remove it.

For an ordinary paragraph, use Indent (Ctrl+]) or Outdent (Ctrl+[) in Visual. These commands also appear under right-click > Format. Select several paragraphs to adjust them together. Indentation is independent of Quote and uses wiki style comments rather than Markdown code blocks.

Insert links and images
-----------------------

For a page link, select the words to display, press Ctrl+K and choose an existing page. Without a selection, the page title becomes the label. Follow the link in View or Visual. The list below a page shows backlinks, broken links, attachments and related pages (other pages that share at least one tag with the current page).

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
3. Optionally choose an already-uploaded image, then enter facts as "Key: Value" lines, one per line, such as "Capital: Paris".
4. Choose OK. The box, with its image and facts, is inserted at the cursor as a bordered table-like box.

An infobox needs at least an image or one fact; an empty one is not inserted. Facts accept Markdown such as bold or links; edit them like any table cell in Visual. Images shrink to fit the box. An infobox always has two columns. Deleting the whole box works like deleting a table: click inside it and use Edit table > Delete table.

Add references
--------------

In Edit, place the cursor after a statement and choose Reference (Ctrl+Shift+R) or right-click > Insert > Reference. Enter the source or note. It appears as {{ref: your text}}, which you can edit like ordinary text. Markdown links such as [Title](https://example.org) work inside it.

In View, references become numbered markers and a References section is added at the end of the page. Numbers follow their order on the page. Click a marker to jump to its entry and click the arrow beside the entry to return. A reference must stay within one paragraph; text inside code is left unchanged.

Browse the table of contents
-----------------------------

In View, a page with two or more headings shows an expandable table of contents above the page text. Expand or collapse branches with the arrows, and click a heading to jump straight to it. The list hides automatically while editing or when a page has zero or one headings.

Fold sections while reading
----------------------------

In View, every heading shows a small triangle (▾ open, ▸ folded) to its left. Click anywhere on a heading line to fold or unfold everything beneath it, down to the next heading at the same or a higher level, Wikipedia-style. Folding a top-level heading folds its subsections with it; folding a subsection on its own leaves the rest of the page visible.

Jumping from the table of contents or a reference marker unfolds any folded section above the destination, without disturbing other folds. Folding is a reading convenience only: it is not saved, and reopening or editing a page always starts fully unfolded.

Draw on a canvas
----------------

Choose Page > New canvas for a new drawing page, or Page > Canvas (Ctrl+Shift+D) to add a drawing to the current page. A page holds one canvas. View shows it as a picture with an Edit canvas button above it; click the picture to zoom in.

1. Choose Pen, Arrow, Rectangle or Ellipse and drag on the board. Choose Card and click to place a text note.
2. Choose Select / move to drag items or select several by dragging around them. Double-click a card to change its text.
3. Colour changes the selected items and new ones. Delete removes the selection. Ctrl+Z and Ctrl+Y undo and redo.
4. Drag with Pan to move around. Hold Ctrl and scroll to zoom, or choose Fit.
5. Choose Apply to page, then press Ctrl+S. Cancel asks before discarding changes.

The drawing is part of the page, so revisions, backups and Drive sync include it, and search finds card text. Each saved revision keeps a full copy. Arrows do not stay attached to cards when you move them.

In Visual the canvas is a picture; deleting it deletes the drawing (Ctrl+Z restores it). Keep it in its own paragraph, outside lists and tables. In Markdown it is a wiki-canvas code block; leave that block unchanged.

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
* Ctrl+Shift+D: canvas. Ctrl+G: graph view.
* Ctrl+M: math, Greek, arrow and writing symbols.
* Ctrl+F in the wiki: search saved pages. Ctrl+Shift+J: AI chat.
