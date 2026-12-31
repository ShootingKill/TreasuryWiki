# Personal Wiki

An offline-first Windows desktop wiki with linked pages, a visual editor,
Markdown source, revision history, local document search and optional AI,
scholarly search and Google Drive sync.

Learning how the software works? Start with the [programmer's workbook](./LEARNING.md)
to trace a save, build a two-page wiki and practice extending it.

## Install on Windows

**Current status:** Run from source for now. The installer recipe is included,
but no verified setup executable is available from this build. Android is
not part of this release.

### From source

Install 64-bit Python (tested with 3.15.1 on Windows 11 build 26200).
Download the repository, extract it and open PowerShell in the project folder.
Run each step after the previous one succeeds:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe wiki.py
```

For later launches, only run the last command. No database server or
online account is required to create, read, edit or search pages. After
downloading a newer version, run the `pip install` command again so new
packages such as the spelling dictionary are installed.

### Windows installer (when available)

Use a verified `PersonalWiki-Setup.exe` from a trusted release. Follow the
wizard, then open **Personal Wiki** from Start. The installer targets the
current Windows account and includes Python and Qt. Keep your wiki files
outside the installation directory. Back up your data before upgrading.
Use **Settings > Apps > Installed apps** to uninstall.

## Find help while you work

Press **Shift+F1** or choose **Help > User guide**. Leave the guide open
beside your wiki. With the guide active, press **Ctrl+F** to search titles
and instructions across all four sections. Try `delete table`, `Gemini`
or `recovery copy`. Clear the field to see all topics again.

| Task | Guide |
| --- | --- |
| Create pages, search files, restore a revision or recover a draft | [Personal Wiki](./README.rst) |
| Format text, edit tables, use right-click menus and shortcuts | [Editing pages](./editor.rst) |
| Set up a provider, compare papers or control what AI receives | [Research and AI](./services.rst) |
| Connect another computer, retry sync or resolve conflicts | [Google Drive sync](./drive.rst) |

## First wiki

1. Choose **Create wiki**, name it and select a new `.wiki` filename on a
   local NTFS drive. An optional password encrypts the snapshot. There is
   no password recovery.
2. Press **Ctrl+E** to edit. Visual is the first tab; Markdown is second.
   **F6** previews the current draft. **Ctrl+S** saves. **Wiki > Autosave**
   is off whenever you open a wiki. Enable it for local saves after ten
   seconds of inactivity. **Ctrl+H** lets you inspect and restore revisions.
3. Create pages with **Ctrl+N**, children with **Ctrl+Alt+N**, and links
   with **Ctrl+K**. Use **Ctrl+F** for wiki search or **Ctrl+Alt+F** to
   find and replace in the active editor.
4. Attach files with **Ctrl+Shift+A**. Enable **Library > Text indexing**
   to search supported PDF, DOCX, TXT and Markdown text locally.
5. In **View > Appearance**, choose Classic or Soft, then choose a light,
   dark, paper or custom palette. Open **Help > User guide** with
   **Shift+F1** for offline instructions.
6. Use **Wiki > Export backup** for an **unencrypted** portable ZIP.
   **Recovery copy** retains the current encryption. Keep independent
   backups even when using sync.

## Optional network features

- **Library > AI chat** (`Ctrl+Shift+J`): choose OpenAI or Gemini, enter
  a model ID and key, and ask a question. Select sources for grounded
  questions or leave the question blank to summarize selected content.
  Review every request. Follow-ups include earlier questions and answers,
  which can quote sensitive material. Clear chat before changing providers
  if you do not want to share that history. Approve only the latest answer
  for insertion. Check claims and citations yourself.
- **Research**: search Crossref and Europe PMC, or configure OpenAlex.
  Select records to compare with AI. Linked files are opt-in.
- **Sync / retry**: follow the [Drive setup guide](./drive.rst) before
  authorizing. Autosave never starts a Drive upload.

Do not commit wiki files, backups, OAuth client files or API keys.

## Portable file format

Version 1 exports use an uncompressed ZIP. `wiki.json` maps 32-character
hexadecimal IDs to page metadata, history, file names and associations.
It also stores the wiki name, ID, settings and research records. Current
UTF-8 Markdown is in `pages/<id>.md`; original attachments are in `files/<id>`.
Links use `wiki:<id>` and images use `asset:<id>`. A blank parent means root.
Visual formatting can add comments such as `<!--wiki:align=Center-->` or
`<!--wiki:pt=16;underline-->words<!--/wiki-->`. Font names use UTF-8 hex;
colours use RGB hex. Keep the archive structure intact for import.

Infoboxes are stored between `<!--wiki:infobox=Left-->` (or `Right`) and a
closing `<!--/wiki-->` on its own line. Each line inside is an image, a
`Key: Value` row, or a full-width sentence (prefixed `: ` if it would
otherwise split at a colon). References are written inline as
`{{ref: text}}`, and citations of library records as
`{{cite:Name2020-1a2b3c}}`, where the part after the dash starts the record ID. A canvas is a `wiki-canvas` fenced code block holding a JSON
list of items (`canvas.py` defines the fields). The archive version is still 1;
earlier releases show these as plain text or code.

Deleted pages are kept under an optional `trash` key in `wiki.json`, present
only while the recycle bin is not empty; earlier releases reject such a wiki.
Unsaved edits are kept in `<wiki file>.draft` (JSON, or AES-256-GCM when the
wiki has a password) until they are saved or discarded.

Password-protected snapshots use AES-256-GCM with a fresh 16-byte salt
and 12-byte nonce per save and scrypt (N=65536, r=8, p=1). ZIP exports
are not password-protected.

## Build and test on Windows

Use a clean checkout with the virtual environment above and Inno Setup 6
installed. Run these commands in order, stopping on any failure:

```powershell
.\.venv\Scripts\python.exe -m unittest discover
.\.venv\Scripts\python.exe -m pip install PyInstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller PersonalWiki.spec
.\dist\PersonalWiki\PersonalWiki.exe
'index check' | .\dist\PersonalWiki\WikiExtract.exe .txt
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" .\PersonalWiki.iss
```

Adjust the compiler path for your installation. Check that the app opens,
the offline guides load and the worker prints `index check`. Keep the entire
`dist\PersonalWiki` directory together. The expected installer output is
`dist\PersonalWiki-Setup.exe`. Test installation, launch and uninstall on a
clean Windows account before distributing. If Windows denies access, stop
and consult the device administrator; do not disable security controls.
