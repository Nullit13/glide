from __future__ import annotations

import random

LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
LEVELS = ("easy", "medium", "hard")


class Game:
    def __init__(self, user_mark: str = "X", first: str = "user", level: str = "medium", rng: random.Random | None = None) -> None:
        self.user = "O" if str(user_mark).upper() == "O" else "X"
        self.ai = "O" if self.user == "X" else "X"
        self.level = level if level in LEVELS else "medium"
        self.turn = "ai" if first == "ai" else "user"
        self.board = [""] * 9
        self.rng = rng or random.Random()
        self.moves: list[int] = []

    def mark_of(self, who: str) -> str:
        return self.user if who == "user" else self.ai

    @property
    def line(self) -> tuple[int, int, int] | None:
        for a, b, c in LINES:
            if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                return (a, b, c)
        return None

    @property
    def winner(self) -> str | None:
        line = self.line
        if line is not None:
            return "user" if self.board[line[0]] == self.user else "ai"
        if all(self.board):
            return "draw"
        return None

    @property
    def over(self) -> bool:
        return self.winner is not None

    def available(self) -> list[int]:
        return [index + 1 for index, mark in enumerate(self.board) if not mark]

    def place(self, cell: int, mark: str | None = None) -> None:
        if self.over:
            raise ValueError("The game is over. Start a new one.")
        try:
            index = int(cell) - 1
        except (TypeError, ValueError) as exc:
            raise ValueError("'cell' must be a number from 1 to 9.") from exc
        if not 0 <= index <= 8:
            raise ValueError("'cell' must be a number from 1 to 9.")
        if self.board[index]:
            raise ValueError(f"Cell {index + 1} is already taken.")
        expected = self.mark_of(self.turn)
        mark = str(mark or expected).upper()
        if mark != expected:
            raise ValueError(f"It is {self.turn}'s turn and they play {expected}.")
        self.board[index] = mark
        self.moves.append(index + 1)
        self.turn = "ai" if self.turn == "user" else "user"

    def user_move(self, cell: int) -> None:
        if self.turn != "user":
            raise ValueError("It is not the user's turn.")
        self.place(cell, self.user)

    def ai_move(self) -> int:
        if self.over:
            raise ValueError("The game is over. Start a new one.")
        if self.turn != "ai":
            raise ValueError("It is not the AI's turn.")
        cell = self._choose()
        self.place(cell, self.ai)
        return cell

    def _winning_cell(self, mark: str) -> int | None:
        for a, b, c in LINES:
            cells = [self.board[a], self.board[b], self.board[c]]
            if cells.count(mark) == 2 and cells.count("") == 1:
                return (a, b, c)[cells.index("")] + 1
        return None

    def _choose(self) -> int:
        free = self.available()
        if self.level == "easy":
            return self.rng.choice(free)
        if self.level == "medium" and self.rng.random() < 0.25:
            return self.rng.choice(free)
        if self.level == "hard":
            return self._minimax_cell()
        win = self._winning_cell(self.ai)
        if win:
            return win
        block = self._winning_cell(self.user)
        if block:
            return block
        for preferred in ((5,), (1, 3, 7, 9), (2, 4, 6, 8)):
            options = [cell for cell in preferred if cell in free]
            if options:
                return self.rng.choice(options)
        return self.rng.choice(free)

    def _score(self, board: list[str], turn: str) -> int:
        for a, b, c in LINES:
            if board[a] and board[a] == board[b] == board[c]:
                return 1 if board[a] == self.ai else -1
        if all(board):
            return 0
        scores = []
        for index in range(9):
            if not board[index]:
                board[index] = self.ai if turn == "ai" else self.user
                scores.append(self._score(board, "user" if turn == "ai" else "ai"))
                board[index] = ""
        return max(scores) if turn == "ai" else min(scores)

    def _minimax_cell(self) -> int:
        best, best_cells = -2, []
        board = list(self.board)
        for index in range(9):
            if board[index]:
                continue
            board[index] = self.ai
            score = self._score(board, "user")
            board[index] = ""
            if score > best:
                best, best_cells = score, [index + 1]
            elif score == best:
                best_cells.append(index + 1)
        return self.rng.choice(best_cells)

    def text(self) -> str:
        rows = []
        for start in (0, 3, 6):
            rows.append(" ".join(mark or "." for mark in self.board[start:start + 3]))
        return "\n".join(rows)

    def state(self) -> dict:
        return {
            "board": self.text(),
            "cells": "Cells are numbered 1 to 9, left to right, top to bottom.",
            "user_mark": self.user,
            "ai_mark": self.ai,
            "turn": "over" if self.over else self.turn,
            "winner": self.winner,
            "available": self.available(),
            "level": self.level,
        }
