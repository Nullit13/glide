"""Settings > Telegram: connect a bot and pair a phone with it."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from glide.remote import store


class TelegramTab(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.bridge = None
        intro = QLabel(
            "Send tasks to this computer from your phone.\n\n"
            "1. In Telegram, open @BotFather, send /newbot and copy the token it gives you.\n"
            "2. Paste the token below, tick the first box and press Save.\n"
            "3. Open your new bot on the phone and send the pairing line shown here.\n\n"
            "Glide must be running and the laptop awake and unlocked."
        )
        intro.setWordWrap(True)
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText("Bot token")
        self.enabled = QCheckBox("Let my phone control this computer")
        self.ask_first = QCheckBox("Ask on the phone before risky actions, even if approvals are off")
        self.pairing = QLabel()
        self.pairing.setWordWrap(True)
        self.status = QLabel()
        self.status.setProperty("dim", True)
        self.status.setWordWrap(True)
        save = QPushButton("Save")
        save.setProperty("role", "primary")
        save.clicked.connect(lambda _=False: self.save())
        self.unpair = QPushButton("Unpair phone")
        self.unpair.clicked.connect(lambda _=False: self.forget())
        buttons = QHBoxLayout()
        buttons.addWidget(save)
        buttons.addWidget(self.unpair)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        for widget in (intro, self.token, self.enabled, self.ask_first, self.pairing, self.status):
            layout.addWidget(widget)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._show_state)
        self.refresh()

    def connect_bridge(self, bridge) -> None:
        self.bridge = bridge
        self.timer.start(1000)
        self._show_state()

    def refresh(self) -> None:
        data = store.load()
        self.token.setText(data["token"])
        self.enabled.setChecked(data["enabled"])
        self.ask_first.setChecked(data["ask_first"])
        self._show_state()

    def save(self) -> None:
        data = store.load()
        token = self.token.text().strip()
        if token != data["token"]:
            data.update(owner_id=0, owner_name="")  # a different bot needs pairing again
        data.update(token=token, enabled=self.enabled.isChecked(), ask_first=self.ask_first.isChecked())
        try:
            store.save(data)
        except OSError as exc:
            self.status.setText(f"Could not save: {exc}")
            return
        if self.bridge is not None:
            self.bridge.restart()
        self._show_state()

    def forget(self) -> None:
        if self.bridge is not None:
            self.bridge.unpair()
        self._show_state()

    def _show_state(self) -> None:
        bridge = self.bridge
        if bridge is None:
            return
        data = store.load()
        self.unpair.setEnabled(bool(data["owner_id"]))
        self.status.setText(bridge.status)
        if data["owner_id"]:
            self.pairing.setText(f"Paired with {data['owner_name']}.")
        elif data["enabled"] and data["token"]:
            self.pairing.setText(f"Send this to your bot:  /pair {bridge.code}")
        else:
            self.pairing.setText("")
