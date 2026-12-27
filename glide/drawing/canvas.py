from __future__ import annotations

import math
import threading
import time
from concurrent.futures import Future
from typing import Callable

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from glide.drawing import panel
from glide.drawing.model import COLORS, MAX_ITEMS, fade_factor, is_alive
from glide.drawing.shapes import OUTLINES
from glide.config import Settings
from glide.desktop.windows import exclude_from_capture, make_click_through
from glide.ui.theme import with_alpha
from glide.drawing.tictactoe import Game

HEADER = 46
PAD = 18
X_COLOR = QColor(255, 122, 89)
O_COLOR = QColor(61, 214, 255)
LINE_COLOR = QColor(138, 160, 255)


def ease_out(t: float) -> float:
    return 1.0 - (1.0 - max(0.0, min(1.0, t))) ** 3


class AnnotationLayer(QWidget):
    def __init__(self, canvas: "AnnotationCanvas") -> None:
        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._canvas = canvas

    def present(self, screen) -> None:
        geometry = screen.geometry()
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        if not self.isVisible():
            self.show()
            exclude_from_capture(self)
            make_click_through(self)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        now = time.monotonic()
        for item in self._canvas.snapshot():
            self._paint(painter, item, now, self.width(), self.height())

    def _paint(self, p: QPainter, item: dict, now: float, width: int, height: int) -> None:
        color = QColor(*COLORS.get(item["color"], COLORS["red"]))
        age = now - item["created"]
        progress = ease_out(age / 0.35)
        fade = fade_factor(item, now)
        scale = max(1.0, width / 1280.0)
        cx, cy = item["cx"] * width, item["cy"] * height
        kind = item["kind"]
        p.save()
        p.setOpacity(fade)
        if kind == "text":
            self._card(p, item, color, progress, width, height)
            p.restore()
            return
        if kind == "panel":
            self._panel(p, item, age, width, height)
            p.restore()
            return
        path = QPainterPath()
        anchor = cy
        if kind == "ellipse":
            path.addEllipse(QPointF(cx, cy), item["w"] * width / 2, item["h"] * height / 2)
            anchor = cy - item["h"] * height / 2
        elif kind == "rect":
            rect = QRectF(cx - item["w"] * width / 2, cy - item["h"] * height / 2, item["w"] * width, item["h"] * height)
            path.addRoundedRect(rect, 12 * scale, 12 * scale)
            anchor = rect.top()
        elif kind in OUTLINES:
            for line in OUTLINES[kind]:
                points = [QPointF(cx + x * item["w"] * width, cy + y * item["h"] * height) for x, y in line]
                path.moveTo(points[0])
                for point in points[1:]:
                    path.lineTo(point)
            anchor = cy - item["h"] * height / 2
        else:
            path.moveTo(cx, cy)
            path.lineTo(item["x2"] * width, item["y2"] * height)
        pulse = 1.0 + 0.1 * math.sin(age * 5.0) if progress >= 1.0 else 1.0
        self._stroke(p, path, color, item["thickness"] * scale * pulse, progress)
        if kind == "arrow" and progress > 0.85:
            self._arrow_head(p, cx, cy, item["x2"] * width, item["y2"] * height, color, item["thickness"] * scale)
        if item.get("label"):
            self._label(p, item["label"], cx, anchor, color, min(1.0, progress * 2.0), scale)
        p.restore()

    @staticmethod
    def _panel(p: QPainter, item: dict, age: float, width: int, height: int) -> None:
        units, ops = panel.layout(item)
        left, top, scale = panel.place(item, units, width, height)
        appear = ease_out(age / 0.4)
        base = p.opacity() * appear
        p.translate(left, top + (1.0 - appear) * 24)
        p.scale(scale, scale)
        p.setOpacity(base)
        card = QRectF(0, 0, panel.WIDTH, units)
        p.setPen(Qt.NoPen)
        for grow in (12, 8, 4):
            p.setBrush(QColor(0, 0, 0, 22))
            p.drawRoundedRect(card.adjusted(-grow, -grow + 4, grow, grow + 4), 20 + grow, 20 + grow)
        fill = QLinearGradient(card.topLeft(), card.bottomLeft())
        fill.setColorAt(0.0, QColor(31, 34, 46, 248))
        fill.setColorAt(1.0, QColor(17, 19, 26, 248))
        p.setBrush(fill)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawRoundedRect(card, 20, 20)
        for op in ops:
            y = op[2]
            # rows slide in one after another
            step = ease_out((age - 0.1 - y / 900.0) / 0.3)
            p.setOpacity(base * step)
            dx = (1.0 - step) * 18
            if op[0] == "box":
                _, x, y, w, h, radius, color, shade = op
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(*color, shade))
                p.drawRoundedRect(QRectF(x + dx, y, w, h), radius, radius)
            else:
                _, x, y, text, size, color, bold = op
                font = QFont()
                font.setPixelSize(size)
                font.setWeight(QFont.DemiBold if bold else QFont.Normal)
                p.setFont(font)
                p.setPen(QColor(*color))
                p.drawText(QRectF(x + dx, y, panel.WIDTH - x - 12, size * 1.5), Qt.AlignLeft | Qt.AlignTop, text)

    @staticmethod
    def _stroke(p: QPainter, path: QPainterPath, color: QColor, thickness: float, progress: float) -> None:
        length = max(1.0, path.length())
        p.setBrush(Qt.NoBrush)
        for width, alpha in ((thickness * 2.8, 28), (thickness * 1.7, 60), (thickness, 255)):
            pen = QPen(with_alpha(color, alpha), width)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            if progress < 1.0:
                pen.setDashPattern([max(0.001, progress * length / width), 100000.0 / width])
            p.setPen(pen)
            p.drawPath(path)

    @staticmethod
    def _arrow_head(p: QPainter, x1: float, y1: float, x2: float, y2: float, color: QColor, thickness: float) -> None:
        angle = math.atan2(y2 - y1, x2 - x1)
        head = thickness * 4 + 10
        points = QPolygonF(
            [
                QPointF(x2, y2),
                QPointF(x2 - head * math.cos(angle - 0.45), y2 - head * math.sin(angle - 0.45)),
                QPointF(x2 - head * math.cos(angle + 0.45), y2 - head * math.sin(angle + 0.45)),
            ]
        )
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(points)

    @staticmethod
    def _label(p: QPainter, text: str, x: float, y: float, color: QColor, opacity: float, scale: float) -> None:
        font = QFont()
        font.setPixelSize(int(14 * scale))
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        metrics = QFontMetricsF(font)
        width = metrics.horizontalAdvance(text) + 20 * scale
        height = metrics.height() + 10 * scale
        rect = QRectF(x - width / 2, y - height - 12 * scale, width, height)
        p.save()
        p.setOpacity(p.opacity() * opacity)
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(color, 240))
        p.drawRoundedRect(rect, height / 2, height / 2)
        p.setPen(QColor(18, 18, 24))
        p.drawText(rect, Qt.AlignCenter, text)
        p.restore()

    @staticmethod
    def _card(p: QPainter, item: dict, color: QColor, progress: float, width: int, height: int) -> None:
        scale = max(1.0, width / 1280.0)
        body_font = QFont()
        body_font.setPixelSize(int(17 * scale))
        title_font = QFont(body_font)
        title_font.setWeight(QFont.Bold)
        title_font.setPixelSize(int(19 * scale))
        card_w = max(160 * scale, item["w"] * width)
        inner = card_w - 40 * scale
        body = QFontMetricsF(body_font).boundingRect(QRectF(0, 0, inner, 10000), Qt.TextWordWrap, item["text"])
        title = item.get("title", "")
        title_h = QFontMetricsF(title_font).height() + 6 * scale if title else 0.0
        card_h = 22 * scale + title_h + body.height() + 22 * scale
        left = min(max(item["cx"] * width - card_w / 2, 12), max(12, width - card_w - 12))
        top = min(max(item["cy"] * height - card_h / 2, 12), max(12, height - card_h - 12))
        rect = QRectF(left, top, card_w, card_h)
        p.translate(rect.center())
        zoom = 0.92 + 0.08 * progress
        p.scale(zoom, zoom)
        p.translate(-rect.center())
        p.setOpacity(p.opacity() * progress)
        p.setBrush(Qt.NoBrush)
        for index in range(6):
            grow = index * 3.0 * scale
            p.setPen(QPen(with_alpha(color, 34 * (1 - index / 6) ** 2), 3 * scale))
            p.drawRoundedRect(rect.adjusted(-grow, -grow, grow, grow), 18 * scale + grow, 18 * scale + grow)
        fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        fill.setColorAt(0.0, QColor(30, 33, 44, 244))
        fill.setColorAt(1.0, QColor(17, 19, 26, 246))
        p.setPen(QPen(color, 2.2 * scale))
        p.setBrush(fill)
        p.drawRoundedRect(rect, 18 * scale, 18 * scale)
        cursor = rect.top() + 20 * scale
        if title:
            p.setFont(title_font)
            p.setPen(color)
            p.drawText(QRectF(rect.left() + 20 * scale, cursor, inner, title_h), Qt.AlignLeft | Qt.AlignVCenter, title)
            cursor += title_h
        p.setFont(body_font)
        p.setPen(QColor(238, 241, 248))
        p.drawText(QRectF(rect.left() + 20 * scale, cursor, inner, body.height() + 4), Qt.TextWordWrap, item["text"])


class BoardWindow(QWidget):
    cell_clicked = Signal(int)
    closed = Signal()

    def __init__(self) -> None:
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self._game: Game | None = None
        self._side = 300
        self._hover = -1
        self._placed: dict[int, float] = {}
        self._born = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)

    def present(self, game: Game, center: QPointF, side: int) -> None:
        self._game = game
        self._side = side
        self._placed = {}
        self._hover = -1
        self._born = time.monotonic()
        self.resize(side + PAD * 2, HEADER + side + PAD)
        self.move(int(center.x() - self.width() / 2), int(center.y() - self.height() / 2))
        self.show()
        self._timer.start()
        self.update()

    def refresh(self, game: Game) -> None:
        now = time.monotonic()
        for index, mark in enumerate(game.board):
            if mark and index not in self._placed:
                self._placed[index] = now
        self._game = game
        self.update()

    def dismiss(self) -> None:
        self._timer.stop()
        self.hide()

    def _grid(self) -> QRectF:
        return QRectF(PAD, HEADER, self._side, self._side)

    def _cell_at(self, point: QPointF) -> int:
        grid = self._grid()
        if not grid.contains(point):
            return -1
        size = grid.width() / 3
        return int((point.y() - grid.top()) // size) * 3 + int((point.x() - grid.left()) // size)

    def _close_rect(self) -> QRectF:
        return QRectF(self.width() - 40, 10, 28, 28)

    def mouseMoveEvent(self, event) -> None:
        cell = self._cell_at(event.position())
        if cell != self._hover:
            self._hover = cell
            self.update()

    def leaveEvent(self, event) -> None:
        self._hover = -1
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        point = event.position()
        if point.y() < HEADER:
            if self._close_rect().contains(point):
                self.closed.emit()
                return
            handle = self.windowHandle()
            if handle is not None:
                handle.startSystemMove()
            return
        cell = self._cell_at(point)
        if cell >= 0:
            self.cell_clicked.emit(cell + 1)

    def _status(self) -> str:
        game = self._game
        if game is None:
            return ""
        winner = game.winner
        if winner == "user":
            return "You win!"
        if winner == "ai":
            return "I win!"
        if winner == "draw":
            return "It's a draw"
        return f"Your turn · you are {game.user}" if game.turn == "user" else "My turn…"

    def paintEvent(self, event) -> None:
        game = self._game
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        now = time.monotonic()
        card = QRectF(1, 1, self.width() - 2, self.height() - 2)
        fill = QLinearGradient(card.topLeft(), card.bottomLeft())
        fill.setColorAt(0.0, QColor(30, 33, 44, 242))
        fill.setColorAt(1.0, QColor(15, 17, 23, 246))
        p.setBrush(fill)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.4))
        p.drawRoundedRect(card, 22, 22)
        font = QFont()
        font.setPixelSize(17)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.setPen(QColor(235, 238, 245))
        p.drawText(QRectF(PAD, 0, self.width() - 80, HEADER), Qt.AlignVCenter | Qt.AlignLeft, self._status())
        close = self._close_rect()
        p.setPen(QPen(QColor(200, 205, 220, 200), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(close.left() + 8, close.top() + 8), QPointF(close.right() - 8, close.bottom() - 8))
        p.drawLine(QPointF(close.right() - 8, close.top() + 8), QPointF(close.left() + 8, close.bottom() - 8))
        grid = self._grid()
        cell = grid.width() / 3
        draw_in = ease_out((now - self._born) / 0.4)
        if game is not None and self._hover >= 0 and not game.over and game.turn == "user" and not game.board[self._hover]:
            row, col = divmod(self._hover, 3)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 22))
            p.drawRoundedRect(QRectF(grid.left() + col * cell + 6, grid.top() + row * cell + 6, cell - 12, cell - 12), 12, 12)
        pen = QPen(with_alpha(LINE_COLOR, 220 * draw_in), max(5.0, cell * 0.035), Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        for step in (1, 2):
            offset = cell * step
            p.drawLine(QPointF(grid.left() + offset, grid.top() + 10), QPointF(grid.left() + offset, grid.bottom() - 10))
            p.drawLine(QPointF(grid.left() + 10, grid.top() + offset), QPointF(grid.right() - 10, grid.top() + offset))
        if game is None:
            return
        for index, mark in enumerate(game.board):
            if mark:
                row, col = divmod(index, 3)
                area = QRectF(grid.left() + col * cell, grid.top() + row * cell, cell, cell)
                self._mark(p, mark, area, ease_out((now - self._placed.get(index, 0.0)) / 0.28))
        line = game.line
        if line is not None:
            def centre(index: int) -> QPointF:
                row, col = divmod(index, 3)
                return QPointF(grid.left() + (col + 0.5) * cell, grid.top() + (row + 0.5) * cell)

            for width, alpha in ((cell * 0.22, 50), (cell * 0.1, 255)):
                p.setPen(QPen(QColor(255, 214, 10, alpha), width, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(centre(line[0]), centre(line[2]))

    @staticmethod
    def _mark(p: QPainter, mark: str, area: QRectF, progress: float) -> None:
        inset = area.width() * 0.24
        width = max(7.0, area.width() * 0.085)
        if mark == "X":
            p.setPen(QPen(X_COLOR, width, Qt.SolidLine, Qt.RoundCap))
            first = progress * 2.0
            a, b = QPointF(area.left() + inset, area.top() + inset), QPointF(area.right() - inset, area.bottom() - inset)
            c, d = QPointF(area.right() - inset, area.top() + inset), QPointF(area.left() + inset, area.bottom() - inset)
            p.drawLine(a, QPointF(a.x() + (b.x() - a.x()) * min(1.0, first), a.y() + (b.y() - a.y()) * min(1.0, first)))
            if first > 1.0:
                second = first - 1.0
                p.drawLine(c, QPointF(c.x() + (d.x() - c.x()) * second, c.y() + (d.y() - c.y()) * second))
        else:
            p.setPen(QPen(O_COLOR, width, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            ring = area.adjusted(inset, inset, -inset, -inset)
            p.drawArc(ring, 90 * 16, int(-360 * 16 * progress))


class AnnotationCanvas(QObject):
    _request = Signal(object, object)
    _clear_request = Signal()

    def __init__(self, settings: Settings, notify: Callable[[str], None] | None = None) -> None:
        super().__init__()
        self._settings = settings
        self._notify = notify or (lambda text: None)
        self._items: list[dict] = []
        self._lock = threading.Lock()
        self._next_id = 1
        self._game: Game | None = None
        self._layer = AnnotationLayer(self)
        self._board = BoardWindow()
        self._board.cell_clicked.connect(self._on_cell_clicked)
        self._board.closed.connect(self._close_board)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._request.connect(self._handle)
        self._clear_request.connect(self.clear)

    def run(self, command: dict, timeout: float = 3.0) -> dict:
        if threading.current_thread() is threading.main_thread():
            return self._execute(command)
        future: Future = Future()
        self._request.emit(command, future)
        try:
            return future.result(timeout)
        except Exception:
            return {"status": "error", "detail": "Drawing on the screen timed out."}

    def clear_async(self) -> None:
        self._clear_request.emit()

    @Slot(object, object)
    def _handle(self, command: dict, future: Future) -> None:
        try:
            result = self._execute(command)
        except Exception as exc:
            result = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
        if not future.done():
            future.set_result(result)

    def _execute(self, command: dict) -> dict:
        op = command.get("op")
        if op == "add":
            return self._add(command["item"])
        if op == "clear":
            return self._clear_op(command.get("id"))
        if op == "tictactoe":
            return self._tictactoe(command.get("args") or {})
        return {"status": "error", "detail": f"Unknown drawing command '{op}'."}

    def snapshot(self) -> list[dict]:
        now = time.monotonic()
        with self._lock:
            return [dict(item) for item in self._items if is_alive(item, now)]

    def protected_regions(self) -> list[tuple[float, float, float, float]]:
        if not self._board.isVisible():
            return []
        screen = self._screen()
        if screen is None:
            return []
        geometry = screen.geometry()
        box = self._board.geometry()
        pad = 10
        width, height = max(1, geometry.width()), max(1, geometry.height())
        return [
            (
                max(0.0, (box.left() - pad - geometry.left()) / width * 1000.0),
                max(0.0, (box.top() - pad - geometry.top()) / height * 1000.0),
                min(1000.0, (box.right() + pad - geometry.left()) / width * 1000.0),
                min(1000.0, (box.bottom() + pad - geometry.top()) / height * 1000.0),
            )
        ]

    def close(self) -> None:
        self._timer.stop()
        self._layer.hide()
        self._board.dismiss()

    def _screen(self):
        screens = QGuiApplication.screens()
        index = self._settings.screen_index - 1
        if 0 <= index < len(screens):
            return screens[index]
        return QGuiApplication.primaryScreen()

    def _wake(self) -> None:
        screen = self._screen()
        if screen is not None:
            self._layer.present(screen)
        if not self._timer.isActive():
            self._timer.start()

    def _add(self, item: dict) -> dict:
        with self._lock:
            item["id"] = self._next_id
            self._next_id += 1
            self._items.append(item)
            if len(self._items) > MAX_ITEMS:
                self._items.pop(0)
        self._wake()
        seconds = item.get("duration", 0.0)
        stay = f"It fades after {seconds:g} seconds." if seconds > 0 else "It stays until clear_drawings."
        return {"status": "ok", "id": item["id"], "detail": f"Drawn on the user's screen. {stay}"}

    def _tick(self) -> None:
        now = time.monotonic()
        with self._lock:
            self._items = [item for item in self._items if is_alive(item, now)]
            empty = not self._items
        if empty:
            self._layer.hide()
            self._timer.stop()
            return
        self._layer.update()

    @Slot()
    def clear(self, ident=None) -> None:
        self._clear_op(ident)

    def _clear_op(self, ident) -> dict:
        with self._lock:
            before = len(self._items)
            if ident is None:
                self._items = []
            else:
                try:
                    number = int(ident)
                except (TypeError, ValueError):
                    return {"status": "error", "detail": "'id' must be a drawing id."}
                self._items = [item for item in self._items if item.get("id") != number]
            removed = before - len(self._items)
            empty = not self._items
        if empty:
            self._layer.hide()
            self._timer.stop()
        else:
            self._layer.update()
        return {"status": "ok", "detail": f"Removed {removed} drawing(s)."}

    def _close_board(self) -> dict | None:
        self._game = None
        self._board.dismiss()
        return None

    def _tictactoe(self, args: dict) -> dict:
        action = str(args.get("action") or "state").lower()
        if action == "close":
            self._close_board()
            return {"status": "ok", "detail": "The board is closed."}
        if action == "new":
            return self._new_game(args)
        game = self._game
        if game is None:
            return {"status": "error", "detail": "No game is running. Call tictactoe with action new first."}
        reply = None
        try:
            if action == "place":
                mark = args.get("mark")
                if mark:
                    game.place(args.get("cell"), mark)
                else:
                    game.user_move(args.get("cell"))
                if self._settings.game_auto_reply and not game.over and game.turn == "ai" and not mark:
                    reply = game.ai_move()
            elif action == "ai_move":
                reply = game.ai_move()
            elif action != "state":
                return {"status": "error", "detail": "'action' must be new, place, ai_move, state or close."}
        except ValueError as exc:
            return {"status": "error", "detail": str(exc), **game.state()}
        self._board.refresh(game)
        result = {"status": "ok", **game.state()}
        if reply is not None:
            result["ai_move"] = reply
        return result

    def _new_game(self, args: dict) -> dict:
        screen = self._screen()
        if screen is None:
            return {"status": "error", "detail": "No screen is available."}
        geometry = screen.geometry()
        level = str(args.get("level") or self._settings.game_level).lower()
        game = Game(str(args.get("user_mark") or "X"), str(args.get("first") or "user").lower(), level)
        try:
            size = float(args.get("size") or 300)
            cx = float(args.get("x") if args.get("x") is not None else 500)
            cy = float(args.get("y") if args.get("y") is not None else 500)
        except (TypeError, ValueError):
            size, cx, cy = 300.0, 500.0, 500.0
        side = int(max(200, min(size / 1000.0 * geometry.width(), geometry.height() * 0.72 - HEADER)))
        center = QPointF(geometry.left() + min(max(cx, 0), 1000) / 1000.0 * geometry.width(), geometry.top() + min(max(cy, 0), 1000) / 1000.0 * geometry.height())
        self._game = game
        ai_cell = game.ai_move() if game.turn == "ai" else None
        self._board.present(game, center, side)
        self._board.refresh(game)
        result = {
            "status": "ok",
            "detail": "The board is on screen. The user can click a cell or tell you their move.",
            **game.state(),
        }
        if ai_cell is not None:
            result["ai_move"] = ai_cell
        return result

    def _on_cell_clicked(self, cell: int) -> None:
        game = self._game
        if game is None or game.over or game.turn != "user" or cell not in game.available():
            return
        game.user_move(cell)
        reply = None
        if self._settings.game_auto_reply and not game.over:
            reply = game.ai_move()
        self._board.refresh(game)
        winner = game.winner
        outcome = {
            "user": "The user won!",
            "ai": "I won!",
            "draw": "It is a draw.",
        }.get(winner or "", "It is the user's turn." if game.turn == "user" else "It is your turn: call tictactoe with action ai_move.")
        played = f"the user played {game.user} in cell {cell}"
        answer = f" I answered {game.ai} in cell {reply}." if reply else ""
        self._notify(f"Tic-tac-toe: {played}.{answer} Board:\n{game.text()}\n{outcome} Say one very short reaction.")
