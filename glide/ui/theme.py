from __future__ import annotations

from PySide6.QtGui import QColor

SURFACE = QColor("#151617")
SURFACE_RAISED = QColor("#26272a")
LINE = QColor("#3b3c3f")
TEXT = QColor("#f1eee9")
ACCENT = QColor("#f4552d")
AMBER = QColor("#e9b53f")
DANGER = QColor("#e5484d")

LIST_STYLE = (
    "QListWidget { background: #1f2022; border: 1px solid #3b3c3f; border-radius: 6px; padding: 4px; color: #ecebe8; }"
    "QListWidget::item { padding: 3px 6px; border-radius: 4px; }"
    "QListWidget::item:selected { background: #35363a; color: #ffffff; }"
)

LOG_COLORS = {
    "info": "#c3c0ba",
    "action": "#f79a7f",
    "warn": "#e9b53f",
    "error": "#f07a7e",
    "answer": "#f1eee9",
    "command": "#9fd39a",
    "metric": "#77746f",
    "heard": "#e9b53f",
    "said": "#c3c0ba",
}


def with_alpha(color: QColor, alpha: float) -> QColor:
    result = QColor(color)
    result.setAlpha(int(max(0, min(255, alpha))))
    return result


def stylesheet() -> str:
    return """
QWidget { color: #f1eee9; font-family: "Segoe UI", "SF Pro Text", "Inter", "Helvetica Neue", Arial, sans-serif; font-size: 13px; }
QWidget#window, QMessageBox, QScrollArea, QWidget#form { background: #151617; }
QScrollArea { border: none; }
QToolTip { background: #26272a; color: #f1eee9; border: 1px solid #3b3c3f; padding: 4px 7px; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #1f2022; border: 1px solid #3b3c3f; border-radius: 6px; padding: 0 8px; min-height: 28px; selection-background-color: #f4552d; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #f4552d; }
QComboBox QAbstractItemView { background: #1f2022; border: 1px solid #3b3c3f; selection-background-color: #3b3c3f; outline: none; }
QPushButton { background: #26272a; border: 1px solid #3b3c3f; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover { background: #303134; }
QPushButton[role="primary"] { background: #f4552d; border-color: #f4552d; color: #ffffff; font-weight: 600; }
QPushButton[role="primary"]:hover { background: #ff6a45; }
QCheckBox { spacing: 8px; min-height: 24px; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #5a5b5f; background: #1f2022; }
QCheckBox::indicator:checked { background: #f4552d; border-color: #f4552d; }
QLabel[heading="true"] { font-weight: 600; color: #e9b53f; padding-top: 10px; }
QLabel[dim="true"] { color: #8d8a85; font-size: 12px; }
QPlainTextEdit { background: #101112; border: 1px solid #2c2d30; border-radius: 8px; padding: 6px; font-family: "Cascadia Mono", "SF Mono", Consolas, Menlo, monospace; font-size: 12px; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: transparent; color: #8d8a85; padding: 7px 14px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #f1eee9; border-bottom-color: #f4552d; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3b3c3f; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1f2022; border: 1px solid #3b3c3f; padding: 5px; }
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: #303134; }
QMenu::item:disabled { color: #66635f; }
"""
