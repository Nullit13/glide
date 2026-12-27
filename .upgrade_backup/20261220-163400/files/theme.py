from __future__ import annotations

from PySide6.QtGui import QColor

from models import AgentState

STATE_COLORS = {
    AgentState.IDLE: QColor(138, 180, 255),
    AgentState.PAUSED: QColor(124, 130, 146),
    AgentState.WATCHING: QColor(61, 219, 192),
    AgentState.THINKING: QColor(181, 140, 255),
    AgentState.ACTING: QColor(255, 122, 89),
    AgentState.RUNNING: QColor(124, 214, 120),
    AgentState.LISTENING: QColor(80, 200, 255),
    AgentState.AWAITING: QColor(255, 200, 87),
    AgentState.ERROR: QColor(255, 77, 109),
}

STATUS_TEXT = {
    AgentState.IDLE: "Ready",
    AgentState.PAUSED: "Screen view off",
    AgentState.WATCHING: "Watching screen",
    AgentState.THINKING: "Thinking",
    AgentState.ACTING: "Acting",
    AgentState.RUNNING: "Running command",
    AgentState.LISTENING: "Listening",
    AgentState.AWAITING: "Needs approval",
    AgentState.ERROR: "Something went wrong",
}

BAR_TOP = QColor(27, 29, 38, 244)
BAR_BOTTOM = QColor(14, 15, 20, 248)
TEXT = QColor(235, 238, 245)
TEXT_DIM = QColor(150, 157, 172)
VIEW_ON = QColor(61, 219, 192)
VIEW_OFF = QColor(124, 130, 146)
DANGER = QColor(255, 77, 109)

LOG_COLORS = {
    "info": "#B6BCCB",
    "action": "#FFB08F",
    "warn": "#FFC857",
    "error": "#FF6B86",
    "answer": "#9CF0DD",
    "user": "#8AB4FF",
    "command": "#A6E3A1",
    "metric": "#5F6882",
}


def with_alpha(color: QColor, alpha: float) -> QColor:
    result = QColor(color)
    result.setAlpha(int(max(0, min(255, alpha))))
    return result


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def stylesheet() -> str:
    return """
QWidget {
    color: #E8EBF3;
    font-family: "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Inter", "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
}
QToolTip {
    background: #1B1E27;
    color: #E8EBF3;
    border: 1px solid #2E3340;
    padding: 5px 8px;
}
QLineEdit {
    background: rgba(255, 255, 255, 18);
    border: 1px solid rgba(255, 255, 255, 20);
    border-radius: 10px;
    padding: 0 10px;
    min-height: 30px;
    selection-background-color: #4C6FFF;
}
QLineEdit:focus {
    border: 1px solid rgba(138, 180, 255, 165);
    background: rgba(255, 255, 255, 26);
}
QLineEdit:disabled {
    color: #6C7385;
    background: rgba(255, 255, 255, 10);
}
QLineEdit#prompt {
    border-radius: 17px;
    padding: 0 16px;
    min-height: 32px;
}
QPlainTextEdit {
    background: rgba(0, 0, 0, 70);
    border: 1px solid rgba(255, 255, 255, 16);
    border-radius: 12px;
    padding: 8px;
    font-family: "Cascadia Mono", "SF Mono", "Consolas", "Menlo", monospace;
    font-size: 12px;
}
QPushButton {
    background: rgba(255, 255, 255, 24);
    border: none;
    border-radius: 10px;
    padding: 7px 16px;
}
QPushButton:hover { background: rgba(255, 255, 255, 40); }
QPushButton:pressed { background: rgba(255, 255, 255, 56); }
QPushButton[role="primary"] { background: #4C6FFF; color: white; }
QPushButton[role="primary"]:hover { background: #6784FF; }
QPushButton[role="danger"] { background: rgba(255, 77, 109, 210); color: white; }
QPushButton[role="danger"]:hover { background: rgba(255, 102, 130, 235); }
QPushButton[tab="true"] {
    background: transparent;
    color: #9AA1B4;
    padding: 5px 12px;
    border-radius: 9px;
}
QPushButton[tab="true"]:hover { background: rgba(255, 255, 255, 18); }
QPushButton[tab="true"]:checked { background: rgba(255, 255, 255, 30); color: #F2F4FA; }
QLabel[dim="true"] { color: #8C93A7; font-size: 12px; }
QLabel[title="true"] { font-weight: 600; font-size: 13px; }
QLabel[mono="true"] { font-family: "Cascadia Mono", "SF Mono", "Consolas", "Menlo", monospace; font-size: 12px; }
QFrame#confirm {
    background: rgba(255, 200, 87, 26);
    border: 1px solid rgba(255, 200, 87, 110);
    border-radius: 12px;
}
QComboBox, QSpinBox {
    background: rgba(255, 255, 255, 18);
    border: 1px solid rgba(255, 255, 255, 20);
    border-radius: 10px;
    padding: 4px 10px;
    min-height: 24px;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #1B1E27;
    border: 1px solid #2E3340;
    selection-background-color: #3A4262;
    outline: none;
}
QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 60);
    background: rgba(255, 255, 255, 14);
}
QCheckBox::indicator:checked { background: #4C6FFF; border: 1px solid #6784FF; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(255, 255, 255, 50); border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QMenu {
    background: #1B1E27;
    border: 1px solid #2E3340;
    border-radius: 8px;
    padding: 6px;
}
QMenu::item { padding: 7px 18px; border-radius: 6px; }
QMenu::item:selected { background: #2C3350; }
QMenu::item:disabled { color: #5E6579; }
QMessageBox, QDialog { background: #171A22; }
"""
