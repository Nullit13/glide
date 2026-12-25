from __future__ import annotations

import threading
import time

from PIL import Image
import pytest

from screenpilot.agent import executor as tool_executor
from screenpilot.agent.declarations import build_tool
from screenpilot.config import Settings
from screenpilot.desktop.screen import ScreenController
from screenpilot.security.consent import ConsentGate
from test_tools import UiController, ui_executor
from helpers import Recorder


DRAW_TOOLS = {"draw_shape", "highlight_element", "show_text", "clear_drawings", "tictactoe"}


def test_drawing_tools_follow_their_flags():
    def names(draw, ui=True):
        return {d.name for d in build_tool(True, True, None, ui, draw).function_declarations}

    assert DRAW_TOOLS <= names(True)
    assert not (DRAW_TOOLS & names(False))
    assert "highlight_element" not in names(True, ui=False) and "draw_shape" in names(True, ui=False)
    assert [d for d in build_tool(True, True).function_declarations if d.name == "clear_drawings"][0].parameters is not None


def test_drawing_prompt_rules_follow_the_setting():
    from screenpilot.agent.prompt import build_system_prompt

    assert "Drawing:" in build_system_prompt(Settings(annotations=True))
    assert "Drawing:" not in build_system_prompt(Settings(annotations=False))


def test_shape_builder_makes_round_circles_and_validates():
    from screenpilot.drawing.model import build_shape

    circle = build_shape({"shape": "circle", "x": 500, "y": 400, "width": 100, "color": "BLUE", "label": "Go"}, 2.0, 10.0, 8.0)
    assert circle["kind"] == "ellipse" and circle["w"] == 0.1 and abs(circle["h"] - 0.2) < 1e-9
    assert circle["color"] == "blue" and circle["duration"] == 8.0 and circle["label"] == "Go"
    assert build_shape({"shape": "triangle", "x": 1, "y": 1}, 1.0, 0.0, 8.0)["error"]
    assert build_shape({"shape": "circle", "x": 1}, 1.0, 0.0, 8.0)["error"]
    assert build_shape({"shape": "arrow", "x": 1, "y": 1}, 1.0, 0.0, 8.0)["error"]
    arrow = build_shape({"shape": "arrow", "x": 100, "y": 100, "x2": 2000, "y2": -5, "duration_seconds": 0}, 1.0, 0.0, 8.0)
    assert arrow["x2"] == 1.0 and arrow["y2"] == 0.0 and arrow["duration"] == 0.0
    assert build_shape({"shape": "rectangle", "x": 1, "y": 1, "color": "chartreuse"}, 1.0, 0.0, 8.0)["color"] == "red"


def test_text_and_highlight_builders():
    from screenpilot.drawing.model import build_highlight, build_text, fade_factor, is_alive

    card = build_text({"text": "  Hello   world ", "title": "Hi"}, 5.0, 10.0)
    assert card["text"] == "Hello world" and card["cx"] == 0.5 and card["cy"] == 0.15
    assert build_text({"text": "  "}, 0.0, 10.0)["error"]
    ring = build_highlight((0.4, 0.4, 0.6, 0.5), {"style": "circle"}, 1.5, 0.0, 10.0)
    box = build_highlight((0.4, 0.4, 0.6, 0.5), {"style": "box", "color": "green"}, 1.5, 0.0, 10.0)
    assert ring["kind"] == "ellipse" and ring["w"] > 0.2 and box["kind"] == "rect" and box["color"] == "green"
    item = {"created": 100.0, "duration": 2.0}
    assert is_alive(item, 101.0) and not is_alive(item, 102.5)
    assert fade_factor(item, 101.0) == 1.0 and 0.0 < fade_factor(item, 101.9) < 1.0 and fade_factor(item, 103.0) == 0.0
    assert is_alive({"created": 0.0, "duration": 0.0}, 9999.0)


def test_renderer_draws_shapes_and_cards_for_the_model():
    from screenpilot.drawing.model import build_shape, build_text
    from screenpilot.drawing.render import draw_items

    image = Image.new("RGB", (800, 600), (30, 30, 30))
    now = 50.0
    circle = build_shape({"shape": "circle", "x": 500, "y": 500, "width": 200, "color": "red"}, 800 / 600, now, 10)
    card = build_text({"text": "The answer is 42", "title": "Answer", "color": "cyan"}, now, 10)
    expired = build_shape({"shape": "rectangle", "x": 100, "y": 100, "width": 80, "height": 80}, 800 / 600, 0.0, 1)
    draw_items(image, [circle, card, expired], now + 1.0)
    edge = image.getpixel((int(0.4 * 800), 300))
    assert edge[0] > 200 and edge[2] < 140
    assert image.getpixel((400, 90)) != (30, 30, 30)
    assert image.getpixel((int(0.1 * 800), int(0.1 * 600))) == (30, 30, 30)


def test_controller_adds_drawings_to_the_frames_the_model_receives():
    import io

    from screenpilot.drawing.model import build_shape

    gate = ConsentGate()
    controller = ScreenController(Settings(grid_overlay=False), gate)
    item = build_shape({"shape": "circle", "x": 500, "y": 500, "width": 300, "color": "red", "duration_seconds": 0}, 16 / 9, time.monotonic(), 10)
    controller.annotation_source = lambda: [item]
    monitor = {"left": 0, "top": 0, "width": 1600, "height": 900}
    frame = controller._make_frame(Image.new("RGB", (1600, 900), (20, 20, 20)), monitor)
    decoded = Image.open(io.BytesIO(frame.jpeg)).convert("RGB")
    red, _, blue = decoded.getpixel((int(0.35 * decoded.width), decoded.height // 2))
    assert red > 150 and red > blue * 1.5


class FakeCanvas:
    def __init__(self, reply=None):
        self.commands = []
        self.reply = reply or {"status": "ok", "id": 1}

    def run(self, command):
        self.commands.append(command)
        return dict(self.reply)


def draw_executor(monitor=True, **overrides):
    gate = ConsentGate()
    controller = UiController()
    executor = tool_executor.ToolExecutor(Settings(**overrides), controller, gate)
    executor.canvas = FakeCanvas()
    executor.begin_run("draw")
    return executor, controller, gate


def test_draw_shape_tool_builds_an_item_and_never_needs_screen_access():
    executor, controller, gate = draw_executor()
    cb = Recorder(gate=gate)
    outcome = executor.execute("draw_shape", {"shape": "circle", "x": 300, "y": 400, "width": 90, "label": "Here"}, cb, threading.Event())
    assert outcome.result["status"] == "ok" and cb.access_requests == 0
    command = executor.canvas.commands[0]
    assert command["op"] == "add" and command["item"]["kind"] == "ellipse" and command["item"]["label"] == "Here"
    assert command["item"]["duration"] == 10.0
    assert controller.calls == []


def test_draw_tools_report_bad_arguments_and_missing_canvas():
    executor, _, gate = draw_executor()
    cb = Recorder(gate=gate)
    bad = executor.execute("draw_shape", {"shape": "star", "x": 1, "y": 1}, cb, threading.Event())
    assert bad.result["status"] == "error" and executor.canvas.commands == []
    executor.canvas = None
    missing = executor.execute("show_text", {"text": "hi"}, cb, threading.Event())
    assert missing.result["status"] == "error" and "not available" in missing.result["detail"]
    disabled, _, gate = draw_executor(annotations=False)
    assert disabled.execute("show_text", {"text": "hi"}, Recorder(gate=gate), threading.Event()).result["status"] == "error"


def test_show_text_clear_and_game_commands_reach_the_canvas():
    executor, _, gate = draw_executor()
    cb = Recorder(gate=gate)
    executor.execute("show_text", {"text": "42", "title": "Answer", "duration_seconds": 0}, cb, threading.Event())
    executor.execute("clear_drawings", {"id": 3}, cb, threading.Event())
    executor.execute("tictactoe", {"action": "new", "level": "hard"}, cb, threading.Event())
    ops = [(command["op"], command.get("id"), command.get("args", {}).get("action")) for command in executor.canvas.commands]
    assert ops == [("add", None, None), ("clear", 3, None), ("tictactoe", None, "new")]
    assert executor.canvas.commands[0]["item"]["kind"] == "text" and executor.canvas.commands[0]["item"]["duration"] == 0.0


def test_highlight_element_uses_the_exact_control_rectangle(monkeypatch):
    executor, controller, gate = ui_executor(monkeypatch)
    executor.canvas = FakeCanvas()
    cb = Recorder(gate=gate)
    assert executor.execute("highlight_element", {"id": 3}, cb, threading.Event()).result["status"] == "error"
    executor.execute("read_ui", {}, cb, threading.Event())
    outcome = executor.execute("highlight_element", {"id": 3, "style": "box", "color": "green"}, cb, threading.Event())
    assert outcome.result["status"] == "ok"
    item = executor.canvas.commands[-1]["item"]
    assert item["kind"] == "rect" and item["color"] == "green" and item["label"] == "Search or start a new chat"
    assert abs(item["cx"] - 0.24) < 0.01 and abs(item["cy"] - 0.16) < 0.01
    assert controller.calls == []


def test_tictactoe_detects_wins_draws_and_illegal_moves():
    from screenpilot.drawing.tictactoe import Game

    game = Game("X", "user", "easy")
    for cell, mark in ((1, "X"), (4, "O"), (2, "X"), (5, "O")):
        game.place(cell, mark)
    assert game.winner is None and game.turn == "user"
    game.place(3, "X")
    assert game.winner == "user" and game.line == (0, 1, 2) and game.over
    with pytest.raises(ValueError):
        game.place(6, "O")
    fresh = Game("X", "user")
    fresh.place(5)
    with pytest.raises(ValueError):
        fresh.place(5, "O")
    with pytest.raises(ValueError):
        fresh.place(0, "O")
    with pytest.raises(ValueError):
        fresh.place(2, "X")
    draw = Game("X", "user")
    for cell in (1, 2, 3, 5, 4, 6, 8, 7, 9):
        draw.place(cell)
    assert draw.winner == "draw" and draw.state()["turn"] == "over"


def test_tictactoe_hard_engine_never_loses_and_medium_takes_wins():
    import random

    from screenpilot.drawing.tictactoe import Game

    rng = random.Random(7)
    for seed in range(60):
        game = Game("X", "user" if seed % 2 == 0 else "ai", "hard", random.Random(seed))
        while not game.over:
            if game.turn == "ai":
                game.ai_move()
            else:
                game.user_move(rng.choice(game.available()))
        assert game.winner in ("ai", "draw")
    never = type("Never", (), {"random": lambda self: 0.99, "choice": lambda self, seq: seq[0]})()
    medium = Game("X", "ai", "medium")
    medium.rng = never
    medium.board = ["O", "O", "", "X", "X", "", "", "", ""]
    medium.turn = "ai"
    assert medium.ai_move() == 3
    defender = Game("X", "ai", "medium")
    defender.rng = never
    defender.board = ["O", "O", "X", "", "X", "", "", "", ""]
    defender.turn = "ai"
    assert defender.ai_move() == 7
    blocker = Game("X", "ai", "medium")
    blocker.rng = type("Never", (), {"random": lambda self: 0.99, "choice": lambda self, seq: seq[0]})()
    blocker.board = ["X", "X", "", "", "O", "", "", "", ""]
    blocker.turn = "ai"
    assert blocker.ai_move() == 3


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def make_canvas(qapp, **overrides):
    from screenpilot.drawing.canvas import AnnotationCanvas

    notes = []
    return AnnotationCanvas(Settings(**overrides), notes.append), notes


def test_canvas_shows_items_and_hides_the_layer_when_they_expire_or_clear(qapp):
    from screenpilot.drawing.model import build_shape

    canvas, _ = make_canvas(qapp)
    item = build_shape({"shape": "circle", "x": 500, "y": 500}, 1.0, time.monotonic(), 0.05)
    result = canvas.run({"op": "add", "item": item})
    assert result["status"] == "ok" and canvas._layer.isVisible() and len(canvas.snapshot()) == 1
    time.sleep(0.15)
    canvas._tick()
    assert canvas.snapshot() == [] and not canvas._layer.isVisible()
    first = canvas.run({"op": "add", "item": build_shape({"shape": "circle", "x": 1, "y": 1, "duration_seconds": 0}, 1.0, time.monotonic(), 5)})
    second = canvas.run({"op": "add", "item": build_shape({"shape": "circle", "x": 9, "y": 9, "duration_seconds": 0}, 1.0, time.monotonic(), 5)})
    assert canvas.run({"op": "clear", "id": first["id"]})["status"] == "ok"
    assert [item["id"] for item in canvas.snapshot()] == [second["id"]]
    canvas.run({"op": "clear"})
    assert canvas.snapshot() == [] and not canvas._layer.isVisible()
    canvas.close()


def test_canvas_runs_commands_from_other_threads(qapp):
    from screenpilot.drawing.model import build_text

    canvas, _ = make_canvas(qapp)
    results = []
    command = {"op": "add", "item": build_text({"text": "From a worker thread", "duration_seconds": 0}, time.monotonic(), 5)}
    worker = threading.Thread(target=lambda: results.append(canvas.run(command)))
    worker.start()
    deadline = time.monotonic() + 5
    while not results and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    worker.join(2)
    assert results and results[0]["status"] == "ok" and len(canvas.snapshot()) == 1
    canvas.close()


def test_canvas_plays_tictactoe_by_tool_and_by_click(qapp):
    canvas, notes = make_canvas(qapp)
    started = canvas.run({"op": "tictactoe", "args": {"action": "new", "level": "hard", "first": "ai"}})
    assert started["status"] == "ok" and started["ai_move"] in range(1, 10) and started["turn"] == "user"
    assert canvas.protected_regions() and canvas._board.isVisible()
    free = canvas._game.available()[0]
    placed = canvas.run({"op": "tictactoe", "args": {"action": "place", "cell": free}})
    assert placed["status"] == "ok" and "ai_move" in placed
    taken = canvas.run({"op": "tictactoe", "args": {"action": "place", "cell": free}})
    assert taken["status"] == "error" and "taken" in taken["detail"]
    canvas._on_cell_clicked(canvas._game.available()[0])
    assert notes and "Tic-tac-toe" in notes[-1] and "Board" in notes[-1]
    missing = canvas.run({"op": "tictactoe", "args": {"action": "close"}})
    assert missing["status"] == "ok" and not canvas._board.isVisible() and canvas.protected_regions() == []
    assert canvas.run({"op": "tictactoe", "args": {"action": "state"}})["status"] == "error"
    canvas.close()


def test_canvas_waits_for_the_model_when_auto_reply_is_off(qapp):
    canvas, notes = make_canvas(qapp, game_auto_reply=False)
    canvas.run({"op": "tictactoe", "args": {"action": "new", "level": "easy"}})
    canvas._on_cell_clicked(5)
    assert canvas._game.board[4] == "X" and canvas._game.turn == "ai"
    assert "ai_move" in notes[-1]
    reply = canvas.run({"op": "tictactoe", "args": {"action": "ai_move"}})
    assert reply["status"] == "ok" and reply["ai_move"] in range(1, 10) and reply["turn"] == "user"
    canvas.close()


def test_clicks_on_finished_or_taken_cells_are_ignored(qapp):
    canvas, notes = make_canvas(qapp)
    canvas.run({"op": "tictactoe", "args": {"action": "new", "level": "easy"}})
    canvas._on_cell_clicked(1)
    before = list(canvas._game.board)
    sent = len(notes)
    canvas._on_cell_clicked(canvas._game.moves[0])
    assert canvas._game.board == before and len(notes) == sent
    canvas.close()
