Personal Wiki
=============

Create or open a wiki
---------------------

One .wiki file holds your pages, history, attachments and research library. You can work offline without an account.

1. Choose Wiki > Create wiki (Ctrl+Shift+N). Name the wiki and choose a new filename in a local folder such as Documents on an NTFS drive.
2. Leave the password blank for an unencrypted file, or enter and confirm a password. Keep it somewhere safe. Lost passwords cannot be recovered.
3. On Home, choose Edit (Ctrl+E), type a sentence and press Ctrl+S. Check the status bar for Saved and the file location.
4. Next time, choose Wiki > Open wiki (Ctrl+O) and select that same file.

Keep this guide open while you work. Press Ctrl+F in Help to search all topics, for example "delete table" or "Gemini". Clear the search box to browse again.

Show or hide the side bar
-------------------------

The « button left of View hides the side bar with search, the page list and tags, giving the page more room. Choose » to bring it back, or use View > Side bar (Ctrl+\\). The app remembers your choice on this computer. Ctrl+F and Ctrl+L show the side bar again for that moment.

Find your way around
--------------------

Press Ctrl+P, type part of a page name and press Enter to open it. Use the arrow keys to pick another match. ‹ and › beside View, or Alt+Left and Alt+Right, go back and forward through pages you visited.

The app reopens the wiki you used last, asking for its password if it has one. Turn this off with Wiki > Reopen last wiki.

Organize pages and tags
-----------------------

Use Ctrl+N for a top-level page or Ctrl+Alt+N for a child of the current page. Expand a branch using its arrow. Ctrl+L focuses the tree; Enter opens a page.

Drag a page onto another in the page list to move it beneath that page, or drag it to empty space for the top level, then confirm. Its subpages move with it. Dragging changes where a page sits, not the order of pages.

You can also right-click in the page list. Empty space offers New page and New canvas at the top level. A page offers those too, plus New child and New child canvas beneath it.

Selected rows in Pages, Matches and other lists stay highlighted when you move focus elsewhere. The highlight follows the theme accent and the text keeps the theme's text colour.

To rename a page, choose Edit, change the title and save. In the next field, separate tags with commas. For example, "science, exam" adds two tags. Capitalization does not create a new tag. Tags also drive the Related entries below a page: any other page sharing at least one tag is listed there, similar to a Wikipedia category list.

Right-click a page and choose Move. Select a new parent or Root. Its children move with it. Links still work after a move or rename, but their displayed labels do not change automatically.

Delete subtree moves a page, its subpages and their revisions to the recycle bin. Files stay in the library. Choose Page > Recycle bin to restore them, delete them permanently or empty the bin.

Deleted pages stay inside the wiki file, and so in backups and Drive uploads, until you delete them permanently. They count toward the 128 MiB limit. While the bin holds pages, older releases cannot open the wiki.

Browse tags and the graph
-------------------------

The Tags tab beside Pages lists every tag with its number of pages. Expand a tag and click a page to open it. A slash nests tags: "science/physics" appears under "science".

View > Graph view (Ctrl+G) draws every saved page. Solid lines are page links, dashed lines join parents and children, and Tags adds dotted lines to tag nodes. Only this page's neighbours narrows it to the current page and what connects to it. Drag to pan, scroll to zoom and click a page to open it. Clicking a tag shows it in the Tags tab. Wikis with more than 1,500 nodes are placed in a simple spiral instead of being arranged by their connections.

The list below a page also shows Mention entries: pages that name this page's title without linking to it. In View, rest the pointer on a page link to preview that page.

Save and use autosave
---------------------

View (F6) shows your current draft without saving. Edit returns to writing. An asterisk in the title means there are unsaved edits. Ctrl+S saves a changed page and returns to View.

Wiki > Autosave starts off each time you open a wiki. When enabled, it saves locally after ten seconds without edits and keeps you in the editor. Each save creates a revision. It does not upload to Drive.

Menu checkmarks show whether Autosave, Encryption and Library > Text indexing are on. Cancelling a settings change leaves the previous state in place.

Autosave waits during modal dialogs and needs a nonblank title. A failed write turns it off. If saving fails, keep the app open and see "Recover after a save failure".

Whether or not Autosave is on, unsaved edits are copied every few seconds to a draft file beside the wiki, named like the wiki with .draft added. If the app closes unexpectedly, open the wiki again and choose Yes to restore them; you can then review and save. The last few seconds of typing may be missing. Drafts of encrypted wikis are encrypted. Saving or discarding the edits removes the draft.

Restore a revision
------------------

1. Open the page and choose Page > Revisions (Ctrl+H).
2. Choose an earlier version. Highlight changes compares it with the current page: red lines are only in the earlier version and green lines were added since. Clear the box to read the earlier version alone.
3. Choose Restore as new revision. The version you replaced becomes a previous revision. If the former parent is unavailable, you can restore at Root.

Wiki > History limit sets the number of previous versions kept per page. Zero keeps unlimited history and uses more space. Lowering the limit can permanently remove older revisions after confirmation.

Search pages and files
----------------------

Press Ctrl+F in the wiki. Enter part of a title or phrase and press Enter. Search checks saved page titles and Markdown, file names and indexed text. It ignores capitalization.

Choose Filters beside the search box to narrow a search. Select a branch to include that page and its descendants. Click tags to require all of them. Each selected tag stays highlighted when you move focus away. Click a tag again to deselect it. The button shows how many filters are on, even when closed. Leave the search text empty and choose Search to list pages matching your filters. Choose Clear to reset.

Double-click a match or press Enter. For a file, choose Open extracted text if available, or Save a copy. To replace words on one page instead, use Ctrl+Alt+F in Edit.

Attach or import files
----------------------

Use Library > Attach files (Ctrl+Shift+A) to copy files to the current page. You can also drop files onto the navigation area. Dropping PNG or JPEG files onto the editor also places them in the text. Library > Add to library stores files without attaching them to a page.

Use Library > Browse files to attach a library file to another page or save an unchanged copy. The short ID distinguishes files with identical names. Only open copies you trust.

For an editable page rather than an attachment, choose Library > Import Markdown and select a UTF-8 .md file.

Each attachment can be up to 25 MiB. The entire wiki, including revisions and attachments, must fit within 128 MiB.

Import an Obsidian vault
------------------------

Use Library > Import Obsidian vault and select the folder that holds your notes. Read the summary, including anything listed as not converted, then choose Import. Your vault is only read, never changed.

Notes go under a new page named after the vault, and folders become parent pages. Links, embedded images, attachments, tags, footnotes, callouts and highlights are converted. Other note properties are kept in a Properties section.

Canvases, plugins and Dataview queries do not work after import. Links to a heading open the whole page. Importing again adds a second copy; it does not update the first.

Index document text
-------------------

Choose Library > Text indexing to enable local extraction. This makes readable text available to search and optional AI chat. It does not send files to a provider. Library > Rebuild search refreshes extracted text.

If a file is missing from results, clear search filters and try its filename. TXT and Markdown need UTF-8. DOCX extraction reads body paragraphs. PDF files need a text layer; scanned images have no OCR.

Limits per document: 500 PDF pages, 16 MiB of DOCX body XML, 4 Mi characters of extracted text and 25 seconds. A file that cannot be indexed remains available in Browse files.

Change appearance and zoom
--------------------------

Choose View > Appearance. Classic uses compact controls. Soft adds rounded controls and spacing. Choose System, Light, Dark or Paper. To customize a preset, choose a non-System scheme and click a colour. Choose OK to save on this device.

The new scheme applies to open controls immediately. Text colours and highlights you chose for page content stay as you set them.

In the Interface and Colour scheme lists, the accent bar marks the current choice. A lighter tint follows the pointer or arrow keys. Click an option or press Enter to choose it.

Menus, pages and tags use a light tint under the pointer and a stronger tint for checked or selected items. Hovering over a checked menu command keeps its checkmark visible.

Beside View and Edit, use - and + to zoom the page in 10% steps. Text and embedded images scale together in View and Visual without changing the saved page. Click the percentage to reset to 100%.

You can also hold Ctrl and scroll over the page, or use Ctrl++ or Ctrl+= to zoom in, Ctrl+- to zoom out and Ctrl+0 to reset.

Back up and restore
-------------------

Choose the copy that fits your purpose:

* Wiki > Recovery copy saves an independent .wiki file with current edits and the same password protection. Open it with Ctrl+O.
* Wiki > Export backup creates a portable ZIP with pages, revisions, files and research records. The ZIP is unencrypted even when your wiki has a password. Store it privately.
* Wiki > Import backup reads that ZIP into a new wiki. Choose a new filename and password. Do not unpack or rearrange the ZIP first.

Recovery copies and imports have their own Drive identity. To continue the same Drive history on a second PC, copy the closed original .wiki file instead.

Export as Markdown
------------------

Wiki > Export as Markdown writes every page as an ordinary .md file into a new folder that you choose a place for. Obsidian and other Markdown apps can open it. A page with subpages becomes a folder containing a note of the same name. Attachments go in an attachments folder, tags into each note's properties, and library records into references.bib.

Infoboxes become tables, references and citations become footnotes, highlights use ==marks== and canvases become pictures. Text colours, fonts, alignment and dragged sizes are left out. Revisions and the recycle bin are not included, and the exported files are not encrypted. Nothing existing is overwritten. This is a way out to other apps, not a backup: keep using Export backup for that.

Recover after a save failure
----------------------------

1. Keep the edited page open. Check that its title is not empty.
2. Choose Wiki > Recovery copy and a new local filename. If the wiki is too large to save, copy your draft to a trusted private location first.
3. Check folder permissions and free space. Saving needs room for another complete copy. New files require a filesystem that supports hard links, such as NTFS.
4. If another program changed the file, keep both versions. Compare the original and your recovery copy before combining changes. Otherwise retry Ctrl+S.

An unsupported file version is not upgraded automatically. Keep the original and open it with a compatible release.

Change a wiki password
----------------------

Back up first. Choose Wiki > Encryption, enter a new password or leave it blank to remove encryption, then confirm. This rewrites the local file and starts a new Drive identity. Copy the updated file to your other devices.

Encryption protects the saved contents, not the filename, open pages, exported ZIPs or older copies. Changing a password does not rewrite existing Drive snapshots.
