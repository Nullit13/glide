"""Settings > Briefs: write what each brief should do."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from glide import briefs
from glide.ui.theme import LIST_STYLE


class BriefsTab(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("form")
        self.items: list[dict] = []
        self.list = QListWidget()
        self.list.setMaximumHeight(130)
        self.list.setStyleSheet(LIST_STYLE)
        self.list.currentRowChanged.connect(self._show)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name, for example Morning brief")
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText("What should happen? For example: show my calendar, check the last 5 emails, and give me the price of NVDA and AAPL.")
        self.status = QLabel()
        self.status.setProperty("dim", True)
        self.status.setWordWrap(True)

        buttons = QHBoxLayout()
        for text, slot, role in (("Save brief", self.save, "primary"), ("New", self.new, ""), ("Delete", self.delete, "")):
            button = QPushButton(text)
            button.setProperty("role", role)
            button.clicked.connect(lambda _=False, action=slot: action())
            buttons.addWidget(button)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(self.list)
        layout.addWidget(self.name)
        layout.addWidget(self.description, 1)
        layout.addWidget(self.status)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self, row: int = 0) -> None:
        self.items, problem = briefs.load()
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([item["name"] for item in self.items])
        self.list.setCurrentRow(min(row, len(self.items) - 1))
        self.list.blockSignals(False)
        self._show(self.list.currentRow())
        self.status.setText(problem or "Say the name during a session. Changes apply to the next session.")

    def _show(self, row: int) -> None:
        item = self.items[row] if 0 <= row < len(self.items) else {"name": "", "description": ""}
        self.name.setText(item["name"])
        self.description.setPlainText(item["description"])

    def new(self) -> None:
        self.list.setCurrentRow(-1)
        self._show(-1)
        self.name.setFocus()

    def save(self) -> None:
        name = self.name.text().strip()
        if not name or not self.description.toPlainText().strip():
            self.status.setText("Write a name and what it should do.")
            return
        row = self.list.currentRow()
        item = {"name": name, "description": self.description.toPlainText().strip()}
        if 0 <= row < len(self.items):
            self.items[row] = item
        else:
            row = len(self.items)
            self.items.append(item)
        self._write(row)

    def delete(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            del self.items[row]
            self._write(max(0, row - 1))

    def _write(self, row: int) -> None:
        try:
            briefs.save(self.items)
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
            return
        self.refresh(row)
