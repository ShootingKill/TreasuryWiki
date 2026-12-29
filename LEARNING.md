# Build a wiki from scratch: a programmer's workbook

Use Personal Wiki as a worked example, then build a smaller app without copying its structure. The goal is to be able to explain **who owns each piece of data, what changes it, and what happens when an operation fails**.

This is a reconstruction from the current source, not a chronological account of every change. The order below is the order I recommend for learning. You need basic Python functions, dictionaries and classes. You do not need a Google account, model API key or installer.

**First session:** [Trace one save](#2-trace-one-save), then [build the two-page version](#3-build-the-two-page-version). Set aside about an hour. If you already know Qt, start with [the storage experiment](#4-look-inside-a-wiki).

| Lesson | What you should be able to do afterwards |
| --- | --- |
| [1. Design](#1-turn-requirements-into-decisions) | Turn a product requirement into a rule you can test |
| [2. Read the source](#2-trace-one-save) | Follow a click through the UI, model and filesystem |
| [3. Build](#3-build-the-two-page-version) | Write a small event-driven PyQt6 application |
| [4. Persistence](#4-look-inside-a-wiki) | Inspect a real archive and explain version history |
| [5. Organization](#5-build-navigation-and-search) | Implement trees, links, backlinks and filters |
| [6. Rendering](#6-understand-the-editor) | Distinguish source, rendered content and UI state |
| [7. Integrations](#7-add-slow-and-optional-features-last) | Keep local editing independent of external services |
| [8. Debugging](#8-debug-like-a-maintainer) | Reproduce a bug, isolate its cause and test the fix |
| [9. Independent project](#9-rebuild-without-the-reference) | Apply the same design process to another app |

## 1. Turn requirements into decisions

Start with the smallest useful promise: **I can write a page, close the application and find the same words tomorrow.** That requires an editor, an identity for the page, storage and a way to reopen it. It doesn't require AI, themes or cloud sync.

Read [design.yaml](./design.yaml) as a set of promises, not as a list of classes to create. An *invariant* is something that must remain true after every relevant action. Write the invariant and a failure example before choosing a library.

| Requirement | Invariant | Implementation choice | Test that could disprove it |
| --- | --- | --- | --- |
| PAGE-002: links survive renames | A reference identifies a page, not a spelling | UUID keys and `wiki:` targets | Link A to B, rename B, follow the old link |
| ORG-001: hierarchy is acyclic | Following parents eventually reaches a root | Store one parent ID per page; reject cycles | Try moving a page under its own child |
| EDIT-004: protect drafts | Failed writes must not replace the last saved state or erase the draft | Prepare a candidate, then commit it | Change the backing file externally before saving |
| PRIV-001: control sharing | Selecting content is not permission to send it | Preview the request and require confirmation | Cancel the preview; assert no HTTP request |

### Read the architecture by responsibility

```mermaid
flowchart LR
    U[User] --> W[wiki.py: window and commands]
    W <--> E[editor.py: source and visual draft]
    W --> V[vault.py: rules and storage]
    V --> F[(Local wiki file)]
    W --> D[documents.py: extraction and search]
    W --> S[services.py: research and AI dialogs]
    W --> G[drive.py: snapshot reconciliation]
    W --> A[appearance.py: local preferences]
```

This is a desktop program, not a client talking to a database server. [wiki.py](./wiki.py) coordinates most actions. It plays both a view and a controller role, so calling this strict Model-View-Controller would be misleading. The useful separation is that [vault.py](./vault.py) can create and revise pages without opening a window. It still uses Qt's file lock, so it isn't completely independent of Qt.

### What each tool buys you

| Tool | Job in this project | Why it belongs there |
| --- | --- | --- |
| Python and a virtual environment | Application logic and isolated packages | A project can use its own dependency versions |
| PyQt6 | Windows, layouts, actions, signals, rich text, timers | The toolkit handles painting, focus and input dispatch |
| `uuid`, `json`, `zipfile`, `pathlib` | IDs, metadata, archive and paths | A readable export without a separate server |
| `cryptography`, `keyring` | Optional encrypted storage and OS credential storage | Wiki passwords and provider credentials have different lifetimes |
| `pypdf`, `defusedxml` | Read PDF text and DOCX body XML | Extract searchable text without changing original bytes |
| `requests`, `google-auth-oauthlib` | HTTP services and Google authorization | Keep networking out of local page editing |
| `unittest`, `unittest.mock`, Qt Test | Verify logic, substitute external systems and simulate clicks | Reproduce both data errors and UI errors |
| PyInstaller, Inno Setup | Bundle the runtime, then install that bundle | Building a working app and installing it are separate jobs |

Check [requirements.txt](./requirements.txt) for runtime dependencies. Follow the [source setup](./README.md#from-source) if needed. Open the project folder in VS Code and select the interpreter at `.venv\Scripts\python.exe`. Use **Ctrl+Shift+O** to jump to a symbol in a file and **F12** to follow a definition. For Qt callbacks, also search for `.connect(`: a callback need not have an ordinary Python caller.

## 2. Trace one save

Use a disposable wiki, not your personal notes. Open Home, leave autosave off, choose Edit, type `First draft` and press Ctrl+S.

Three versions of the page can exist at once:

| State | Owner | Before saving |
| --- | --- | --- |
| Draft | Title and tags fields plus `Editor.source()` | `First draft` |
| Last committed model | `Wiki.data["pages"][Wiki.current]` on the window instance | Previous text |
| Durable copy | The `.wiki` file | Previous text, unless another writer changed it |

`dirty` means the editor has unsaved changes. `pending` means local changes may need syncing. A page can be **saved locally and still pending**. The highlighted row, cursor position and theme are not page content.

```mermaid
sequenceDiagram
    participant E as Editor
    participant W as Wiki window
    participant V as Vault
    participant F as File
    E->>W: changed signal
    W->>W: modified sets dirty
    W->>W: Ctrl+S triggers save and edited
    W->>V: update candidate with new revision
    W->>V: commit requests pack and write
    V->>F: Check expected file, then replace
    alt Write succeeded
        V-->>W: New file digest
        W->>W: Adopt candidate and refresh
        W->>E: Reload saved page
    else Write failed
        V-->>W: Error reported by run
        W->>E: Leave draft available for retry
    end
```

Open these symbols in order. Predict what the next function receives before reading it.

1. [wiki.py](./wiki.py), bottom of file: `QApplication` owns the event loop. `app.exec()` waits for input and dispatches events. The code doesn't repeatedly ask whether a key was pressed.
2. `Wiki.setup_actions`: the Save menu command, toolbar item and shortcut share a `QAction`. In `lambda checked=False, fn=callback: fn()`, the default argument captures this iteration's callback. Without it, Python's late binding could make all actions call the last function in the loop.
3. [editor.py](./editor.py), `Editor._edited`: a widget change updates the Markdown source and emits `changed`. `Wiki.modified` updates the unsaved flag. This is **event-driven programming**: the editor announces a change without knowing how the wiki saves.
4. `Wiki.save` calls `Wiki.edited`. It makes a `deepcopy` before changing nested page dictionaries. A shallow `dict(self.data)` would still share the inner `pages` mapping. Updating that mapping could change the supposedly saved model before the write succeeds.
5. [vault.py](./vault.py), `revision` and `update`: normalize tags, timestamp the revision, put the previous page at the front of history, and enforce the retention limit. Old entries exclude their own history to avoid repeatedly nesting the same data.
6. `Wiki.commit` passes a callable to `run`. `vault.pack` validates and serializes; `vault.write` uses a lock, temporary file and expected digest. After a successful write, the window replaces its old model and digest. `save` reloads the page only on success.

**Debugging lab:** Set breakpoints in `modified`, `edited`, `commit` and `vault.write`. Run [wiki.py](./wiki.py) with the VS Code Python debugger. In the window methods, watch `self.current`, `self.dirty`, `self.editor.source()` and `self.data["pages"][self.current]["body"]`. In `commit`, compare the candidate `data` with `self.data`. In `write`, the local variables have changed: inspect `path` and `previous`, not `self`. Don't call a save method from the debugger; that would change the experiment.

**Checkpoint:** Why doesn't autosave simply call `save()`? Compare `Wiki.autosave` and `Wiki.save`. Both commit a candidate, but a normal save reloads the page. Reloading after every pause would interrupt editing and reset cursor or undo state. The timer is restarted on each edit; this is called **debouncing**.

## 3. Build the two-page version

Create a separate practice folder. Make a file named `mini_wiki.py` there. Use the same virtual environment, but do not import any project modules. This first version deliberately stores pages **only in memory**. Its button says Apply, not Save, because closing the process loses the contents.

Try writing it in three passes: draw a list and an editor, make a selection load a page, then add a guard against abandoning changes. Compare your solution with this complete example.

```python
import sys
from uuid import uuid4

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)


class MiniWiki(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Practice wiki - memory only")
        self.pages = {
            uuid4().hex: {"title": title, "body": ""}
            for title in ("Home", "Ideas")
        }
        self.current = None
        self.listing = QListWidget()
        self.editor = QPlainTextEdit()
        self.apply_button = QPushButton("Apply to memory")
        self.apply_button.setEnabled(False)

        layout = QHBoxLayout(self)
        layout.addWidget(self.listing)
        right = QVBoxLayout()
        right.addWidget(self.editor)
        right.addWidget(self.apply_button)
        layout.addLayout(right)

        for key, page in self.pages.items():
            item = QListWidgetItem(page["title"], self.listing)
            item.setData(Qt.ItemDataRole.UserRole, key)

        self.editor.document().modificationChanged.connect(self.apply_button.setEnabled)
        self.apply_button.clicked.connect(self.apply_page)
        self.listing.currentItemChanged.connect(self.open_page)
        self.listing.setCurrentRow(0)

    def open_page(self, item, previous):
        if item is None:
            return
        if self.editor.document().isModified():
            answer = QMessageBox.question(
                self, "Unapplied edits", "Discard these changes?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Discard:
                self.listing.blockSignals(True)
                try:
                    self.listing.setCurrentItem(previous)
                finally:
                    self.listing.blockSignals(False)
                return
        self.current = item.data(Qt.ItemDataRole.UserRole)
        self.editor.setPlainText(self.pages[self.current]["body"])
        self.editor.document().setModified(False)

    def apply_page(self):
        self.pages[self.current]["body"] = self.editor.toPlainText()
        self.editor.document().setModified(False)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MiniWiki()
    window.resize(640, 360)
    window.show()
    sys.exit(app.exec())
```

From the **original project root**, with the practice file in a sibling directory called `wiki_lab`, run:

```powershell
.\.venv\Scripts\python.exe ..\wiki_lab\mini_wiki.py
```

### Experiments before you add features

| Do this | Expected result | Concept |
| --- | --- | --- |
| Type on Home, click Ideas, choose Cancel | Selection returns to Home and text stays | The list and the active ID must agree |
| Apply on Home, visit Ideas, return to Home | Your words return | The widget is not the database |
| Give both pages the same title in the example | They still have separate bodies | `UserRole` carries identity independently of the label |
| Close and reopen the practice window | Both pages are empty | Process memory is not persistence |

The signal blocker matters. Restoring the previous selection normally emits another selection change. Without the guard, cancelling can invoke the same handler again. The real editor also blocks signals when loading content so that opening a page isn't mistaken for typing.

**Next exercise:** Add a New button. Generate a fresh ID, create the model entry, add the list item with the same ID, then select it. Decide what happens if the user cancels navigation. Write that acceptance test first.

## 4. Look inside a wiki

Now examine the real storage code without touching any files. From the original project folder, run `.\.venv\Scripts\python.exe`, then paste the following into the Python prompt:

```python
from io import BytesIO
from zipfile import ZipFile
import vault

book = vault.new("Lab")
key = vault.uid()
vault.update(book, key, vault.revision("First", "Draft"))
vault.update(book, key, vault.revision("Renamed", "Revised"))
raw = vault.pack(book)
with ZipFile(BytesIO(raw)) as archive:
    print([name.replace(key, "<page-id>") for name in archive.namelist()])

page = vault.unpack(raw)["pages"][key]
print(page["title"], page["body"], page["history"][0]["body"])
assert vault.unpack(raw) == book
```

Expected output:

```text
['pages/<page-id>.md', 'wiki.json']
Renamed Revised Draft
```

`BytesIO` behaves like a file but lives in memory. This experiment separates **serialization** (turning data into bytes) from **persistence** (keeping bytes after the program exits). `pack` can therefore serve local storage, export and sync.

`wiki.json` contains the page map, parent IDs, tags, prior versions, metadata and research records. Current bodies are Markdown entries and attachment bytes have ID-based names. A user filename is metadata, not an output path. `unpack` reads expected entries rather than extracting arbitrary archive paths. Review `validate` before designing a new field; unknown shapes can invalidate a saved wiki.

### Add persistence to the practice app

1. Give your practice format a `version` and `pages` field. Start with UTF-8 JSON in a **new practice file**, never a real `.wiki`.
2. Write two functions, `encode(book) -> bytes` and `decode(raw) -> dict`. Test a round trip with Unicode text, an empty page and duplicate titles. Reject missing page fields and unsupported versions explicitly.
3. Make a candidate model for each save. Use Qt's `QSaveFile` or a temporary file in the destination directory and replace the destination only after a complete write. Check the write result. Show an error and retain the editor contents on failure.
4. On startup, read an existing file before populating the list. Distinguish "no file yet" from "file exists but could not be read". Never replace unreadable data with an empty book.
5. Close and reopen the program. Only rename Apply to Save once the text survives this test.

**Trade-off:** A snapshot is convenient to copy and back up. Even a one-character edit, however, rewrites the archive. The current app caps it at 128 MiB, including history and attachments. For a much larger project, compare SQLite transactions and full-text search with snapshots. Measure representative saves and searches before deciding to migrate. A new storage format also needs a migration and a recovery plan.

## 5. Build navigation and search

Use three paper cards: `A = Physics`, `B = Optics`, `C = Biology`. Make A the parent of B and put a link from C to B. Now move B to the root. The parent relationship changed; the link did not.

| Structure | Representation | Useful operation |
| --- | --- | --- |
| Page collection | Dictionary keyed by ID | Look up a page without scanning titles |
| Hierarchy | One parent ID per page; empty string for a root | Build a tree or find descendants |
| Links | Markdown targets such as `wiki:<id>` | Navigate between unrelated topics |
| Tags | Normalized names and set membership | Require all selected tags |
| Revision history | Newest previous revision first | Restore without overwriting the current version |

Study `vault.subtree`. It builds a parent-to-children lookup, then uses a stack and a visited set. With `n` pages, building the lookup costs O(n); visiting descendants costs O(number visited). The visited set prevents repeated work, but **validation** is still responsible for rejecting invalid hierarchies.

Follow `Wiki.refresh` to see how IDs become tree items. Follow `Wiki.show_page` to see backlinks computed by scanning page bodies. Read `documents.search` in [documents.py](./documents.py): it intersects a subtree with tag requirements, scans matching text and returns snippets. This is literal search, not a semantic index. Document text is extracted separately and cached in memory.

**Practice:** Write a pure function `backlinks(pages, target_id)` without importing Qt. Test a renamed page, a deleted target, two links from the same source and a link inside a code example. Decide which should count. Compare your rules with the current regular expression in [wiki.py](./wiki.py). A pattern match and a Markdown parser do not necessarily agree.

## 6. Understand the editor

The important distinction in [editor.py](./editor.py) is between the **stored representation** (Markdown), the **editing representation** (`QTextDocument`), and **presentation** (the pixels Qt draws).

```text
Markdown source -- _parse --> rich document -- paintEvent --> visible page
       ^                            |
       +--------- _markdown --------+  after a visual edit
```

Read `Editor.load`, `_switch`, `_edited` and `_confirm` in that order. The app keeps the original source when merely switching views. Once someone edits visually, the serializer must express the result as Markdown. Some constructs have no exact inverse. The confirmation dialog lets the user stay in source mode rather than silently losing formatting.

### Case study: why Quote once looked like Tab

1. **Meaning:** `Editor._format_visual` sets the block's quote level. `_markdown` writes a `>` prefix. That's a quotation, not a tab character.
2. **Appearance:** `_quote_format` provides spacing. `_Edit.paintEvent` draws an accent bar and tint using the current palette, then lets Qt draw text. A theme change should not rewrite the user's paragraph.
3. **Independent state:** ordinary indentation uses a different property. `_inline` stores the depth in a wiki-specific comment. `_restore_styles` restores it. Turning Quote off should leave that indentation intact.
4. **Evidence:** inspect `test_indentation_survives_quote_toggle_and_reopen` and `test_quote_paint_uses_theme_in_editor_and_viewer` in [test_editor.py](./test_editor.py). One checks meaning; the other checks rendering.

**Try it:** Type `Example`, indent once, apply Quote, then inspect Markdown. Expect `> <!--wiki:indent=1-->Example`. Remove Quote in Visual. The `>` disappears but the indentation marker stays. Remove the indentation and the original text returns.

### Case study: the one-switch theme bug

The app used to apply its stylesheet before the new palette. Existing widgets could resolve `palette(...)` using yesterday's colours even though the setting itself showed Dark. In [appearance.py](./appearance.py), `apply` now sets the palette first. See `test_open_widgets_change_theme_on_first_apply` in [test_desktop.py](./test_desktop.py).

The transferable lesson: test the result the user sees. Checking a settings value alone would have passed even when the editor was the wrong colour. The same principle explains why `_sync_toggles` reads the cursor's actual format instead of remembering the last button clicked.

## 7. Add slow and optional features last

| Problem | Read these functions | Design lesson |
| --- | --- | --- |
| A long save freezes input | `run` in [wiki.py](./wiki.py) | A worker does the task. A Qt timer checks its future. A modal dialog still blocks unrelated interaction. |
| A PDF parser takes too long | `build_index` in [documents.py](./documents.py) | A child process gets a timeout. Original bytes stay separate. A subprocess is not a security sandbox. |
| One research provider fails | `_search` in [services.py](./services.py) | Normalize provider responses, retain attribution and keep successful results. |
| A chat request might disclose a document | `_Assistant.send` and `_review` in [services.py](./services.py) | Build the payload, show it, require consent, then send. Earlier answers may quote private text. |
| Two PCs save while offline | `_heads` and `_reconcile` in [drive.py](./drive.py) | Compare ancestry and content before choosing a winner. Never assume that the latest timestamp is correct. |

**Threads versus processes:** A worker thread shares the program's memory. Do not update Qt widgets from it. A separate process communicates through bytes and can be timed out independently. In both cases, the GUI should collect inputs first and handle success and failure explicitly.

**Sync on paper:** Draw a saved version A. Device 1 edits it into B, while Device 2 independently produces C. Both B and C point to A. Neither contains the other's work. They are two *heads*: versions with no newer child. `_reconcile` can pause at `yield` for the user's choice. The resolution records ancestry, but the choice is a whole wiki, **not** an automatic merge of individual pages. Read [test_drive.py](./test_drive.py) before attempting live sync.

**Dependency injection in plain language:** `_reconcile(store, data, pack, unpack)` receives its storage object and conversion functions as arguments. A test can supply a fake store instead of contacting Google. This is a practical reason to pass dependencies into a function instead of constructing everything inside it.

## 8. Debug like a maintainer

Start with one behavior, not the whole suite. From the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_vault.VaultTests.test_stale_writer_does_not_replace_newer_file
.\.venv\Scripts\python.exe -m unittest -v test_desktop.DesktopTests.test_failed_save_retains_edit
.\.venv\Scripts\python.exe -m unittest -v test_editor.EditorTests.test_indentation_survives_quote_toggle_and_reopen
```

The first test checks the storage boundary. The second checks the editor after that boundary fails. The third checks a conversion round trip. Read the assertions before running each test; state which bug it would catch.

Use this investigation loop:

1. Describe one reproducible action and one expected result.
2. Write down two plausible explanations. For missing formatting, distinguish "never saved" from "saved but drawn incorrectly".
3. Inspect the smallest boundary that separates them. Check Markdown before save, after reopening, then the rendered document.
4. Write a failing example using synthetic content. Fix the earliest incorrect transformation.
5. Run the focused test, then related tests. Use [test_services.py](./test_services.py) to study HTTP mocks and [test_help.py](./test_help.py) for a small UI test.

**First improvement challenge: a Duplicate page command.** Work in a practice copy. Define its policy before coding: a new ID, same parent, copied tags and body, fresh history, no children. Leave existing links pointing to their original targets. Decide whether to reuse attachments. Specify what happens to an unsaved draft.

Write tests that prove editing the duplicate doesn't change the original and a failed write doesn't add a phantom page. Then trace New page through `setup_actions`, `add_page`, `commit` and `show_page`. Reuse that path rather than writing a second file-saving system. This is a proposal for practice, not a feature already implemented.

## 9. Rebuild without the reference

Close the source files. Pick a different subject, such as a recipe notebook or field journal. Write three user stories and one way each could fail. Build in these checkpoints:

| Checkpoint | Demonstration required before continuing |
| --- | --- |
| 1. Data model only | Create and rename two identically titled entries by ID without a GUI |
| 2. Local storage | Save and reopen; reject invalid input without destroying valid data |
| 3. Window and commands | Select, edit, save and cancel navigation without losing a draft |
| 4. Organization | Move a branch, reject a cycle and find entries with two tags |
| 5. Presentation | Switch reading and editing modes without changing saved text |
| 6. Recovery | Restore an older version and prove the replaced version is still available |
| 7. Optional service | Substitute a fake provider that times out; local work must still succeed |
| 8. Distribution | Follow the [build guide](./README.md#build-and-test-on-windows); verify the app and document worker outside the development environment |

For each checkpoint, record **the rule, the owner of the state, the failure case and the test**. When you can explain those four things without reading the reference, you can redesign the implementation rather than merely reproduce it.

### Further reading

- [Python: data structures](https://docs.python.org/3/tutorial/datastructures.html) and [copying nested objects](https://docs.python.org/3/library/copy.html)
- [Qt: signals and slots](https://doc.qt.io/qt-6/signalsandslots.html) and [the rich text document structure](https://doc.qt.io/qt-6/richtext-structure.html) (Qt examples often use C++; the concepts carry over to PyQt6)
- [Python: unit testing](https://docs.python.org/3/library/unittest.html) and [mocking dependencies](https://docs.python.org/3/library/unittest.mock.html)
- [Python: futures and worker pools](https://docs.python.org/3/library/concurrent.futures.html)
