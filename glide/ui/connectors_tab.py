"""Settings > Connectors: turn things on and describe how to control them."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from glide.connectors import store
from glide.connectors.templates import TEMPLATES
from glide.ui.theme import LIST_STYLE

SECRET_WORDS = ("password", "token", "secret", "key")


class ConnectorsTab(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("form")
        self.current = ""
        self.items: dict[str, dict] = {}
        self.fields: dict[str, QLineEdit] = {}

        self.template = QComboBox()
        self.template.addItems(list(TEMPLATES))
        add = QPushButton("Add")
        add.clicked.connect(lambda _=False: self.add())
        top = QHBoxLayout()
        top.addWidget(self.template, 1)
        top.addWidget(add)

        self.list = QListWidget()
        self.list.setMaximumHeight(110)
        self.list.setStyleSheet(LIST_STYLE)
        self.list.currentItemChanged.connect(lambda item, _: self._show(item.data(Qt.UserRole) if item else ""))

        self.editor = QWidget()
        inner = QVBoxLayout(self.editor)
        inner.setContentsMargins(0, 0, 0, 0)
        self.enabled = QCheckBox("Enabled")
        self.name = QLineEdit()
        self.values = QFormLayout()
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("How should Glide control this? Write it in your own words.")
        self.actions_label = QLabel("Ready-made actions (advanced, JSON)")
        self.actions = QPlainTextEdit()
        inner.addWidget(self.enabled)
        inner.addWidget(self.name)
        inner.addLayout(self.values)
        inner.addWidget(QLabel("Instructions"))
        inner.addWidget(self.notes, 1)
        inner.addWidget(self.actions_label)
        inner.addWidget(self.actions, 1)

        self.status = QLabel()
        self.status.setProperty("dim", True)
        self.status.setWordWrap(True)
        bottom = QHBoxLayout()
        for text, slot, role in (("Save connector", self.save, "primary"), ("Delete", self.delete, ""), ("Open folder", self.open_folder, "")):
            button = QPushButton(text)
            button.setProperty("role", role)
            button.clicked.connect(lambda _=False, action=slot: action())
            bottom.addWidget(button)
        bottom.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.list)
        layout.addWidget(self.editor, 1)
        layout.addWidget(self.status)
        layout.addLayout(bottom)
        self.refresh()

    def refresh(self, select: str = "") -> None:
        self.items, problems = store.load_all()
        select = select or self.current
        self.list.blockSignals(True)
        self.list.clear()
        for key, data in self.items.items():
            item = QListWidgetItem(f"{data['name']}   {'on' if data['enabled'] else 'off'}")
            item.setData(Qt.UserRole, key)
            self.list.addItem(item)
            if key == select:
                self.list.setCurrentItem(item)
        if self.list.count() and self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        item = self.list.currentItem()
        self._show(item.data(Qt.UserRole) if item else "")
        self.status.setText("\n".join(problems) or "Changes apply when you start the next session.")

    def _show(self, key: str) -> None:
        self.current = key
        data = self.items.get(key)
        self.editor.setEnabled(data is not None)
        data = data or store.normalize({"name": ""})
        custom = data["type"] == "custom"
        self.enabled.setChecked(data["enabled"])
        self.name.setText(data["name"])
        self.notes.setPlainText(data["instructions"])
        self.notes.setReadOnly(not custom)
        self.actions.setPlainText(json.dumps(data["actions"], indent=2, ensure_ascii=False) if data["actions"] else "")
        self.actions.setVisible(custom)
        self.actions_label.setVisible(custom)
        while self.values.rowCount():
            self.values.removeRow(0)
        self.fields = {}
        for name, value in data["settings"].items():
            field = QLineEdit(value)
            if any(word in name.lower() for word in SECRET_WORDS):
                field.setEchoMode(QLineEdit.Password)
            self.fields[name] = field
            self.values.addRow(name.replace("_", " "), field)

    def add(self) -> None:
        try:
            key = store.create(self.template.currentText())
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
            return
        self.refresh(key)
        self.status.setText("Fill it in, tick Enabled, then press Save connector.")

    def save(self) -> None:
        data = self.items.get(self.current)
        if data is None:
            return
        try:
            text = self.actions.toPlainText().strip()
            actions = json.loads(text) if text else {}
            if not isinstance(actions, dict) or not all(isinstance(a, dict) for a in actions.values()):
                raise ValueError("actions must be an object of objects")
            store.save(self.current, {
                **data, "enabled": self.enabled.isChecked(), "name": self.name.text(),
                "instructions": self.notes.toPlainText(), "actions": actions,
                "settings": {name: field.text() for name, field in self.fields.items()},
            })
        except (OSError, ValueError) as exc:
            self.status.setText(f"Not saved: {exc}")
            return
        self.refresh(self.current)
        self.status.setText("Saved. It applies when you start the next session.")

    def delete(self) -> None:
        if self.current:
            store.delete(self.current)
            self.current = ""
            self.refresh()

    def open_folder(self) -> None:
        store.folder().mkdir(parents=True, exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(store.folder()))):
            self.status.setText(f"The folder is {store.folder()}")
