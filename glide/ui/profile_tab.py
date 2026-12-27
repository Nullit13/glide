"""Settings > Profile."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from glide import profile


class ProfileTab(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("form")
        self.name = QLineEdit()
        self.age = QLineEdit()
        self.about = QPlainTextEdit()
        self.about.setPlaceholderText("Anything Glide should know: your work, city, languages, what you like.")
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Age", self.age)
        self.status = QLabel()
        self.status.setProperty("dim", True)
        self.status.setWordWrap(True)
        button = QPushButton("Save profile")
        button.setProperty("role", "primary")
        button.clicked.connect(lambda _=False: self.save())
        bottom = QHBoxLayout()
        bottom.addWidget(button)
        bottom.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("About you"))
        layout.addWidget(self.about, 1)
        layout.addWidget(self.status)
        layout.addLayout(bottom)
        self.refresh()

    def refresh(self) -> None:
        values = profile.load()
        self.name.setText(values["name"])
        self.age.setText(values["age"])
        self.about.setPlainText(values["about"])
        self.status.setText("This is sent to Gemini with each session. Leave out passwords and private numbers.")

    def save(self) -> None:
        try:
            profile.save({"name": self.name.text().strip(), "age": self.age.text().strip(), "about": self.about.toPlainText().strip()})
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
            return
        self.status.setText("Saved. It applies when you start the next session.")
