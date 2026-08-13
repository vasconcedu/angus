#!/venv/bin/python3

"""
Angus: PhD research navigator

A terminal-based, MacGyver-themed research references navigator for the discerning PhD student who engineers his own way.

"If you don't have the right equipment for the job, you just have to make it yourself." 📎
"""

import sqlite3
import os
import subprocess
import datetime
import unicodedata
import colorsys
import shutil
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, List
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, Grid, VerticalScroll
from textual.screen import Screen, ModalScreen
from textual.widgets import (
    DataTable, Header, Footer, Static, Input, TextArea, Button, Label,
    ListView, ListItem, Checkbox, Select, Markdown
)
from textual.binding import Binding
from textual.reactive import reactive
from textual.coordinate import Coordinate


# ===============================================================================
# DATABASE LAYER
# ===============================================================================

DB_PATH = Path(__file__).with_suffix(".db")

INIT_SQL = """
CREATE TABLE IF NOT EXISTS "references" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    authors TEXT,
    year INTEGER,
    venue TEXT,
    doi TEXT,
    url TEXT,
    pdf_path TEXT,
    notes TEXT,
    tags TEXT,
    status TEXT DEFAULT 'unread',
    priority INTEGER DEFAULT 0,
    alias TEXT,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS citations (
    from_ref_id INTEGER NOT NULL,
    to_ref_id INTEGER NOT NULL,
    PRIMARY KEY (from_ref_id, to_ref_id),
    FOREIGN KEY (from_ref_id) REFERENCES "references"(id) ON DELETE CASCADE,
    FOREIGN KEY (to_ref_id) REFERENCES "references"(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_refs_year ON "references"(year);
CREATE INDEX IF NOT EXISTS idx_refs_status ON "references"(status);
CREATE INDEX IF NOT EXISTS idx_refs_tags ON "references"(tags);
CREATE INDEX IF NOT EXISTS idx_citations_from ON citations(from_ref_id);
CREATE INDEX IF NOT EXISTS idx_citations_to ON citations(to_ref_id);
"""

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = get_db()
    conn.executescript(INIT_SQL)
    conn.close()


@dataclass
class Reference:
    id: Optional[int]
    title: str
    authors: str = ""
    year: Optional[int] = None
    venue: str = ""
    doi: str = ""
    url: str = ""
    pdf_path: str = ""
    notes: str = ""
    tags: str = ""
    status: str = "unread"
    priority: int = 0
    alias: str = ""
    added_at: Optional[str] = None
    updated_at: Optional[str] = None


class RefStore:
    STATUS_EMOJI = {
        "unread": "📕",
        "reading": "📖",
        "read": "✅",
        "flagged": "🚩",
    }

    def __init__(self):
        self.conn = get_db()

    def list_all(self, search: str = "", status_filter: str = "") -> List[Reference]:
        sql = 'SELECT * FROM "references" WHERE 1=1'
        params = []
        if search:
            sql += " AND (title LIKE ? OR authors LIKE ? OR tags LIKE ? OR venue LIKE ? OR alias LIKE ?)"
            like = f"%{search}%"
            params += [like, like, like, like, like]
        if status_filter and status_filter != "all":
            sql += " AND status = ?"
            params.append(status_filter)
        sql += " ORDER BY priority DESC, year DESC, title"
        rows = self.conn.execute(sql, params).fetchall()
        return [self._row_to_ref(r) for r in rows]

    def get(self, ref_id: int) -> Optional[Reference]:
        row = self.conn.execute('SELECT * FROM "references" WHERE id = ?', (ref_id,)).fetchone()
        return self._row_to_ref(row) if row else None

    _NON_ASCII_MAP = str.maketrans({
        "Ø": "O", "ø": "o",
        "Ł": "L", "ł": "l",
        "Đ": "D", "đ": "d",
        "Æ": "AE", "æ": "ae",
        "Œ": "OE", "œ": "oe",
        "Þ": "Th", "þ": "th",
    })

    def _normalize_name(self, text: str) -> str:
        """Strip accents and non-ASCII from names for alias generation."""
        mapped = text.translate(self._NON_ASCII_MAP)
        normalized = unicodedata.normalize("NFKD", mapped)
        ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
        return ascii_text

    def _first_author_lastname(self, authors: str) -> str:
        if not authors:
            return "Unknown"
        first = authors.split(",")[0].strip()
        parts = first.split()
        return self._normalize_name(parts[-1]) if parts else self._normalize_name(first)

    def _resolve_alias(self, authors: str, year: Optional[int], exclude_id: Optional[int] = None) -> str:
        base = self._first_author_lastname(authors)
        year_str = str(year) if year else ""
        candidate = f"{base}{year_str}"
        rows = self.conn.execute(
            'SELECT id, alias FROM "references" WHERE alias LIKE ? AND alias IS NOT NULL',
            (f"{candidate}%",),
        ).fetchall()
        existing = {row["id"]: row["alias"] for row in rows if exclude_id is None or row["id"] != exclude_id}
        taken = set(existing.values())
        if candidate not in taken:
            return candidate
        for suffix in "abcdefghijklmnopqrstuvwxyz":
            if f"{candidate}{suffix}" not in taken:
                return f"{candidate}{suffix}"
        return candidate

    def save(self, ref: Reference) -> Reference:
        now = datetime.datetime.now().isoformat()
        if not ref.alias:
            ref.alias = self._resolve_alias(ref.authors, ref.year, exclude_id=ref.id)
        data = {
            "title": ref.title,
            "authors": ref.authors,
            "year": ref.year,
            "venue": ref.venue,
            "doi": ref.doi,
            "url": ref.url,
            "pdf_path": ref.pdf_path,
            "notes": ref.notes,
            "tags": ref.tags,
            "status": ref.status,
            "priority": ref.priority,
            "alias": ref.alias,
            "updated_at": now,
        }
        if ref.id:
            self.conn.execute(
                '''UPDATE "references" SET
                    title=:title, authors=:authors, year=:year, venue=:venue,
                    doi=:doi, url=:url, pdf_path=:pdf_path, notes=:notes,
                    tags=:tags, status=:status, priority=:priority, alias=:alias, updated_at=:updated_at
                WHERE id=:id''',
                {**data, "id": ref.id},
            )
            ref_id = ref.id
        else:
            cursor = self.conn.execute(
                '''INSERT INTO "references"
                    (title, authors, year, venue, doi, url, pdf_path, notes, tags, status, priority, alias, updated_at)
                VALUES
                    (:title, :authors, :year, :venue, :doi, :url, :pdf_path, :notes, :tags, :status, :priority, :alias, :updated_at)''',
                data,
            )
            ref_id = cursor.lastrowid
        self.conn.commit()
        return self.get(ref_id)

    def delete(self, ref_id: int) -> None:
        self.conn.execute('DELETE FROM "references" WHERE id = ?', (ref_id,))
        self.conn.commit()

    def get_citations(self, ref_id: int) -> List[Reference]:
        rows = self.conn.execute(
            'SELECT r.* FROM "references" r JOIN citations c ON r.id = c.to_ref_id WHERE c.from_ref_id = ? ORDER BY r.year DESC, r.title',
            (ref_id,),
        ).fetchall()
        return [self._row_to_ref(r) for r in rows]

    def get_cited_by(self, ref_id: int) -> List[Reference]:
        rows = self.conn.execute(
            'SELECT r.* FROM "references" r JOIN citations c ON r.id = c.from_ref_id WHERE c.to_ref_id = ? ORDER BY r.year DESC, r.title',
            (ref_id,),
        ).fetchall()
        return [self._row_to_ref(r) for r in rows]

    def add_citation(self, from_ref_id: int, to_ref_id: int) -> None:
        self.conn.execute(
            'INSERT OR IGNORE INTO citations (from_ref_id, to_ref_id) VALUES (?, ?)',
            (from_ref_id, to_ref_id),
        )
        self.conn.commit()

    def remove_citation(self, from_ref_id: int, to_ref_id: int) -> None:
        self.conn.execute(
            'DELETE FROM citations WHERE from_ref_id = ? AND to_ref_id = ?',
            (from_ref_id, to_ref_id),
        )
        self.conn.commit()

    def get_ref_alias(self, ref_id: int) -> str:
        row = self.conn.execute('SELECT alias FROM "references" WHERE id = ?', (ref_id,)).fetchone()
        return row["alias"] if row and row["alias"] else f"#{ref_id}"

    def get_all_refs(self) -> List[Reference]:
        return self.list_all()

    def get_all_citations(self) -> List[tuple]:
        rows = self.conn.execute('SELECT from_ref_id, to_ref_id FROM citations').fetchall()
        return [(r["from_ref_id"], r["to_ref_id"]) for r in rows]

    def get_statistics(self) -> dict:
        conn = self.conn
        total = conn.execute('SELECT COUNT(*) FROM "references"').fetchone()[0]
        status_counts = {}
        for row in conn.execute('SELECT status, COUNT(*) FROM "references" GROUP BY status').fetchall():
            status_counts[row[0]] = row[1]
        priority_row = conn.execute('SELECT MAX(priority), MIN(priority), AVG(priority) FROM "references"').fetchone()
        max_priority = priority_row[0] if priority_row else None
        min_priority = priority_row[1] if priority_row else None
        avg_priority = priority_row[2] if priority_row else None
        year_counts = {}
        for row in conn.execute('SELECT year, COUNT(*) FROM "references" WHERE year IS NOT NULL GROUP BY year ORDER BY year').fetchall():
            year_counts[row[0]] = row[1]
        tag_counts = {}
        for row in conn.execute('SELECT tags FROM "references" WHERE tags IS NOT NULL AND tags != ""').fetchall():
            tags = row[0]
            for tag in [t.strip() for t in tags.split(",") if t.strip()]:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        return {
            "total": total,
            "status_counts": status_counts,
            "max_priority": max_priority,
            "min_priority": min_priority,
            "avg_priority": avg_priority,
            "year_counts": year_counts,
            "tag_counts": tag_counts,
        }

    def get_setting(self, key: str) -> str:
        row = self.conn.execute('SELECT value FROM settings WHERE key = ?', (key,)).fetchone()
        return row["value"] if row else ""

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            'INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            (key, value),
        )
        self.conn.commit()

    def _row_to_ref(self, row: sqlite3.Row) -> Reference:
        return Reference(
            id=row["id"],
            title=row["title"] or "",
            authors=row["authors"] or "",
            year=row["year"],
            venue=row["venue"] or "",
            doi=row["doi"] or "",
            url=row["url"] or "",
            pdf_path=row["pdf_path"] or "",
            notes=row["notes"] or "",
            tags=row["tags"] or "",
            status=row["status"] or "unread",
            priority=row["priority"] or 0,
            alias=row["alias"] or "",
            added_at=row["added_at"],
            updated_at=row["updated_at"],
        )


# ===============================================================================
# SCREENS
# ===============================================================================

class ConfirmScreen(ModalScreen[bool]):
    CSS = """
    ConfirmScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        border: thick #cc3333;
        padding: 1 2;
    }
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__()

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label(self.message, id="msg")
            with Horizontal():
                yield Button("🔙 Abort (No)", variant="primary", id="no")
                yield Button("🔥 Proceed (Yes)", variant="error", id="yes")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class PickReferenceScreen(ModalScreen[Optional[int]]):
    CSS = """
    PickReferenceScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        max-height: 70;
        border: thick #c8a856;
        padding: 1 2;
        background: $surface;
    }
    #pick-title {
        text-align: center;
        text-style: bold;
        height: 3;
        content-align: center middle;
    }
    #pick-search {
        width: 1fr;
        margin: 0 0 1 0;
    }
    #pick-table {
        height: 1fr;
        background: $surface-darken-1;
    }
    #pick-footer {
        height: auto;
        content-align: center middle;
        margin: 1 0 0 0;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, exclude_ref_id: Optional[int], purpose: str) -> None:
        self.exclude_ref_id = exclude_ref_id
        self.purpose = purpose
        self.refs: List[Reference] = []
        super().__init__()

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label(f"{self.purpose}", id="pick-title")
            yield Input(placeholder="Search...", id="pick-search")
            table = DataTable(id="pick-table", cursor_type="row")
            yield table
            with Horizontal(id="pick-footer"):
                yield Button("👆 Select", variant="success", id="pick-select")
                yield Button("🔙 Cancel (esc)", variant="default", id="pick-cancel")

    def on_mount(self) -> None:
        table = self.query_one("#pick-table", DataTable)
        table.add_columns("ID", "Alias", "Year", "Title", "Authors")
        self._refresh_table()

    def _refresh_table(self) -> None:
        search = self.query_one("#pick-search", Input).value.strip()
        all_refs = self.app.store.list_all(search=search)
        self.refs = [r for r in all_refs if r.id != self.exclude_ref_id]
        table = self.query_one("#pick-table", DataTable)
        table.clear()
        for ref in self.refs:
            table.add_row(str(ref.id), ref.alias, str(ref.year or ""), ref.title, ref.authors)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "pick-search":
            self._refresh_table()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "pick-cancel":
            self.dismiss(None)
        elif event.button.id == "pick-select":
            self._select()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._select()

    def _select(self) -> None:
        table = self.query_one("#pick-table", DataTable)
        if table.cursor_row is None:
            return
        try:
            ref_id = int(table.get_row_at(table.cursor_row)[0])
            self.dismiss(ref_id)
        except Exception:
            self.dismiss(None)


class CitationsScreen(ModalScreen):
    CSS = """
    CitationsScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        max-height: 98;
        border: thick #c8a856;
        padding: 1 2;
        background: $surface;
    }
    #cite-scroll {
        height: 1fr;
        background: $surface;
    }
    .cite-table {
        height: 6;
        background: $surface-darken-1;
    }
    .cite-label {
        text-style: bold;
        color: $primary;
        margin: 1 0 0 0;
    }
    #button-row {
        height: auto;
        margin: 1 0 0 0;
        content-align: center middle;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
    ]

    def __init__(self, ref_id: int) -> None:
        self.ref_id = ref_id
        super().__init__()

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label(f"Citations for #{self.ref_id}", classes="dialog-title")
            with VerticalScroll(id="cite-scroll"):
                yield Label("This paper cites:", classes="cite-label")
                yield DataTable(id="citations-table", classes="cite-table", cursor_type="row")
                with Horizontal():
                    yield Button("➕ Add", id="add-citation", variant="success")
                    yield Button("➖ Remove", id="remove-citation", variant="error")
                yield Label("Cited by:", classes="cite-label")
                yield DataTable(id="cited-by-table", classes="cite-table", cursor_type="row")
                with Horizontal():
                    yield Button("➕ Add", id="add-cited-by", variant="success")
                    yield Button("➖ Remove", id="remove-cited-by", variant="error")
            with Horizontal(id="button-row"):
                yield Button("🔙 Back (esc)", variant="default", id="back")

    def on_mount(self) -> None:
        table = self.query_one("#citations-table", DataTable)
        table.add_columns("ID", "Year", "Alias", "Title")
        table = self.query_one("#cited-by-table", DataTable)
        table.add_columns("ID", "Year", "Alias", "Title")
        self._refresh()

    def _refresh(self) -> None:
        table = self.query_one("#citations-table", DataTable)
        table.clear()
        cites = self.app.store.get_citations(self.ref_id)
        for ref in cites:
            table.add_row(str(ref.id), str(ref.year or ""), ref.alias, ref.title)

        table = self.query_one("#cited-by-table", DataTable)
        table.clear()
        cited = self.app.store.get_cited_by(self.ref_id)
        for ref in cited:
            table.add_row(str(ref.id), str(ref.year or ""), ref.alias, ref.title)

    def action_cancel(self) -> None:
        self.dismiss()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id
        if btn_id == "back":
            self.dismiss()
        elif btn_id == "add-citation":
            self._add_citation()
        elif btn_id == "remove-citation":
            self._remove_citation()
        elif btn_id == "add-cited-by":
            self._add_cited_by()
        elif btn_id == "remove-cited-by":
            self._remove_cited_by()

    def _add_citation(self) -> None:
        def on_pick(picked_id: Optional[int]) -> None:
            if picked_id:
                self.app.store.add_citation(self.ref_id, picked_id)
                self.app.notify(f"Citation added: #{self.ref_id} -> #{picked_id}")
                self._refresh()
        self.app.push_screen(PickReferenceScreen(self.ref_id, "Add citation (this paper cites...)"), on_pick)

    def _remove_citation(self) -> None:
        table = self.query_one("#citations-table", DataTable)
        if table.cursor_row is None:
            self.app.notify("Select a citation to remove.", severity="warning")
            return
        try:
            to_id = int(table.get_row_at(table.cursor_row)[0])
            self.app.store.remove_citation(self.ref_id, to_id)
            self.app.notify(f"Citation removed: #{self.ref_id} -> #{to_id}")
            self._refresh()
        except Exception:
            pass

    def _add_cited_by(self) -> None:
        def on_pick(picked_id: Optional[int]) -> None:
            if picked_id:
                self.app.store.add_citation(picked_id, self.ref_id)
                self.app.notify(f"Citation added: #{picked_id} -> #{self.ref_id}")
                self._refresh()
        self.app.push_screen(PickReferenceScreen(self.ref_id, "Add citing paper (cited by...)"), on_pick)

    def _remove_cited_by(self) -> None:
        table = self.query_one("#cited-by-table", DataTable)
        if table.cursor_row is None:
            self.app.notify("Select a citing paper to remove.", severity="warning")
            return
        try:
            from_id = int(table.get_row_at(table.cursor_row)[0])
            self.app.store.remove_citation(from_id, self.ref_id)
            self.app.notify(f"Citation removed: #{from_id} -> #{self.ref_id}")
            self._refresh()
        except Exception:
            pass


class NotesTextArea(TextArea):
    """TextArea that copies/pastes to the system clipboard via xclip."""

    def action_copy(self) -> None:
        selected = self.selected_text
        if not selected:
            return
        xclip = shutil.which("xclip")
        if xclip:
            subprocess.run(
                [xclip, "-selection", "clipboard"],
                input=selected,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
        else:
            self.app.copy_to_clipboard(selected)

    def action_paste(self) -> None:
        if self.read_only:
            return
        xclip = shutil.which("xclip")
        if xclip:
            result = subprocess.run(
                [xclip, "-selection", "clipboard", "-o"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            clipboard = result.stdout if result.returncode == 0 else ""
        else:
            clipboard = self.app.clipboard
        if result := self._replace_via_keyboard(clipboard, *self.selection):
            self.move_cursor(result.end_location)


class DetailScreen(Screen):
    CSS = """
    DetailScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        max-height: 98;
        border: thick #c8a856;
        padding: 1 2;
        background: $surface;
    }
    .field-row {
        height: auto;
        margin: 0 0 1 0;
    }
    .field-label {
        width: 15;
        content-align: left middle;
    }
    .field-input {
        width: 1fr;
    }
    #notes {
        height: 16;
    }
    #button-row {
        height: auto;
        margin: 1 0 0 0;
        content-align: center middle;
    }
    .cite-summary {
        height: auto;
        color: $text-muted;
        margin: 0 0 1 0;
    }
    """

    BINDINGS = [
        Binding("ctrl+s", "save", "Save"),
        Binding("ctrl+o", "open_pdf", "Open PDF"),
        Binding("ctrl+l", "manage_citations", "Citations"),
        Binding("ctrl+d", "delete", "Delete"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, ref: Optional[Reference] = None) -> None:
        self.ref = ref or Reference(id=None, title="")
        super().__init__()

    def compose(self) -> ComposeResult:
        title = "Field Prep: New Reference" if self.ref.id is None else f"Lab Log: Edit #{self.ref.id}"
        with Container(id="dialog"):
            yield Label(title, classes="dialog-title")
            with Horizontal(classes="field-row"):
                yield Label("Title", classes="field-label")
                yield Input(value=self.ref.title, id="title", classes="field-input")
            if self.ref.id:
                with Horizontal(classes="field-row"):
                    yield Label("Alias", classes="field-label")
                    yield Input(value=self.ref.alias, id="alias", classes="field-input", disabled=True)
            with Horizontal(classes="field-row"):
                yield Label("Authors", classes="field-label")
                yield Input(value=self.ref.authors, id="authors", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("Year", classes="field-label")
                yield Input(value=str(self.ref.year or ""), id="year", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("Venue", classes="field-label")
                yield Input(value=self.ref.venue, id="venue", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("DOI", classes="field-label")
                yield Input(value=self.ref.doi, id="doi", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("URL", classes="field-label")
                yield Input(value=self.ref.url, id="url", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("PDF Path", classes="field-label")
                yield Input(value=self.ref.pdf_path, id="pdf_path", classes="field-input")
                yield Button("📄 Open", variant="primary", id="open_pdf_inline")
            with Horizontal(classes="field-row"):
                yield Label("Tags", classes="field-label")
                yield Input(value=self.ref.tags, id="tags", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("Priority", classes="field-label")
                yield Input(value=str(self.ref.priority), id="priority", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("Status", classes="field-label")
                status_options = [("📕 Unread", "unread"), ("📖 Reading", "reading"), ("✅ Read", "read"), ("🚩 Flagged", "flagged")]
                current = self.ref.status or "unread"
                yield Select(status_options, value=current, id="status", classes="field-input")
            with Horizontal(classes="field-row"):
                yield Label("Notes", classes="field-label")
            yield NotesTextArea(text=self.ref.notes, id="notes", classes="field-input")
            if self.ref.id:
                yield Label("Cites: loading...", id="cites-summary", classes="cite-summary")
                yield Label("Cited by: loading...", id="cited-by-summary", classes="cite-summary")
            with Horizontal(id="button-row"):
                yield Button("💾 Save (ctrl+s)", variant="success", id="save")
                if self.ref.pdf_path:
                    yield Button("📄 Open PDF (ctrl+o)", variant="primary", id="open_pdf")
                if self.ref.id:
                    yield Button("🔗 Citations (ctrl+l)", variant="primary", id="manage-citations")
                    yield Button("❌ Delete (ctrl+d)", variant="error", id="delete")
                yield Button("🔙 Cancel (esc)", variant="default", id="cancel")

    def on_mount(self) -> None:
        if self.ref.id:
            self._refresh_cite_summaries()

    def _refresh_cite_summaries(self) -> None:
        if not self.ref.id:
            return
        cites = self.app.store.get_citations(self.ref.id)
        cited = self.app.store.get_cited_by(self.ref.id)
        cites_label = self.query_one("#cites-summary", Label)
        cited_label = self.query_one("#cited-by-summary", Label)
        if cites:
            aliases = ", ".join([r.alias for r in cites[:5]])
            if len(cites) > 5:
                aliases += f" (+{len(cites) - 5} more)"
            cites_label.update(f"Cites: {aliases}")
        else:
            cites_label.update("Cites: (none)")
        if cited:
            aliases = ", ".join([r.alias for r in cited[:5]])
            if len(cited) > 5:
                aliases += f" (+{len(cited) - 5} more)"
            cited_label.update(f"Cited by: {aliases}")
        else:
            cited_label.update("Cited by: (none)")

    def action_save(self) -> None:
        self._save()

    def action_open_pdf(self) -> None:
        self._open_pdf()

    def action_cancel(self) -> None:
        self.app.pop_screen()

    def _open_pdf(self) -> None:
        pdf_path = self.query_one("#pdf_path", Input).value.strip()
        if not pdf_path:
            self.app.notify("No PDF path set.", severity="error")
            return
        base = Path(self.app.store.get_setting("pdf_base_path") or ".").expanduser()
        path = base / pdf_path if not Path(pdf_path).is_absolute() else Path(pdf_path).expanduser()
        if not path.exists():
            self.app.notify(f"PDF not found: {path}", severity="error")
            return
        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif os.uname().sysname == "Darwin":
                subprocess.run(["open", str(path)], check=True)
            else:
                subprocess.run(["xdg-open", str(path)], check=True)
            self.app.notify(f"PDF opened: {path.name}")
        except Exception as e:
            self.app.notify(f"Error opening PDF: {e}", severity="error")

    def action_manage_citations(self) -> None:
        self._manage_citations()

    def _manage_citations(self) -> None:
        if not self.ref.id:
            return
        def on_citations_closed(_: Optional[None]) -> None:
            self._refresh_cite_summaries()
        self.app.push_screen(CitationsScreen(self.ref.id), on_citations_closed)

    def action_delete(self) -> None:
        self._delete()

    def _delete(self) -> None:
        if not self.ref.id:
            return
        def on_confirm(confirmed: bool) -> None:
            if confirmed:
                self.app.store.delete(self.ref.id)
                self.app.notify(f"Reference #{self.ref.id} deleted.")
                self.app.pop_screen()
                main_screen = self.app.get_screen("main")
                main_screen.refresh_table()
        self.app.push_screen(ConfirmScreen(f"Delete entry #{self.ref.id}?\n{self.ref.title}"), on_confirm)

    def _save(self) -> None:
        try:
            year_str = self.query_one("#year", Input).value.strip()
            year = int(year_str) if year_str else None
        except ValueError:
            year = None
        try:
            priority = int(self.query_one("#priority", Input).value.strip() or "0")
        except ValueError:
            priority = 0

        status_widget = self.query_one("#status", Select)
        status = status_widget.value if status_widget.value else "unread"

        ref = Reference(
            id=self.ref.id,
            title=self.query_one("#title", Input).value,
            authors=self.query_one("#authors", Input).value,
            year=year,
            venue=self.query_one("#venue", Input).value,
            doi=self.query_one("#doi", Input).value,
            url=self.query_one("#url", Input).value,
            pdf_path=self.query_one("#pdf_path", Input).value,
            notes=self.query_one("#notes", NotesTextArea).text,
            tags=self.query_one("#tags", Input).value,
            status=status,
            priority=priority,
            alias=self.ref.alias if self.ref.id else "",
        )
        saved = self.app.store.save(ref)
        self.app.notify(f"Reference #{saved.id} saved.")
        self.app.pop_screen()
        main_screen = self.app.get_screen("main")
        main_screen.refresh_table()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id
        if btn_id == "save":
            self._save()
        elif btn_id == "open_pdf":
            self._open_pdf()
        elif btn_id == "open_pdf_inline":
            self._open_pdf()
        elif btn_id == "delete":
            self._delete()
        elif btn_id == "cancel":
            self.app.pop_screen()
        elif btn_id == "manage-citations":
            self._manage_citations()


class InlineEditScreen(ModalScreen):
    CSS = """
    InlineEditScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        border: thick #c8a856;
        padding: 1 2;
        background: $surface;
    }
    #field-input {
        width: 1fr;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, ref: Reference, field_name: str, label: str) -> None:
        self.ref = ref
        self.field_name = field_name
        self.label = label
        super().__init__()

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label(f"Edit {self.label}: Entry #{self.ref.id}", classes="dialog-title")
            yield Input(value=getattr(self.ref, self.field_name, ""), id="field-input")
            with Horizontal():
                yield Button("Save", variant="success", id="save")
                yield Button("Open PDF", variant="primary", id="open_pdf")
                yield Button("Cancel (esc)", variant="default", id="cancel")

    def action_cancel(self) -> None:
        self.app.pop_screen()

    def _open_pdf(self) -> None:
        current_value = self.query_one("#field-input", Input).value.strip()
        if not current_value:
            self.app.notify("No PDF path set.", severity="error")
            return
        base = Path(self.app.store.get_setting("pdf_base_path") or ".").expanduser()
        path = base / current_value if not Path(current_value).is_absolute() else Path(current_value).expanduser()
        if not path.exists():
            self.app.notify(f"PDF not found: {path}", severity="error")
            return
        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif os.uname().sysname == "Darwin":
                subprocess.run(["open", str(path)], check=True)
            else:
                subprocess.run(["xdg-open", str(path)], check=True)
            self.app.notify(f"PDF opened: {path.name}")
        except Exception as e:
            self.app.notify(f"Error opening PDF: {e}", severity="error")

    def _save(self) -> None:
        new_value = self.query_one("#field-input", Input).value
        setattr(self.ref, self.field_name, new_value)
        self.app.store.save(self.ref)
        self.app.notify(f"{self.label} updated for entry #{self.ref.id}.")
        self.app.pop_screen()
        main_screen = self.app.get_screen("main")
        main_screen.refresh_table()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id
        if btn_id == "save":
            self._save()
        elif btn_id == "open_pdf":
            self._open_pdf()
        elif btn_id == "cancel":
            self.app.pop_screen()


class MainScreen(Screen):
    CSS = """
    MainScreen {
        layout: vertical;
        background: $background;
    }
    #title-bar {
        height: auto;
        content-align: left middle;
        background: #cc3333;
        color: #f0ece4;
        text-style: bold;
    }
    #title-ascii {
        text-align: left;
        text-style: bold;
    }
    #title-subtitle {
        text-align: left;
        text-style: bold;
        height: 1;
    }
    #toolbar {
        height: auto;
        background: $surface;
        color: $text;
        padding: 0 1;
    }
    #search-input {
        width: 42;
    }
    #status-filter {
        width: 22;
    }
    #pdf-path-input {
        width: 30;
    }
    #ref-table {
        height: 1fr;
        background: $surface;
    }
    #status-bar {
        height: auto;
        background: $primary-darken-2;
        color: $text;
        content-align: left middle;
        padding: 0 1;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Exit"),
        Binding("n", "new", "New reference"),
        Binding("e", "edit", "Edit"),
        Binding("d", "delete", "Delete"),
        Binding("o", "open_pdf", "Open PDF"),
        Binding("s", "set_status", "Set status"),
        Binding("r", "refresh", "Refresh"),
        Binding("g", "graph", "Open graph"),
        Binding("t", "stats", "Statistics"),
        Binding("?", "help", "Help"),
    ]

    def __init__(self) -> None:
        self.refs: List[Reference] = []
        self.current_filter: str = ""
        super().__init__()

    def compose(self) -> ComposeResult:
        with Vertical(id="title-bar"):
            yield Static(
                "\n ░█▀█░█▀█░█▀▀░█░█░█▀▀ \n" +
                " ░█▀█░█░█░█░█░█░█░▀▀█ \n" +
                " ░▀░▀░▀░▀░▀▀▀░▀▀▀░▀▀▀ \n",
                id="title-ascii",
            )
            yield Label(" PhD research navigator 📎", id="title-subtitle")
        with Horizontal(id="toolbar"):
            yield Input(placeholder="🔍 Search archives...", id="search-input")
            yield Select(
                [
                    ("📚 All archives", "all"),
                    ("📕 Unread", "unread"),
                    ("📖 Reading", "reading"),
                    ("✅ Read", "read"),
                    ("🚩 Flagged", "flagged"),
                ],
                id="status-filter",
            )
            yield Input(placeholder="Global PDF base path...", id="pdf-path-input")
            yield Button("📁 Set base PDF path", variant="primary", id="set-pdf-btn")
            yield Button("📈 Snowball graph", variant="primary", id="graph-btn")
            yield Button("📊 Statistics", variant="primary", id="stats-btn")
        table = DataTable(id="ref-table", cursor_type="row")
        yield table
        yield Label(" Welcome back, Mac. 🔥 | Status: locked and loaded | Type `?` to arm your command reference | Ready to rock? Let's roll. 🤘")

    def on_mount(self) -> None:
        table = self.query_one("#ref-table", DataTable)
        table.add_columns(
            "ID",
            "Alias",
            "Status",
            "Priority",
            "Year",
            "Title",
            "Tags",
        )
        base = self.app.store.get_setting("pdf_base_path")
        if base:
            self.query_one("#pdf-path-input", Input).value = base
        self.refresh_table()

    def refresh_table(self) -> None:
        search = self.query_one("#search-input", Input).value.strip()
        status_widget = self.query_one("#status-filter", Select)
        sw = status_widget.value
        status_filter = sw if isinstance(sw, str) and sw != "all" else ""
        self.refs = self.app.store.list_all(search=search, status_filter=status_filter)
        table = self.query_one("#ref-table", DataTable)
        table.clear()
        for ref in self.refs:
            status_emoji = RefStore.STATUS_EMOJI.get(ref.status, "")
            table.add_row(
                str(ref.id),
                ref.alias,
                status_emoji,
                str(ref.priority),
                str(ref.year or ""),
                ref.title,
                ref.tags,
            )

    def action_new(self) -> None:
        self.app.push_screen(DetailScreen())

    def get_selected_ref(self) -> Optional[Reference]:
        table = self.query_one("#ref-table", DataTable)
        if table.cursor_row is None:
            return None
        try:
            ref_id = int(table.get_row_at(table.cursor_row)[0])
            return self.app.store.get(ref_id)
        except Exception:
            return None

    def action_edit(self) -> None:
        ref = self.get_selected_ref()
        if ref:
            self.app.push_screen(DetailScreen(ref))
        else:
            self.app.notify("Please select an entry.", severity="warning")

    def action_delete(self) -> None:
        ref = self.get_selected_ref()
        if not ref:
            self.app.notify("Please select an entry to delete.", severity="warning")
            return

        def on_confirm(confirmed: bool) -> None:
            if confirmed:
                self.app.store.delete(ref.id)
                self.app.notify(f"Reference #{ref.id} has been deleted.")
                self.refresh_table()

        self.app.push_screen(ConfirmScreen(f"Delete entry #{ref.id}?\n{ref.title}"), on_confirm)

    def action_open_pdf(self) -> None:
        ref = self.get_selected_ref()
        if not ref:
            self.app.notify("Please select a reference with a PDF path.", severity="warning")
            return
        if not ref.pdf_path:
            self.app.notify("No PDF path set for this reference.", severity="error")
            return
        base = Path(self.app.store.get_setting("pdf_base_path") or ".").expanduser()
        path = base / ref.pdf_path if not Path(ref.pdf_path).is_absolute() else Path(ref.pdf_path).expanduser()
        if not path.exists():
            self.app.notify(f"PDF not found: {path}", severity="error")
            return
        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif os.uname().sysname == "Darwin":
                subprocess.run(["open", str(path)], check=True)
            else:
                subprocess.run(["xdg-open", str(path)], check=True)
            self.app.notify(f"PDF opened: {path.name}")
        except Exception as e:
            self.app.notify(f"Error opening PDF: {e}", severity="error")

    def action_set_status(self) -> None:
        ref = self.get_selected_ref()
        if not ref:
            self.app.notify("Select an entry first.", severity="warning")
            return

        statuses = ["unread", "reading", "read", "flagged"]
        next_status = statuses[(statuses.index(ref.status) + 1) % len(statuses)]
        ref.status = next_status
        self.app.store.save(ref)
        self.app.notify(f"Status updated to {RefStore.STATUS_EMOJI.get(next_status, next_status)} {next_status}")
        self.refresh_table()

    def action_refresh(self) -> None:
        self.refresh_table()

    def action_help(self) -> None:
        self.app.push_screen(HelpScreen())

    def action_graph(self) -> None:
        self.app.push_screen(CitationGraphScreen())

    def action_stats(self) -> None:
        self.app.push_screen(StatsScreen())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "set-pdf-btn":
            input_widget = self.query_one("#pdf-path-input", Input)
            new_base = input_widget.value.strip()
            self.app.store.set_setting("pdf_base_path", new_base)
            self.app.notify(f"Global PDF base path set to: {new_base or '(empty)'}")
        elif event.button.id == "graph-btn":
            self.action_graph()
        elif event.button.id == "stats-btn":
            self.action_stats()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search-input":
            self.refresh_table()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "status-filter":
            self.refresh_table()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        ref = self.get_selected_ref()
        if ref:
            self.app.push_screen(DetailScreen(ref))


class CitationGraphScreen(ModalScreen):
    CSS = """
    CitationGraphScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        max-height: 98;
        border: thick #c8a856;
        padding: 1 2;
        background: $surface;
    }
    #graph-content {
        height: 1fr;
        background: $surface;
    }
    #button-row {
        height: auto;
        margin: 1 0 0 0;
        content-align: center middle;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
    ]

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label("Snowball Graph", classes="dialog-title")
            with VerticalScroll(id="graph-content"):
                yield Static("", id="graph-text", markup=True)
            with Horizontal(id="button-row"):
                yield Button("🔙 Back (esc)", variant="default", id="back")

    def on_mount(self) -> None:
        graph = self._build_graph()
        self.query_one("#graph-text", Static).update(graph)

    def _alias_color(self, alias: str, color_map: dict[str, str]) -> str:
        """Return a bright, high-contrast hex color for this alias."""
        return color_map.get(alias, "#f0ece4")

    def _build_graph(self) -> str:
        refs = {r.id: r for r in self.app.store.get_all_refs()}
        edges_list = self.app.store.get_all_citations()

        if not refs:
            return "The workshop is empty. No papers in the archives yet."

        outgoing: dict[int, list[int]] = {rid: [] for rid in refs}
        incoming: dict[int, list[int]] = {rid: [] for rid in refs}
        for from_id, to_id in edges_list:
            outgoing[from_id].append(to_id)
            incoming[to_id].append(from_id)

        if not edges_list:
            return "No citations detected. Papers exist but remain unlinked."

        # Build evenly-spaced color map so aliases are maximally distinct
        all_aliases = sorted({r.alias for r in refs.values() if r.alias})
        n = len(all_aliases)
        color_map: dict[str, str] = {}
        for i, alias in enumerate(all_aliases):
            hue = i / n if n > 0 else 0
            r, g, b = colorsys.hls_to_rgb(hue, 0.65, 0.90)
            color_map[alias] = f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"

        def ca(alias: str) -> str:
            if not alias:
                return "(no alias)"
            c = self._alias_color(alias, color_map)
            return f"[{c}]{alias}[/]"

        visited: set[int] = set()
        lines: list[str] = []

        def render_children(paper_id: int, continuations: list[str]) -> None:
            """Recursively render children of paper_id with the given tree continuations."""
            children: list[tuple[int, str]] = []
            for rid in outgoing[paper_id]:
                if rid not in visited:
                    children.append((rid, "->"))
            for rid in incoming[paper_id]:
                if rid not in visited:
                    children.append((rid, "<-"))

            children.sort(key=lambda x: refs[x[0]].alias or "")
            prefix = "".join(continuations)

            for i, (child_id, direction) in enumerate(children):
                is_last = i == len(children) - 1
                branch = "'" if is_last else "|"

                child_ref = refs[child_id]
                lines.append(f"{prefix}{branch}{direction} {ca(child_ref.alias)}")
                visited.add(child_id)

                next_cont = continuations + [("    " if is_last else "|   ")]
                render_children(child_id, next_cont)

        # True roots: papers nobody cites
        roots = sorted(
            [rid for rid in refs if not incoming[rid]],
            key=lambda rid: refs[rid].alias or "",
        )

        for root in roots:
            if root not in visited:
                visited.add(root)
                ref = refs[root]
                lines.append(ca(ref.alias))
                render_children(root, [])
                if any(rid not in visited for rid in refs):
                    lines.append("")

        # Remaining unvisited papers (mutual / cyclic clusters)
        while True:
            remaining = sorted(
                [rid for rid in refs if rid not in visited],
                key=lambda rid: refs[rid].alias or "",
            )
            if not remaining:
                break
            lines.append("::: mutual / cyclic cluster :::")
            visited.add(remaining[0])
            ref = refs[remaining[0]]
            lines.append(ca(ref.alias))
            render_children(remaining[0], [])
            if any(rid not in visited for rid in refs):
                lines.append("")

        # Remove trailing blank lines
        while lines and not lines[-1]:
            lines.pop()

        return "\n".join(lines)

    def action_cancel(self) -> None:
        self.dismiss()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "back":
            self.dismiss()


class StatsScreen(ModalScreen):
    CSS = """
    StatsScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: auto;
        max-height: 98;
        border: thick #c8a856;
        padding: 1 2;
        background: $surface;
    }
    #stats-content {
        height: 1fr;
        background: $surface;
    }
    #button-row {
        height: auto;
        margin: 1 0 0 0;
        content-align: center middle;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Close"),
    ]

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label("Statistics", classes="dialog-title")
            with VerticalScroll(id="stats-content"):
                yield Static("", id="stats-text", markup=True)
            with Horizontal(id="button-row"):
                yield Button("🔙 Back (esc)", variant="default", id="back")

    def on_mount(self) -> None:
        stats = self._build_stats()
        self.query_one("#stats-text", Static).update(stats)

    def _build_stats(self) -> str:
        s = self.app.store.get_statistics()
        lines: list[str] = []
        lines.append(f"[b]Total papers:[/b] {s['total']}")
        lines.append("")

        lines.append("[b]Status counts:[/b]")
        for status, emoji in RefStore.STATUS_EMOJI.items():
            count = s["status_counts"].get(status, 0)
            lines.append(f"  {emoji} {status}: {count}")
        lines.append("")

        lines.append("[b]Priority:[/b]")
        lines.append(f"  Max: {s['max_priority']}")
        lines.append(f"  Avg: {round(s['avg_priority'], 1)}")
        lines.append(f"  Min: {s['min_priority']}")
        lines.append("")

        lines.append("[b]Publication years:[/b]")
        if s["year_counts"]:
            for year in sorted(s["year_counts"].keys()):
                count = s["year_counts"][year]
                bars = "#" * count
                lines.append(f"  {year}: {count:>2} {bars}")
        else:
            lines.append("  (no years recorded)")
        lines.append("")

        lines.append("[b]Tag counts:[/b]")
        if s["tag_counts"]:
            for tag in sorted(s["tag_counts"].keys(), key=lambda t: (-s["tag_counts"][t], t)):
                lines.append(f"  {tag}: {s['tag_counts'][tag]}")
        else:
            lines.append("  (no tags recorded)")

        return "\n".join(lines)

    def action_cancel(self) -> None:
        self.dismiss()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "back":
            self.dismiss()


class HelpScreen(Screen):
    CSS = """
    HelpScreen {
        align: center middle;
    }
    #dialog {
        width: 125;
        height: 95;
        border: thick #c8a856;
        padding: 1 2;
    }
    #help-title {
        text-align: center;
        text-style: bold;
        height: 3;
        content-align: center middle;
        color: #cc3333;
    }
    #help-content {
        height: 1fr;
    }
    #help-footer {
        height: 3;
        content-align: center middle;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Back to Lab"),
        Binding("q", "cancel", "Back to Lab"),
    ]

    HELP_MARKDOWN = """
# Angus: Command Reference

**Welcome to the lab, Mac.**

> "If you don't have the right equipment for the job, you just have to make it yourself." 📎

When the Phoenix Foundation sends you into the field, you can't carry a mainframe in your backpack. You need tools that work anywhere--no network, no cloud, no fuss. Angus is a PhD research navigator that runs right here in your terminal, built from nothing but Python and SQLite. It's the kind of improvised solution that gets the job done when the stakes are high and the resources are low.

---

## Home Screen Navigation & Actions

| Key | Action | Description |
|-----|--------|-------------|
| `up` / `down` | Navigate | Move through the references |
| `enter` / `e` | View / edit | View / edit the selected reference |
| `n` | New | Add a new reference to the database |
| `d` | Delete | Delete the selected reference |
| `o` | Open PDF | Open the associated PDF in your default viewer |
| `s` | Cycle status | 📕 Unread -> 📖 Reading -> ✅ Read -> 🚩 Flagged |
| `r` | Refresh | Reload the database |
| `g` | Snowball graph | Show the full ASCII snowball graph |
| `t` | Statistics | Show paper statistics |
| `ctrl+q` | Exit | Quit Angus |
| `?` | Help | Show this help screen |

---

## View / Edit Screen Shortcuts

| Key | Action |
|-----|--------|
| `tab` | Move between fields |
| `ctrl+s` | Save the reference |
| `ctrl+o` | Open the PDF (if path is set) |
| `ctrl+l` | Manage citations for this reference |
| `esc` | Cancel and return to the home screen |

---

## Database Reference

- **ID:** auto-generated unique paper identifier;
- **Alias:** auto-generated human-readable unique paper identifier;
- **Title:** paper title;
- **Authors:** comma-separated list of paper authors;
- **Year:** publication year;
- **Venue:** journal / conference / workshop / etc.;
- **DOI:** Digital Object Identifier;
- **URL:** link to the paper online;
- **PDF Path:** local file path to the PDF. Press `o` to open it directly in your system's default PDF reader;
- **Notes:** free-form text for snowballing thoughts;
- **Tags:** comma-separated tags for filtering--e.g. security, energy, review, etc.;
- **Status:** 📕 Unread / 📖 Reading / ✅ Read / 🚩 Flagged;
- **Priority:** numeric priority--higher = more important--, sorts to top.

---

## Phoenix Foundation Tips

- **Keep it local.** Store your PDFs in a dedicated folder and point the global PDF path to them. When you're deep undercover, the last thing you need is a network connection to access your research;
- **Tag aggressively.** Use tags to cluster related topics--it beats sorting through a hundred files by hand;
- **Notes are gold.** Track why you picked the paper, what it's about, how any experiments were developed and what were their results, etc. Future you will thank you;
- **Prioritize.** Set high priority on seminal papers so they always stay at the top of your list;
- **Filter by status.** The dropdown lets you focus on one archive at a time--see only what you're currently working on;
- **Database is just SQLite.** You can query `angus.db` directly with any SQLite tool, back it up, or version it with Git.

---

##  Install & Launch

### Disclaimer

Angus was developed using AI and tested exclusively on my Arch Linux box using the Xfce Terminal. It may or may not work on other distros or terminal emulators. I haven't checked, and I don't plan to.

No support will be provided for other platforms. Use at your own risk. If you run into issues, you're welcome to fix them yourself (or do yourself a favor and switch to Arch Linux + Xfce 💙🐁).

### xclip

Make sure `xclip` is installed so copying and pasting in the Notes field works with your system clipboard:

```bash
# Arch Linux
sudo pacman -S xclip
```

### Run Angus

```bash
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt
python3 angus.py
```

That's it. Pure Python, a local database, and your terminal. Just the essentials, rigged together to work.

---

> "Only a fool is sure of anything, a wise man keeps on guessing." 📎
"""

    def compose(self) -> ComposeResult:
        with Container(id="dialog"):
            yield Label("ANGUS: COMMAND REFERENCE", id="help-title")
            with VerticalScroll(id="help-content"):
                yield Markdown(self.HELP_MARKDOWN)
            with Horizontal(id="help-footer"):
                yield Button("✅ Acknowledged (esc / q)", variant="primary", id="ok")

    def action_cancel(self) -> None:
        self.app.pop_screen()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.app.pop_screen()


# ===============================================================================
# APP
# ===============================================================================

class AngusApp(App):
    CSS = """
    $primary: #cc3333;
    $primary-darken-1: #991f1f;
    $primary-darken-2: #661414;
    $surface: #111111;
    $surface-darken-1: #0a0a0a;
    $background: #050505;
    $text: #c8a856;
    $text-muted: #5c5038;

    Screen {
        background: $background;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    DataTable {
        height: 1fr;
        background: $surface;
        border: solid #5c5038;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    DataTable > .datatable--cursor {
        background: $primary;
        color: #f0ece4;
        text-style: bold;
    }
    DataTable > .datatable--header {
        background: $surface-darken-1;
        color: $text;
        text-style: bold;
    }
    Button {
        margin: 0 1;
        border: solid #5c5038;
        background: $surface-darken-1;
        color: $text;
    }
    Button:focus {
        background: $primary;
        color: #f0ece4;
        text-style: bold;
        border: solid #ff6666;
    }
    .dialog-title {
        text-align: center;
        text-style: bold;
        height: 2;
        color: $primary;
    }
    Input {
        background: $surface;
        color: $text;
        border: solid #5c5038;
    }
    TextArea {
        background: $surface;
        color: $text;
        border: solid #5c5038;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    Select {
        background: $surface;
        color: $text;
    }
    Select > SelectCurrent {
        background: $surface-darken-1;
        color: $text;
        border: solid #5c5038;
    }
    Select > SelectOverlay {
        background: $surface-darken-1;
        color: $text;
        border: solid #cc3333;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    ListView {
        background: $surface;
        border: solid #5c5038;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    ListItem {
        color: $text;
    }
    ListItem:hover {
        background: $primary-darken-2;
        color: #f0ece4;
    }
    Checkbox {
        color: $text;
    }
    Markdown {
        color: $text;
    }
    MarkdownH1, MarkdownH2, MarkdownH3, MarkdownH4, MarkdownH5, MarkdownH6 {
        color: $primary;
    }
    MarkdownBullet {
        color: $primary;
    }
    MarkdownHorizontalRule {
        border-bottom: solid $primary;
    }
    Footer {
        background: $surface;
        color: $text-muted;
        border-top: solid #5c5038;
    }
    Header {
        background: $surface;
        color: $text;
        border-bottom: solid #cc3333;
    }
    VerticalScroll {
        background: $surface;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    OptionList {
        background: $surface;
        color: $text;
        scrollbar-color: $primary;
        scrollbar-color-hover: #ff6666;
        scrollbar-color-active: $primary-darken-1;
        scrollbar-background: $surface;
        scrollbar-background-hover: $surface;
        scrollbar-background-active: $surface;
    }
    OptionList > .option-list--option-highlighted {
        background: $primary-darken-2;
        color: #f0ece4;
    }
    """

    SCREENS = {"main": MainScreen}

    def __init__(self) -> None:
        self.store = RefStore()
        super().__init__()

    def on_mount(self) -> None:
        self.push_screen("main")

    def action_quit(self) -> None:
        self.exit()

    def action_help_quit(self) -> None:
        """Override the default ctrl+c handler to show ctrl+q instead of q."""
        for key, active_binding in self.active_bindings.items():
            if active_binding.binding.action in ("quit", "app.quit"):
                display_key = "ctrl+q" if key.lower() == "q" else key
                self.notify(
                    f"Press [b]{display_key}[/b] to quit the app", title="Do you want to quit?"
                )
                return


# ===============================================================================
# MAIN
# ===============================================================================

if __name__ == "__main__":
    init_db()
    app = AngusApp()
    app.run()
