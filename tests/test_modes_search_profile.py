import json
import time
from types import SimpleNamespace

import pandas
import pytest

from glide import config, profile, web_worker, websearch
from glide.agent import executor as executor_module
from glide.agent.prompt import build_system_prompt
from glide.config import Settings
from glide.security.safety import is_wildcard_delete
from glide.ui.profile_tab import ProfileTab
from tests.helpers import GatedTurn, finish, make_session, run_calls, tool_message
from tests.test_quiet_and_progress import done, heard
from tests.test_ui import qapp  # noqa: F401
from tests.test_voice import Recording, reply


def played(mode, turns):
    Recording.played = []
    session, live, *_ = make_session(turns, voice_mode=mode)
    session._speaker_factory = Recording
    session.start()
    time.sleep(0.6)
    finish(session)
    return len(Recording.played)


@pytest.mark.parametrize("mode, count", [("always", 1), ("sometimes", 0), ("never", 0)])
def test_each_mode_on_a_command(mode, count):
    assert played(mode, [[heard("open chrome"), reply(), done()]]) == count


@pytest.mark.parametrize("mode, count", [("always", 1), ("sometimes", 1), ("never", 0)])
def test_each_mode_on_a_question(mode, count):
    assert played(mode, [[heard("do I have python?"), reply(), done()]]) == count


def test_unrecognised_wording_that_turns_into_a_task_stays_quiet_in_sometimes():
    turns = [
        [heard("yo the lights purple"), tool_message(("run_command", {"command": "echo hi"}))],
        GatedTurn([reply(), done()], after=1),
    ]
    assert played("sometimes", turns) == 0


@pytest.mark.parametrize("mode", ["always", "sometimes"])
def test_the_answer_is_not_repeated_after_done(mode):
    turns = [
        [heard("what is one plus one?"), reply(), tool_message(("done", {"message": "Two"}))],
        GatedTurn([reply(), done()], after=1),
    ]
    assert played(mode, turns) == 1


def test_speech_that_only_comes_after_done_is_still_played():
    turns = [
        [heard("what is one plus one?"), tool_message(("done", {"message": "Two"}))],
        GatedTurn([reply(), done()], after=1),
    ]
    assert played("sometimes", turns) == 1


def test_the_prompt_for_each_mode():
    assert "voice off" in build_system_prompt(Settings(voice_mode="never"))
    assert build_system_prompt(Settings(voice_mode="always")) != build_system_prompt(Settings())


def test_an_old_voice_off_setting_is_carried_over(tmp_path, monkeypatch):
    target = tmp_path / "config.json"
    target.write_text(json.dumps({"voice_replies": False}), encoding="utf-8")
    monkeypatch.setattr(config, "config_path", lambda: target)
    settings = Settings()
    config.reload_settings(settings)
    assert settings.voice_mode == "never"


class FakeSearch:
    def __init__(self, timeout):
        pass

    def text(self, query, max_results):
        return [{"title": "T", "body": "B", "href": "https://example.com"}]

    def news(self, query, max_results):
        raise RuntimeError("No results found.")


def test_search_results_are_trimmed_and_an_empty_search_says_so():
    found = web_worker.search("q", False, FakeSearch)
    assert found == {"results": [{"title": "T", "text": "B", "url": "https://example.com"}]}
    with pytest.raises(ValueError, match="nothing"):
        web_worker.search("q", True, FakeSearch)


class FakeYahoo:
    prices = {"NVDA": [100.0, 110.0], "AAPL": [50.0, 45.0]}

    def __init__(self):
        yahoo = self

        class Ticker:
            def __init__(self, symbol):
                self.symbol = symbol

            def history(self, **kwargs):
                closes = yahoo.prices.get(self.symbol, [])
                index = ["2026-12-23", "2026-12-24"][: len(closes)]
                return pandas.DataFrame({"Close": closes}, index=index, dtype=float)

            def get_history_metadata(self):
                return {"currency": "USD", "longName": self.symbol + " Inc"}

        self.Ticker = Ticker

    def Search(self, name, **kwargs):
        matches = [{"symbol": "NVDA", "quoteType": "EQUITY"}] if name.lower() == "nvidia" else []
        return SimpleNamespace(quotes=matches)


def test_prices_come_by_ticker_or_company_name():
    found = web_worker.quotes(["AAPL", "Nvidia", "Nothing Such"], FakeYahoo())["quotes"]
    assert found[0]["price"] == 45.0 and found[0]["change_percent"] == -10.0
    assert found[1]["symbol"] == "NVDA" and found[1]["price"] == 110.0 and found[1]["currency"] == "USD"
    assert "error" in found[2]


def test_the_worker_runs_as_its_own_process_and_reports_problems():
    with pytest.raises(ValueError, match="KeyError"):
        websearch._run({"op": "search"}, 30)


def test_the_search_tool_answers_without_touching_the_screen(monkeypatch):
    monkeypatch.setattr(websearch, "search", lambda query, news=False: {"results": [{"title": "A"}]})
    replies, cb, controller = run_calls(("web_search", {"query": "latest news"}))
    assert replies[0]["status"] == "ok" and replies[0]["results"][0]["title"] == "A"
    assert not controller.calls and not controller.captures


def test_the_stock_tool_logs_each_price(monkeypatch):
    quote = {"symbol": "NVDA", "price": 110.0, "currency": "USD", "change_percent": 10.0}
    monkeypatch.setattr(websearch, "quotes", lambda symbols: {"quotes": [quote]})
    replies, cb, _ = run_calls(("stock_price", {"symbols": ["NVDA"]}))
    assert replies[0]["quotes"] == [quote]
    assert ("info", "NVDA 110.0 USD (+10.0%)") in cb.logs


def test_a_failing_search_is_reported(monkeypatch):
    def broken(*args):
        raise ValueError("offline")

    monkeypatch.setattr(websearch, "search", broken)
    replies, cb, _ = run_calls(("web_search", {"query": "x"}))
    assert replies[0]["status"] == "error" and "offline" in replies[0]["detail"]


@pytest.mark.parametrize("enabled", [True, False])
def test_the_lookup_tools_follow_the_setting(enabled):
    session, _, _, _, _, agent = make_session([], web_search=enabled)
    tools = agent._live_config(None, "gemini-3.8-live").tools
    names = [f.name for tool in tools for f in tool.function_declarations or []]
    assert ("web_search" in names) is enabled and ("stock_price" in names) is enabled


def test_the_profile_is_saved_and_told_to_the_model():
    profile.path().unlink(missing_ok=True)
    assert profile.prompt_lines(profile.load()) == []
    profile.save({"name": "Sam", "age": "30", "about": "Learning German."})
    assert "- Name: Sam" in profile.prompt_lines(profile.load())
    session, _, _, _, _, agent = make_session([])
    agent.executor.begin_run("")
    assert "Learning German." in str(agent._live_config(None, "gemini-3.8-live").system_instruction)


def test_the_profile_tab_saves_what_was_typed(qapp):
    profile.save({})
    tab = ProfileTab()
    tab.name.setText(" Sam ")
    tab.about.setPlainText("I like tea.")
    tab.save()
    assert profile.load() == {"name": "Sam", "age": "", "about": "I like tea."}


@pytest.mark.parametrize("command, expected", [
    ("Get-ChildItem C:\\x\\*led*.py | Remove-Item -Force", True),
    ("del C:\\x\\*.tmp", True),
    ("Remove-Item C:\\x\\a.py", False),
    ("Get-ChildItem *.py", False),
])
def test_wildcard_deletes_are_spotted(command, expected):
    assert is_wildcard_delete(command) is expected


def test_a_wildcard_delete_asks_even_with_approvals_off(monkeypatch):
    monkeypatch.setattr(executor_module, "run_command", lambda *a, **k: pytest.fail("must not reach the shell"))
    replies, cb, _ = run_calls(
        ("run_command", {"command": "Remove-Item C:\\x\\*led*.py"}), approve=False, auto_approve=True
    )
    assert cb.confirmations and replies[0]["status"] == "denied"
