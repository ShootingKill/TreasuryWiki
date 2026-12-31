"""Optional scholarly search and AI assistance; no wiki storage access."""

import json
import re
from datetime import datetime
from functools import partial
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic
from urllib.parse import quote, urlsplit
from uuid import uuid4

import keyring
from keyring.errors import KeyringError
import requests
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

import ai_settings
import citations

__all__ = ["research", "ai"]

_SERVICE = "wiki.services"
_AI = {
    "OpenAI": "https://api.openai.com/v1/chat/completions",
    "Gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
}
_FIELDS = ("title", "authors", "year", "journal", "doi", "url")
_AI_WAIT = 180  # Models that reason before answering often need more than the 45 seconds searches get.
_WAITING = "Contacting providers… Cancel discards results, not requests already sent."
_HINTS = {
    400: "The provider could not accept the request. Its message usually names the problem, often the "
         "model ID or the API key. If it mentions reasoning_effort, temperature or max_completion_tokens, "
         "choose Model default for that item in Settings.",
    401: "The API key is wrong, expired or belongs to the other provider. Paste a new key for the "
         "provider you selected.",
    403: "This key is not allowed to do that. Check billing, your region and whether your account can "
         "use this model.",
    404: "The model ID was not found. Copy it exactly from the provider's model list, without spaces "
         "or a models/ prefix.",
    429: "You have reached a rate or spending limit, or the account has no credit. Check billing and "
         "usage, then wait and retry.",
}


class _Rejected(ValueError):
    """The provider answered with an error status."""

    def __init__(self, status, reason, detail):
        super().__init__(status)
        self.status, self.reason, self.detail = status, reason, detail


class _NoKey(ValueError):
    pass


class _Failed(Exception):
    """A failure already described in words that are safe to show."""

    def __init__(self, result, detail, hint):
        super().__init__(result)
        self.result, self.detail, self.hint = result, detail, hint


def _scrub(text, secret=""):
    if secret:
        text = text.replace(secret, "[key]")
    text = re.sub(r"(?i)(bearer\s+|api_?key=|[?&]key=)[^\s&\"',)]+", r"\1[key]", text)
    return re.sub(r"\b(?:sk-|AIza)[\w*.\-]{6,}", "[key]", text)


def _provider_message(response):
    try:
        body = bytearray()
        for chunk in response.iter_content(4096):
            body.extend(chunk)
            if len(body) > 65536:
                break
        text = body.decode("utf-8", "replace")
        try:
            data = json.loads(text)
            data = data[0] if isinstance(data, list) else data
            error = data.get("error", data)
            text = error if isinstance(error, str) else error["message"]
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            pass  # Show the reply as it came.
        return str(text).strip()[:2000]
    except Exception:
        return ""


def _explain(error, secret="", wait=_AI_WAIT):
    """Turn an exception into what happened, the underlying message and what to try."""
    if isinstance(error, _Rejected):
        hint = _HINTS.get(error.status) or (
            "The provider is having trouble. Wait a few minutes and retry." if error.status >= 500
            else "Read the provider's message.")
        result = f"The provider answered HTTP {error.status} {error.reason}".strip()
        return _Failed(result, _scrub(error.detail, secret), hint)
    if isinstance(error, _NoKey):
        return _Failed("No API key to send", "",
                       "Paste your key into the API key field. None is saved for this provider.")
    if isinstance(error, KeyringError):
        result, hint = ("Windows Credential Manager could not be used",
                        "Untick Save entered key, or unlock Credential Manager and retry.")
    elif isinstance(error, requests.exceptions.SSLError):
        result, hint = ("The secure connection failed",
                        "A work network or security product may be inspecting traffic. Try another network "
                        "or ask your administrator.")
    elif isinstance(error, requests.exceptions.ReadTimeout):
        result, hint = (f"No reply within {wait} seconds",
                        "Retry, wait longer or lower the thinking effort in Settings, try a faster model, "
                        "or select fewer or shorter sources.")
    elif isinstance(error, requests.RequestException):
        result, hint = ("The provider could not be reached",
                        "Check your connection and firewall. The app does not use proxy settings.")
    else:
        # Other messages could contain request text, so only name the kind of error.
        return _Failed("The reply could not be used", type(error).__name__,
                       "Retry. If it repeats, try a different model ID.")
    return _Failed(result, _scrub(f"{type(error).__name__}: {error}", secret)[:2000], hint)


def _request(url, wait=45, **options):
    with requests.Session() as session:
        session.trust_env = False  # Never pick up unrelated .netrc credentials.
        method = "POST" if "json" in options else "GET"
        with session.request(method, url, timeout=(5, wait), allow_redirects=False,
                             stream=True, **options) as response:
            if response.status_code != 200:
                raise _Rejected(response.status_code, response.reason, _provider_message(response))
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 8_000_000:
                    raise ValueError
            return json.loads(data)


def _credential(provider, typed, remember):
    if not typed:
        typed = keyring.get_password(_SERVICE, provider)
        if not typed:
            raise _NoKey
    elif remember:
        keyring.set_password(_SERVICE, provider, typed)
    return typed


def _text(value):
    if isinstance(value, list):
        return _text(value[0]) if value else ""
    return " ".join(str(value).split()) if type(value) in (str, int) else ""


def _doi(value):
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I)
    return value if re.fullmatch(r"10\.\d{4,9}/[^\s<>]+", value) else ""


def _record(title, authors, year, journal, doi, url):
    values = dict(zip(_FIELDS, map(_text, (title, authors, year, journal, doi, url))))
    values["doi"] = _doi(values["doi"])
    return values


def _crossref(query, limit, credentials):
    data = _request("https://api.crossref.org/works", params={"query": query, "rows": limit})
    for item in data["message"]["items"]:
        authors = []
        for person in item.get("author") or []:
            name = person.get("name") or " ".join(_text(person.get(k)) for k in ("given", "family"))
            if _text(name):
                authors.append(_text(name))
        date = item.get("published") or item.get("issued") or {}
        yield _record(item.get("title"), ", ".join(authors), date.get("date-parts"),
                      item.get("container-title"), item.get("DOI"), item.get("URL"))


def _europe(query, limit, credentials):
    data = _request("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                    params={"query": query, "format": "json", "pageSize": limit})
    for item in data["resultList"]["result"]:
        source, identifier = _text(item.get("source")), _text(item.get("id"))
        url = ""
        if source and identifier:
            url = f"https://europepmc.org/article/{quote(source, safe='')}/{quote(identifier, safe='')}"
        yield _record(item.get("title"), item.get("authorString"), item.get("pubYear"),
                      item.get("journalTitle"), item.get("doi"), url)


def _openalex(query, limit, credentials):
    key = _credential("OpenAlex", *credentials)
    data = _request("https://api.openalex.org/works",
                    params={"search": query, "per_page": limit, "api_key": key})
    for item in data["results"]:
        authors = [_text((entry.get("author") or {}).get("display_name"))
                   for entry in item.get("authorships") or []]
        location = item.get("primary_location") or {}
        yield _record(item.get("title") or item.get("display_name"), ", ".join(filter(None, authors)),
                      item.get("publication_year"), (location.get("source") or {}).get("display_name"),
                      item.get("doi"), location.get("landing_page_url") or item.get("id"))


_SEARCH = {"Crossref": _crossref, "Europe PMC": _europe, "OpenAlex": _openalex}


def _search(providers, query, limit, credentials, cancelled):
    records, failed, by_doi = [], [], {}
    for provider in providers:
        if cancelled.is_set():
            break
        try:
            for record in _SEARCH[provider](query, limit, credentials):
                doi = record["doi"].casefold()
                if doi and doi in by_doi:
                    existing = by_doi[doi]
                    if provider not in existing["provider"].split(", "):
                        existing["provider"] += ", " + provider
                    for field in _FIELDS:
                        existing[field] = existing[field] or record[field]
                elif any(record.values()):
                    record["provider"] = provider
                    records.append(record)
                    if doi:
                        by_doi[doi] = record
        except Exception:
            # Provider exceptions can contain the complete query or API key.
            failed.append(provider)
    return records, failed


def _escape(text):
    return re.sub(r"([\\`*_{}\[\]()<>#!|~&])", r"\\\1", " ".join(text.split()))


def _origin(record):
    origin = record.get("provider") or "User-entered"
    if record.get("edited"):
        origin += "; user edits: " + record["edited"]
    return origin


def _citation(record):
    parts = [_escape(record.get(field) or "Unavailable") for field in _FIELDS[:4]]
    doi = _doi(record.get("doi", ""))
    url = record.get("url", "").strip()
    link = "Source unavailable"
    if doi:
        link = f"[DOI](https://doi.org/{quote(doi, safe='/')})"
    elif url:
        try:
            parsed = urlsplit(url)
            if parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None:
                link = f"[Source]({quote(url, safe=':/?&=%+#')})"
        except ValueError:
            pass
    return ". ".join(parts + [link, _escape(_origin(record))]) + "."


def _answer(provider, payload, credentials, cancelled, wait=_AI_WAIT):
    """The reply text and whether the length limit cut it short, or None when cancelled."""
    key = _credential(provider, *credentials)
    if cancelled.is_set():
        return None
    try:
        data = _request(_AI[provider], wait=wait, json=payload, headers={"Authorization": "Bearer " + key})
        choice = data["choices"][0]
        content = choice["message"].get("content")
        cut = choice.get("finish_reason") == "length"
        if cut and not str(content or "").strip():
            raise _Failed("The reply was cut off before any text", "",
                          "Raise the maximum reply length or lower the thinking effort in Settings.")
        if not isinstance(content, str) or not content.strip():
            raise ValueError
    except _Failed:
        raise
    except Exception as error:
        raise _explain(error, key, wait) from None  # Described here, while the key is known and can be removed.
    return content.strip(), cut


def _button(layout, title, action):
    button = QPushButton(title)
    button.setAutoDefault(False)
    button.clicked.connect(action)
    layout.addWidget(button)
    return button


def _label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _review(parent, title, notice, text, action):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    layout.addWidget(_label(notice))
    view = QPlainTextEdit()
    view.setReadOnly(True)
    view.setPlainText(text)
    layout.addWidget(view)
    _button(layout, action, dialog.accept)
    _button(layout, "Cancel", dialog.reject)
    dialog.resize(640, 460)
    approved = dialog.exec()
    dialog.deleteLater()
    return bool(approved)


def _worker(job, output):
    try:
        output.put((job(), None))
    except Exception as error:
        output.put((None, error))


class _Dialog(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(700, 590)
        layout = QVBoxLayout(self)
        self.panel = QWidget()
        layout.addWidget(self.panel)
        self.form = QVBoxLayout(self.panel)
        self.status = _label("")
        layout.addWidget(self.status)
        self.context = []  # What was asked of whom, for the failure report.
        self.report = ""
        self.details = _button(layout, "Debug details", self.show_details)
        self.details.hide()
        self.close_button = _button(layout, "Cancel", self.reject)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("API key — blank uses this provider’s saved key")
        self.remember = QCheckBox("Save entered key in system keyring on confirmed request")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.cancelled = Event()
        self.finished.connect(self._stop)
        self.value = None

    def add_provider(self):
        """Provider, model and key fields, starting from the provider used last."""
        self.provider = QComboBox()
        self.provider.addItems(list(_AI))
        self.provider.setCurrentIndex(-1)
        self.provider.setPlaceholderText("Choose provider")
        self.model = QLineEdit()
        self.model.setPlaceholderText("Provider model ID")
        self.provider.currentIndexChanged.connect(self.reset_provider)
        for widget in (self.provider, self.model, self.key, self.remember):
            self.form.addWidget(widget)
        remembered = ai_settings.preferences().value("provider", "", type=str)
        if remembered in _AI:
            self.provider.setCurrentText(remembered)

    def reset_provider(self):
        self.key.clear()
        provider = self.provider.currentText()
        self.model.setText(ai_settings.preferences().value(f"model/{provider}", "", type=str))
        self.remember.setChecked(False)

    def send_ai(self, payload, preview, options, callback):
        """Show exactly what will be sent; once confirmed, call the provider in the background."""
        provider, model = self.provider.currentText(), payload["model"]
        tuned = []
        if options["effort"]:
            payload["reasoning_effort"] = options["effort"]
            tuned.append(f"thinking effort {options['effort']}")
        if options["length"]:
            payload["max_completion_tokens"] = options["length"]
            tuned.append(f"reply limit {options['length']} tokens")
        if options["creativity"] >= 0:
            payload["temperature"] = round(options["creativity"], 1)
            tuned.append(f"creativity {payload['temperature']}")
        tuned = ", ".join(tuned) or "model defaults"
        if not _review(self, "Review AI request",
                       f"Send to {provider} ({model}) at {_AI[provider]}?\nSettings: {tuned}.",
                       preview, "Send to " + provider):
            return False
        store = ai_settings.preferences()
        store.setValue("provider", provider)
        store.setValue(f"model/{provider}", model)
        self.context = [("Provider", provider), ("Model ID", _scrub(model, self.key.text().strip())),
                        ("Address", _AI[provider]),
                        ("API key", "typed in this window" if self.key.text().strip() else "saved one"),
                        ("Settings", f"{tuned}, wait {options['wait']} seconds")]
        self.run_job(partial(_answer, provider, payload, self.credentials(), self.cancelled, options["wait"]),
                     callback)
        return True

    def _stop(self):
        self.cancelled.set()
        self.timer.stop()
        self.key.clear()

    def credentials(self):
        return self.key.text().strip(), self.remember.isChecked()

    def run_job(self, job, callback):
        self.panel.setEnabled(False)
        self.details.hide()
        self.status.setText(_WAITING)
        self.output = SimpleQueue()
        self.callback = callback
        self.started = monotonic()
        Thread(target=_worker, args=(job, self.output), daemon=True).start()
        self.timer.start(40)

    def _poll(self):
        try:
            result, error = self.output.get_nowait()
        except Empty:
            waited = int(monotonic() - self.started)
            if waited >= 3:
                self.status.setText(f"{_WAITING} Waited {waited} seconds.")
            return
        self.timer.stop()
        self.panel.setEnabled(True)
        if result is None:
            self.status.setText("Request failed. Check connection, provider limits, model, key and keyring. "
                                "Debug details shows what happened.")
            if error is not None:
                self.report = self._report(error)
                self.details.show()
        else:
            self.callback(result)

    def _report(self, error):
        failure = error if isinstance(error, _Failed) else _explain(error, self.key.text().strip())
        lines = [f"Time: {datetime.now():%Y-%m-%d %H:%M:%S}",
                 *(f"{name}: {value}" for name, value in self.context),
                 "", "What happened", failure.result]
        if failure.detail:
            lines += ["", "Message", failure.detail]
        lines += ["", "What to try", failure.hint, "",
                  "Your API key is removed. Read this through before sharing it."]
        return "\n".join(lines)

    def show_details(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Request details")
        dialog.resize(600, 420)
        layout = QVBoxLayout(dialog)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(self.report)
        layout.addWidget(view)
        _button(layout, "Copy", lambda: QApplication.clipboard().setText(self.report))
        _button(layout, "Close", dialog.accept)
        dialog.exec()
        dialog.deleteLater()

    def choose(self):
        try:
            return self.value if self.exec() else None
        finally:
            self.deleteLater()


class _Editor(QDialog):
    def __init__(self, parent, record, files):
        super().__init__(parent)
        self.setWindowTitle("Review metadata — local changes only")
        self.record = record
        form = QFormLayout(self)
        form.addRow(_label(_origin(record) + ". Files are private and unverified."))
        self.fields = {}
        for field in _FIELDS:
            line = QLineEdit()
            value = record.get(field, "")
            line.setMaxLength(max(32767, 2 * len(value)))
            line.setText(value)
            line.setPlaceholderText("Unavailable")
            form.addRow(field.capitalize(), line)
            self.fields[field] = line
        self.file = QComboBox()
        self.file.addItem("None", "")
        for fid, info in files.items():
            self.file.addItem(f"{info['name']} — {fid}", fid)
        fid = record.get("file", "")
        if fid and fid not in files:
            self.file.addItem("Missing — " + fid, fid)
        self.file.setCurrentIndex(self.file.findData(fid))
        form.addRow("Local file", self.file)
        _button(form, "Apply to working library", self.accept)
        _button(form, "Cancel", self.reject)
        self.resize(600, 350)

    def updated(self):
        result = self.record.copy()
        result["file"] = self.file.currentData()
        result.setdefault("provider", "User-entered")
        changed = set(filter(None, result.get("edited", "").split(", ")))
        for field, line in self.fields.items():
            if line.text() != result.get(field, ""):
                changed.add(field)
                result[field] = line.text()
        if changed and result["provider"] != "User-entered":
            result["edited"] = ", ".join(sorted(changed))
        return result


class _Research(_Dialog):
    def __init__(self, parent, records, files):
        super().__init__(parent, "Research — unsaved working library")
        self.records = {rid: record.copy() for rid, record in records.items()}
        self.files = files
        self.query = QLineEdit()
        self.query.setPlaceholderText("Scholarly search terms")
        self.form.addWidget(self.query)
        row = QHBoxLayout()
        self.form.addLayout(row)
        self.providers = {}
        for name in _SEARCH:
            check = QCheckBox(name)
            check.setChecked(name in ("Crossref", "Europe PMC"))
            row.addWidget(check)
            self.providers[name] = check
        self.limit = QSpinBox()
        self.limit.setRange(1, 50)
        self.limit.setValue(10)
        self.limit.setSuffix(" per provider")
        row.addWidget(self.limit)
        _button(row, "Review search", self.search)
        for widget in (self.key, self.remember):
            widget.hide()
            self.providers["OpenAlex"].toggled.connect(widget.setVisible)
            self.form.addWidget(widget)
        self.results = QListWidget()
        self.form.addWidget(self.results)
        row = QHBoxLayout()
        self.form.addLayout(row)
        _button(row, "Review and add selected result", self.add_result)
        _button(row, "Ask AI about results", partial(self.ask_ai, self.results))
        self.form.addWidget(_label("Local library — files are not uploaded or verified"))
        self.library = QListWidget()
        for listing in (self.results, self.library):
            listing.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
            listing.setToolTip("Ctrl-click or Shift-click to compare several sources with AI")
        self.form.addWidget(self.library)
        row = QHBoxLayout()
        self.form.addLayout(row)
        _button(row, "New record", lambda: self.edit({}))
        _button(row, "Edit / link file", self.edit_selected)
        _button(row, "Save library", lambda: self.save(""))
        _button(row, "Preview citation", self.cite)
        _button(row, "Ask AI about library", partial(self.ask_ai, self.library))
        row = QHBoxLayout()
        self.form.addLayout(row)
        _button(row, "Import BibTeX…", self.import_bibtex)
        _button(row, "Export BibTeX…", self.export_bibtex)
        self.refresh()

    def import_bibtex(self):
        name = QFileDialog.getOpenFileName(self, "Import BibTeX", "", "BibTeX (*.bib);;All files (*)")[0]
        if not name:
            return
        try:
            path = Path(name)
            if path.stat().st_size > 5_000_000:
                raise ValueError("The file is larger than 5 MB.")
            found = citations.parse_bibtex(path.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, ValueError) as exc:
            self.status.setText(f"Could not import: {exc}")
            return

        def identity(record):
            return (record.get("doi", "").casefold()
                    or (record.get("title", "").casefold(), record.get("year", "")))

        known = {identity(record) for record in self.records.values()}
        added = 0
        for record in found:
            if identity(record) not in known:
                known.add(identity(record))
                self.records[uuid4().hex] = dict(record, provider="BibTeX import")
                added += 1
        self.refresh()
        skipped = len(found) - added
        self.status.setText(f"{added} record(s) added, {skipped} already in the library. Choose Save library to "
                            "keep them." if found else "No references were found in that file.")

    def export_bibtex(self):
        rows = {index.row() for index in self.library.selectedIndexes()}
        chosen = {rid: record for row, (rid, record) in enumerate(self.records.items()) if not rows or row in rows}
        if not chosen:
            self.status.setText("The library is empty.")
            return
        name = QFileDialog.getSaveFileName(self, "Export BibTeX", "references.bib", "BibTeX (*.bib)")[0]
        if not name:
            return
        try:
            Path(name).write_text(citations.to_bibtex(chosen), encoding="utf-8")
        except OSError as exc:
            self.status.setText(f"Could not export: {exc}")
            return
        which = "selected" if rows else "all"
        self.status.setText(f"Exported {which} {len(chosen)} record(s).")

    def ask_ai(self, listing):
        rows = sorted(index.row() for index in listing.selectedIndexes())
        if not rows:
            self.status.setText("Select one or more sources in this list first.")
            return
        library = listing is self.library
        records = list(self.records.values()) if library else self.hits
        assistant = _Assistant(self, "", {})
        assistant.setWindowTitle("Research AI — metadata is not full text")
        assistant.approve.setText("Save library and insert latest answer")
        for i, row in enumerate(rows, 1):
            record = records[row]
            title = record.get("title") or "Unavailable"
            metadata = "\n".join(f"{k.title()}: {record.get(k) or 'Unavailable'}" for k in _FIELDS)
            assistant.add_source(f"Metadata {i}: {title} — {_origin(record)}", metadata, True)
            file = self.files.get(record.get("file"), {}) if library else {}
            if file.get("text"):
                assistant.add_source(f"Document {i}: {file['name']}", file["text"], False)
        assistant.question.setPlaceholderText("Compare these sources or suggest follow-up searches")
        draft = assistant.choose()
        if draft:
            self.save(draft)

    def refresh(self, selected=None):
        self.library.clear()
        for rid, record in self.records.items():
            fid = record.get("file")
            name = self.files.get(fid, {}).get("name", "Missing") if fid else ""
            self.library.addItem(f"{record.get('title') or 'Unavailable'} — {_origin(record)}  {name}")
            if rid == selected:
                self.library.setCurrentRow(self.library.count() - 1)

    def search(self):
        names = [name for name, box in self.providers.items() if box.isChecked()]
        query = self.query.text().strip()
        if not names or not query:
            self.status.setText("Enter search terms and select at least one provider.")
            return
        if _review(self, "Confirm search", "Send these terms to " + ", ".join(names) + "?",
                   query, "Send search"):
            self.results.clear()
            credentials = self.credentials() if "OpenAlex" in names else ("", False)
            self.run_job(partial(_search, names, query, self.limit.value(), credentials,
                                 self.cancelled), self.show_results)

    def show_results(self, result):
        self.hits, failed = result
        for record in self.hits:
            self.results.addItem(f"{record['provider']} — {record['title'] or 'Unavailable'} "
                                 f"({record['year'] or 'Unavailable'})")
        message = f"{len(self.hits)} results. Matching DOIs grouped."
        if failed:
            message += " Failed: " + ", ".join(failed) + ". Check access, limits and connection."
        self.status.setText(message)

    def add_result(self):
        row = self.results.currentRow()
        if row >= 0:
            self.edit(self.hits[row])

    def selected(self):
        row = self.library.currentRow()
        if row >= 0:
            return list(self.records)[row]
        self.status.setText("Select a library record first.")

    def edit_selected(self):
        rid = self.selected()
        if rid:
            self.edit(self.records[rid], rid)

    def edit(self, record, rid=None):
        editor = _Editor(self, record, self.files)
        if editor.exec():
            rid = rid or uuid4().hex
            self.records[rid] = editor.updated()
            self.refresh(rid)
            self.status.setText("Unsaved library changes.")
        editor.deleteLater()

    def cite(self):
        rid = self.selected()
        if rid:
            text = _citation(self.records[rid])
            if _review(self, "Citation Markdown", "A citation does not verify an AI claim.",
                       text, "Save library and insert citation"):
                self.save(text)

    def save(self, citation):
        self.value = self.records, citation
        self.accept()


class _Assistant(_Dialog):
    def __init__(self, parent, selection, sources):
        super().__init__(parent, "AI chat")
        self.history = []
        self.resize(740, 720)
        self.add_provider()
        self.history_note = _label("")
        self.form.addWidget(self.history_note)
        self.inputs = []
        self.listing = QListWidget()
        if selection.strip():
            self.add_source("Current selection", selection, True)
        for name, text in sources.items():
            if text.strip():
                self.add_source("Source: " + name, text, False)
        self.form.addWidget(self.listing)
        self.draft = QPlainTextEdit()
        self.draft.setReadOnly(True)
        self.draft.setPlaceholderText("Temporary conversation. Closing or inserting clears this chat.")
        self.form.addWidget(self.draft, 2)
        self.quick = QComboBox()
        self.quick.setPlaceholderText("Quick questions")
        self.quick.activated.connect(self.use_quick)
        self.form.addWidget(self.quick)
        self.question = QLineEdit()
        self.question.setPlaceholderText("Ask a question or follow up…")
        self.question.returnPressed.connect(self.send)
        self.form.addWidget(self.question)
        row = QHBoxLayout()
        self.form.addLayout(row)
        _button(row, "Review && send", self.send)  # A single & would be read as a shortcut.
        _button(row, "Clear chat", self.clear_chat)
        _button(row, "Settings…", self.open_settings)
        self.approve = _button(row, "Approve and insert latest answer", self.insert)
        self.approve.setEnabled(False)
        self.apply_options()

    def apply_options(self):
        self.options = ai_settings.load()
        earlier = ("Follow-ups include earlier questions and answers, not earlier source files."
                   if self.options["history"] else "Follow-ups are sent without earlier turns.")
        self.history_note.setText("Select sources for this turn. A blank question summarizes them. " + earlier)
        self.quick.clear()
        self.quick.addItems([line.strip() for line in self.options["quick"].splitlines() if line.strip()])
        self.quick.setCurrentIndex(-1)

    def use_quick(self):
        self.question.setText(self.quick.currentText())
        self.quick.setCurrentIndex(-1)
        self.question.setFocus()

    def open_settings(self):
        dialog = ai_settings.SettingsDialog(self)
        if dialog.exec():
            self.apply_options()
        dialog.deleteLater()

    def clear_chat(self):
        self.history.clear()
        self.draft.clear()
        self.question.clear()
        self.status.clear()
        self.approve.setEnabled(False)
        for i in range(self.listing.count()):
            self.listing.item(i).setCheckState(Qt.CheckState.Unchecked)

    def add_source(self, name, text, checked):
        self.inputs.append({"name": name, "text": text})
        self.listing.addItem(name)
        item = self.listing.item(self.listing.count() - 1)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def send(self):
        provider = self.provider.currentText()
        model = self.model.text().strip()
        chosen = [source for i, source in enumerate(self.inputs)
                  if self.listing.item(i).checkState() == Qt.CheckState.Checked]
        question = self.question.text().strip()
        if not provider or not model or not (chosen or question):
            self.status.setText("Choose a provider and model, then enter a question or select sources.")
            return
        prompt = {"task": question or "Summarize the supplied content.",
                  "sources": chosen}
        options = self.options
        earlier = self.history if options["history"] else []
        payload = {"model": model, "messages": [
            {"role": "system", "content": options["instructions"]},
            *earlier,
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False, indent=2)},
        ]}
        preview = "\n\n".join(message["role"] + ":\n" + message["content"]
                              for message in payload["messages"])
        if not self.send_ai(payload, preview, options, self.show_draft):
            return
        names = ", ".join(_escape(item["name"]) for item in chosen)
        self.sent_question = prompt["task"]
        self.attribution = (f"**AI draft ({provider}) — claims and citations unverified.** "
                            f"Sources this turn: {names or 'none'}. "
                            f"Earlier chat turns supplied: {len(earlier) // 2}.")
        self.approve.setEnabled(False)

    def show_draft(self, reply):
        content, cut = reply
        marked = self.attribution + "\n\n" + content
        self.latest = marked if self.options["label"] else content
        self.history.extend([{"role": "user", "content": self.sent_question},
                             {"role": "assistant", "content": content}])
        # The window always marks the reply as a draft, whatever gets inserted.
        self.draft.appendPlainText(f"You: {self.sent_question}\n\n{marked}\n")
        self.question.clear()
        self.question.setFocus()
        warning = " The reply reached the length limit and is cut off." if cut else ""
        self.status.setText("Draft only. Verify all claims, citations and links." + warning)
        self.approve.setEnabled(True)

    def insert(self):
        if self.history:
            self.value = self.latest
            self.accept()


def research(parent, records: dict, files: dict) -> tuple[dict, str] | None:
    """Return a replacement library and optional citation, or None on cancellation."""
    return _Research(parent, records, files).choose()


def ai(parent, selection: str, sources: dict[str, str]) -> str | None:
    """Return explicitly approved draft Markdown, or None."""
    return _Assistant(parent, selection, sources).choose()
