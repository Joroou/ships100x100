import asyncio
import json
from dataclasses import dataclass, field

import pytest

from game.game_state import Phase
from server.manager import LobbyManager, Session, clean_name


@dataclass
class FakeWS:
    sent: list[dict] = field(default_factory=list)
    closed: bool = False

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)

    async def close(self) -> None:
        self.closed = True


def test_clean_name_strips_control_chars_and_truncates():
    assert clean_name("  Alice\x00<script>\n\tBob  ") == "Alice Bob"
    assert clean_name("   \x07  ") == "Игрок"
    assert len(clean_name("A" * 100)) <= 20


def test_manager_rejects_oversized_and_invalid_json():
    mgr = LobbyManager()
    ws = FakeWS()
    session = Session(ws=ws)

    asyncio.run(mgr.handle_raw(session, "x" * 4097))
    assert ws.sent[-1]["type"] == "error"
    assert "большое" in ws.sent[-1]["message"].lower()

    asyncio.run(mgr.handle_raw(session, "{not-json"))
    assert ws.sent[-1]["type"] == "error"


def test_manager_create_join_and_duplicate_lobby_guard():
    mgr = LobbyManager()
    ws0, ws1 = FakeWS(), FakeWS()
    s0, s1 = Session(ws=ws0), Session(ws=ws1)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    created = ws0.sent[-1]
    assert created["type"] == "lobby_created"
    code = created["code"]
    assert s0.pidx == 0 and s0.lobby is not None

    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code.lower(), "name": "Guest"})))
    joined = ws1.sent[-1]
    assert joined["type"] == "lobby_joined"
    assert s1.pidx == 1 and s1.lobby is s0.lobby

    # Повторное создание при уже активном лобби отклоняется
    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host2"})))
    assert ws0.sent[-1]["type"] == "error"


def test_manager_creator_leave_closes_lobby_for_guest():
    mgr = LobbyManager()
    ws0, ws1 = FakeWS(), FakeWS()
    s0, s1 = Session(ws=ws0), Session(ws=ws1)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    code = ws0.sent[-1]["code"]
    assert s0.pidx == 0

    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code, "name": "Guest"})))
    assert s1.pidx == 1

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "leave"})))
    assert ws0.sent[-1].get("type") != "error", ws0.sent[-1]
    assert code not in mgr.lobbies
    assert s0.lobby is None and s0.pidx == -1
    assert s1.lobby is None and s1.pidx == -1
    assert any(m.get("code") == "lobby_closed" for m in ws1.sent)


def test_manager_reconnect_rejects_bad_token():
    mgr = LobbyManager()
    ws0, ws1 = FakeWS(), FakeWS()
    s0, s1 = Session(ws=ws0), Session(ws=ws1)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    code = ws0.sent[-1]["code"]

    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "reconnect", "code": code, "token": "wrong-token"})))
    err = ws1.sent[-1]
    assert err["type"] == "error"
    assert err.get("code") == "reconnect_failed"


def test_manager_game_action_requires_lobby():
    mgr = LobbyManager()
    ws = FakeWS()
    s = Session(ws=ws)

    asyncio.run(mgr.handle_raw(s, json.dumps({"type": "shoot", "x": 0, "y": 0})))
    assert ws.sent[-1]["type"] == "error"


def test_manager_reconnect_closes_previous_active_socket():
    mgr = LobbyManager()
    ws0, ws1, ws1_new = FakeWS(), FakeWS(), FakeWS()
    s0, s1, s1_new = Session(ws=ws0), Session(ws=ws1), Session(ws=ws1_new)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    code = ws0.sent[-1]["code"]
    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code, "name": "Guest"})))
    tok1 = ws1.sent[-1]["token"]

    # Переподключение без предварительного disconnect — старое соединение должно закрыться
    asyncio.run(mgr.handle_raw(s1_new, json.dumps({"type": "reconnect", "code": code, "token": tok1})))
    assert ws1.closed is True
    assert s1.lobby is None
    assert s1_new.lobby is s0.lobby
    assert s1_new.pidx == 1


def test_manager_forfeit_timer_expires_and_awards_win(monkeypatch):
    async def _run():
        monkeypatch.setattr("server.manager.RECONNECT_TIMEOUT", 0.01)
        mgr = LobbyManager()
        ws0, ws1 = FakeWS(), FakeWS()
        s0, s1 = Session(ws=ws0), Session(ws=ws1)

        await mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"}))
        code = ws0.sent[-1]["code"]
        await mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code, "name": "Guest"}))

        lobby = mgr.lobbies[code]
        lobby.game.phase = Phase.BATTLE
        lobby.game.turn = 0

        await mgr.disconnect(s1)
        await asyncio.sleep(0.05)

        assert lobby.game.phase is Phase.FINISHED
        assert lobby.game.winner == 0
        assert lobby.game.finish_reason == "disconnect"
        assert 1 not in lobby.timers

    asyncio.run(_run())


def test_manager_join_missing_and_full_lobby_errors():
    mgr = LobbyManager()
    ws0, ws1, ws2 = FakeWS(), FakeWS(), FakeWS()
    s0, s1, s2 = Session(ws=ws0), Session(ws=ws1), Session(ws=ws2)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "join_lobby", "code": "ZZZZZZ", "name": "A"})))
    assert ws0.sent[-1]["type"] == "error"

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    code = ws0.sent[-1]["code"]
    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code, "name": "Guest"})))
    asyncio.run(mgr.handle_raw(s2, json.dumps({"type": "join_lobby", "code": code, "name": "Extra"})))
    assert ws2.sent[-1]["type"] == "error"


def test_manager_create_lobby_respects_max_lobbies(monkeypatch):
    monkeypatch.setattr("server.manager.MAX_LOBBIES", 1)
    mgr = LobbyManager()
    ws0, ws1 = FakeWS(), FakeWS()
    s0, s1 = Session(ws=ws0), Session(ws=ws1)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host1"})))
    assert ws0.sent[-1]["type"] == "lobby_created"

    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "create_lobby", "name": "Host2"})))
    assert ws1.sent[-1]["type"] == "error"
    assert len(mgr.lobbies) == 1


def test_manager_guest_leave_in_lobby_keeps_lobby_open():
    mgr = LobbyManager()
    ws0, ws1 = FakeWS(), FakeWS()
    s0, s1 = Session(ws=ws0), Session(ws=ws1)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    code = ws0.sent[-1]["code"]
    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code, "name": "Guest"})))

    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "leave"})))
    assert code in mgr.lobbies
    assert len(mgr.lobbies[code].game.players) == 1
    assert s1.lobby is None and s1.pidx == -1


def test_manager_leave_during_battle_forfeits_game():
    mgr = LobbyManager()
    ws0, ws1 = FakeWS(), FakeWS()
    s0, s1 = Session(ws=ws0), Session(ws=ws1)

    asyncio.run(mgr.handle_raw(s0, json.dumps({"type": "create_lobby", "name": "Host"})))
    code = ws0.sent[-1]["code"]
    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "join_lobby", "code": code, "name": "Guest"})))

    lobby = mgr.lobbies[code]
    lobby.game.phase = Phase.BATTLE
    lobby.game.turn = 0

    asyncio.run(mgr.handle_raw(s1, json.dumps({"type": "leave"})))
    assert lobby.game.phase is Phase.FINISHED
    assert lobby.game.winner == 0
    assert lobby.game.finish_reason == "left"

