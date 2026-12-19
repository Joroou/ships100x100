from game.constants import BOARD_SIZE, FLEET, START_POINTS, REWARDS, TURN_INCOME, shape_key
from game.ship import Cell, Ship, ShipStatus
from game.board import Board, GameError
from game.game_state import GameState, Phase
from game.player import Player
from game.gadgets import (
    AreaGadget,
    AreaShotGadget,
    ScanGadget,
    ShipGadget,
    create_gadget,
    price_table,
)

import pytest
from types import SimpleNamespace



def test_board_and_fleet_constants():
    assert BOARD_SIZE == 100
    assert len(FLEET) > 0
    assert shape_key(2, 5) == "2x5"


def test_ship_hits_and_sunk():
    ship = Ship(id=1, owner=0, cells=((0, 0), (0, 1)))
    assert ship.size == 2
    assert ship.active is True
    assert ship.fully_hit is False

    ship.hits.add((0, 0))
    assert ship.fully_hit is False

    ship.hits.add((0, 1))
    assert ship.fully_hit is True
    assert ship.status == ShipStatus.ACTIVE


# тесты для ship.py

def test_ship_properties_and_hits():
    ship = Ship(id=1, owner=0, cells=((0, 0), (1, 0), (2, 0)))

    assert ship.size == 3
    assert ship.active is True
    assert ship.fully_hit is False
    assert ship.status is ShipStatus.ACTIVE

    ship.hits.add((0, 0))
    ship.hits.add((1, 0))
    assert ship.fully_hit is False

    ship.hits.add((2, 0))
    assert ship.fully_hit is True


def test_ship_status_enum_and_inactive_flag():
    sunk_ship = Ship(id=2, owner=1, cells=((5, 5),), status=ShipStatus.SUNK)
    collided_ship = Ship(id=3, owner=0, cells=((2, 2),), status=ShipStatus.COLLIDED)

    assert ShipStatus.ACTIVE.value == "active"
    assert sunk_ship.active is False
    assert collided_ship.active is False


def test_ship_to_dict():
    ship = Ship(
        id=7,
        owner=0,
        cells=((1, 2), (1, 3)),
        origin="purchased",
        hits={(1, 2)},
        status=ShipStatus.ACTIVE,
    )

    data = ship.to_dict()
    assert data["id"] == 7
    assert data["size"] == 2
    assert data["cells"] == [[1, 2], [1, 3]]
    assert data["hits"] == [[1, 2]]
    assert data["status"] == "active"
    assert data["origin"] == "purchased"


def test_ship_to_dict_empty_hits_and_initial_origin():
    ship = Ship(id=9, owner=1, cells=((0, 0), (1, 0)))
    payload = ship.to_dict()

    assert payload == {
        "id": 9,
        "size": 2,
        "cells": [[0, 0], [1, 0]],
        "hits": [],
        "status": "active",
        "origin": "initial",
    }


# тесты для player.py

def test_player_active_ships_and_has_active_ships():
    active = Ship(id=1, owner=0, cells=((0, 0),), status=ShipStatus.ACTIVE)
    sunk = Ship(id=2, owner=0, cells=((1, 0),), status=ShipStatus.SUNK)
    player = Player(index=0, name="Alice", token="tok-1", ships=[active, sunk])

    assert player.connected is True
    assert player.ready is False
    assert player.disconnect_deadline is None
    assert player.active_ships() == [active]
    assert player.has_active_ships() is True


def test_player_has_no_active_ships():
    sunk = Ship(id=1, owner=1, cells=((0, 0),), status=ShipStatus.SUNK)
    collided = Ship(id=2, owner=1, cells=((2, 2),), status=ShipStatus.COLLIDED)
    player = Player(index=1, name="Bob", token="tok-2", ships=[sunk, collided])

    assert player.active_ships() == []
    assert player.has_active_ships() is False


def test_player_defaults_and_inventory_mutation():
    player = Player(index=0, name="Scout", token="tok-scout")

    assert player.points == START_POINTS
    assert player.ships == []
    assert player.to_place == {}
    assert player.inventory == []
    assert player.scan_ship == set()
    assert player.scan_empty == set()

    item = {"id": 1, "kind": "scan", "size": 3, "price": 50}
    player.inventory.append(item)
    assert len(player.inventory) == 1
    assert player.inventory[0]["kind"] == "scan"


# тесты для board.py

def test_board_bounds_and_functional():
    board = Board(size=10)
    cell: Cell = (3, 4)

    assert board.in_bounds(cell) is True
    assert board.in_bounds((-1, 0)) is False
    assert board.in_bounds((10, 0)) is False
    assert board.is_functional(cell) is True

    board.shots[cell] = "miss"
    assert board.is_functional(cell) is False


def test_board_add_remove_ship_and_mark_dead():
    board = Board(size=10)
    ship = Ship(id=10, owner=0, cells=((2, 2), (3, 2)))

    board.add_ship(ship)
    assert board.ship_at((2, 2)) is ship
    assert board.ship_at((3, 2)) is ship

    board.mark_dead([(2, 2)])
    assert board.is_functional((2, 2)) is False

    board.remove_ship(ship)
    assert board.ship_at((2, 2)) is None
    assert board.ship_at((3, 2)) is None


def test_board_reveals_and_deduplication():
    board = Board(size=20)

    board.add_reveal(2, 3, 4, 5, by=0)
    board.add_reveal(2, 3, 4, 5, by=0)

    assert len(board.reveals) == 1
    assert board.is_revealed_by((3, 4), 0) is True
    assert board.is_revealed_by((3, 4), 1) is False
    assert board.is_revealed((3, 4)) is True
    assert board.is_revealed((10, 10)) is False


def test_board_encode_and_encoded_shots():
    board = Board(size=10)

    assert board.encode((0, 0)) == 0
    assert board.encode((4, 2)) == 24

    board.shots[(1, 0)] = "hit"
    board.shots[(2, 0)] = "miss"
    board.shots[(0, 1)] = "hit"

    hits, misses = board.encoded_shots()
    assert sorted(hits) == [1, 10]
    assert misses == [2]


def test_board_ship_cells_orientations_and_errors():
    horiz = Board.ship_cells(1, 2, thick=2, length=3, orientation="h", size=10)
    assert horiz == ((1, 2), (2, 2), (3, 2), (1, 3), (2, 3), (3, 3))

    vert = Board.ship_cells(1, 2, thick=2, length=3, orientation="v", size=10)
    assert vert == ((1, 2), (2, 2), (1, 3), (2, 3), (1, 4), (2, 4))

    with pytest.raises(GameError):
        Board.ship_cells(0, 0, thick=1, length=2, orientation="d", size=10)

    with pytest.raises(GameError):
        Board.ship_cells(9, 0, thick=1, length=2, orientation="h", size=10)


def test_board_area_cells_and_bounds():
    area = Board.area_cells(1, 1, w=2, h=2, size=10)
    assert area == [(1, 1), (2, 1), (1, 2), (2, 2)]

    with pytest.raises(GameError):
        Board.area_cells(8, 8, w=3, h=1, size=10)


def test_board_reveal_boundaries_and_multiple_observers():
    board = Board(size=10)
    board.add_reveal(1, 1, 2, 2, by=0)  # прямоугольник x in [1, 2], y in [1, 2]
    board.add_reveal(5, 5, 2, 2, by=1)  # прямоугольник x in [5, 6], y in [5, 6]

    assert board.is_revealed_by((2, 2), 0) is True
    assert board.is_revealed_by((3, 2), 0) is False
    assert board.is_revealed((6, 6)) is True
    assert board.is_revealed((4, 4)) is False


def test_board_remove_ship_ignores_other_owner_cell():
    board = Board(size=10)
    ship_a = Ship(id=1, owner=0, cells=((0, 0),))
    ship_b = Ship(id=2, owner=1, cells=((0, 0),))

    board.add_ship(ship_a)
    board._occupied[(0, 0)] = ship_b  # имитируем перезапись клетки другим кораблём
    board.remove_ship(ship_a)

    assert board.ship_at((0, 0)) is ship_b


# тесты для gadgets.py

def test_create_gadget_unknown_kind_raises():
    with pytest.raises(GameError):
        create_gadget("unknown_kind", 2, 2)


def test_area_gadget_validate_price_and_dims(monkeypatch):
    fake_gadgets = {
        "scan": {
            "title": "Сканер",
            "shapes": [(2, 3)],
            "free_cells": 2,
            "per_cell": 1.2,
        }
    }
    monkeypatch.setattr("game.gadgets.GADGETS", fake_gadgets)

    gadget = create_gadget("scan", 2, 3)
    assert isinstance(gadget, AreaGadget)
    assert gadget.title == "Сканер"
    assert gadget.dims(rotated=False) == (2, 3)
    assert gadget.dims(rotated=True) == (3, 2)
    # paid_cells = max(0, 6 - 2) = 4; ceil(4 * 1.2) = 5
    assert gadget.price() == 5

    with pytest.raises(GameError):
        create_gadget("scan", 4, 4)


def test_ship_gadget_validate_and_price(monkeypatch):
    fake_gadgets = {
        "ship": {
            "title": "Корабль",
            "prices": {(1, 3): 120, (2, 2): 150},
        }
    }
    monkeypatch.setattr("game.gadgets.GADGETS", fake_gadgets)

    gadget = ShipGadget(1, 3)
    assert gadget.title == "Корабль"
    assert gadget.price() == 120

    with pytest.raises(GameError):
        ShipGadget(3, 3)


def test_price_table_sorts_ships_by_area(monkeypatch):
    fake_gadgets = {
        "scan": {
            "title": "Сканер",
            "shapes": [(2, 2)],
            "free_cells": 4,
            "per_cell": 10,
        },
        "area_shot": {
            "title": "Залп",
            "shapes": [(1, 2)],
            "free_cells": 0,
            "per_cell": 5,
        },
        "ship": {
            "title": "Корабли",
            "prices": {(2, 3): 300, (1, 2): 100},
        },
    }
    monkeypatch.setattr("game.gadgets.GADGETS", fake_gadgets)

    table = price_table()
    assert table["scan"]["shapes"] == [{"w": 2, "h": 2, "price": 1}]
    assert table["area_shot"]["shapes"] == [{"w": 1, "h": 2, "price": 10}]
    assert table["ship"]["shapes"] == [
        {"w": 1, "h": 2, "price": 100},
        {"w": 2, "h": 3, "price": 300},
    ]


def test_scan_gadget_apply_counts_enemy_cells_and_reveals(monkeypatch):
    fake_gadgets = {
        "scan": {
            "title": "Сканер",
            "shapes": [(2, 2)],
            "free_cells": 0,
            "per_cell": 1,
        }
    }
    monkeypatch.setattr("game.gadgets.GADGETS", fake_gadgets)
    monkeypatch.setattr("game.constants.SCAN_EXPOSES_OWN", False)

    board = Board(size=10)
    enemy_ship = Ship(id=1, owner=1, cells=((2, 2),))
    own_ship = Ship(id=2, owner=0, cells=((3, 2),))
    board.add_ship(enemy_ship)
    board.add_ship(own_ship)

    messages = []
    game = SimpleNamespace(
        board=board,
        say=lambda who, msg, other=None: messages.append((who, msg, other)),
    )
    player = SimpleNamespace(index=0)

    gadget = ScanGadget(2, 2)
    result = gadget.apply(game, player, x=2, y=2, rotated=False)

    assert result == {"found": 1}
    assert board.is_revealed_by((2, 2), 0) is True
    assert len(messages) == 1
    assert messages[0][0] == 0


def test_area_shot_gadget_apply_calls_fire_and_reports(monkeypatch):
    fake_gadgets = {
        "area_shot": {
            "title": "Залп",
            "shapes": [(2, 1)],
            "free_cells": 0,
            "per_cell": 1,
        }
    }
    monkeypatch.setattr("game.gadgets.GADGETS", fake_gadgets)

    calls = []
    messages = []

    def fake_fire(player, cells, strict=False):
        calls.append((player.index, len(cells), strict))
        return {
            "cells": [{"result": "hit"}, {"result": "miss"}],
            "sunk": [1],
        }

    game = SimpleNamespace(
        fire=fake_fire,
        say=lambda who, msg, other=None: messages.append((who, msg, other)),
    )
    player = SimpleNamespace(index=0)

    gadget = AreaShotGadget(2, 1)
    ev = gadget.apply(game, player, x=0, y=0, rotated=True)

    assert calls == [(0, 2, False)]
    assert ev["sunk"] == [1]
    assert "попаданий 1, потоплено 1" in messages[0][1]


def test_ship_gadget_apply_deploys_and_handles_collision(monkeypatch):
    fake_gadgets = {
        "ship": {
            "title": "Корабль",
            "prices": {(1, 2): 100},
        }
    }
    monkeypatch.setattr("game.gadgets.GADGETS", fake_gadgets)

    messages = []
    deployed_ship = Ship(id=5, owner=0, cells=((1, 1), (1, 2)), origin="purchased")

    game = SimpleNamespace(
        deploy_ship=lambda player, cells, origin: (deployed_ship, ["enemy_ship"]),
        say=lambda who, msg, other=None: messages.append((who, msg, other)),
    )
    player = SimpleNamespace(index=0)

    gadget = ShipGadget(1, 2)
    ship, victims = gadget.apply(game, player, x=1, y=1, orientation="v")

    assert ship is deployed_ship
    assert victims == ["enemy_ship"]
    assert messages[-1][0] is None


# тесты для game_state.py

def test_game_state_lobby_and_start_game():
    gs = GameState("ABC123")
    assert gs.phase is Phase.LOBBY

    with pytest.raises(GameError):
        gs.start_game(0)

    p0 = gs.add_player("Alice", "tok0")
    p1 = gs.add_player("Bob", "tok1")
    assert p0.index == 0 and p1.index == 1
    assert p0.points == START_POINTS

    with pytest.raises(GameError):
        gs.start_game(1)

    gs.start_game(0)
    assert gs.phase is Phase.PLACEMENT
    assert p0.to_place["1x2"] == 2
    assert p1.to_place["3x7"] == 1


def test_game_state_remove_player_only_in_lobby_second_slot():
    gs = GameState("LOBBY1")
    gs.add_player("Alice", "tok0")
    gs.add_player("Bob", "tok1")

    gs.remove_player(1)
    assert len(gs.players) == 1

    gs.add_player("Bob2", "tok2")
    gs.start_game(0)
    gs.remove_player(1)
    assert len(gs.players) == 2


def test_game_state_place_ship_and_validation():
    gs = GameState("PLACE1")
    gs.add_player("Alice", "tok0")
    gs.add_player("Bob", "tok1")
    gs.start_game(0)

    gs.place_ship(0, 0, 0, thick=1, length=2, orientation="h")
    assert gs.players[0].to_place["1x2"] == 1
    assert len(gs.players[0].ships) == 1

    with pytest.raises(GameError):
        gs.place_ship(0, 0, 0, thick=1, length=2, orientation="h")


def test_game_state_deploy_ship_collision_destroys_both():
    gs = GameState("COLL1")
    p0 = gs.add_player("Alice", "tok0")
    p1 = gs.add_player("Bob", "tok1")
    gs.phase = Phase.PLACEMENT

    ship0, victims0 = gs.deploy_ship(p0, ((2, 2), (3, 2)), "initial")
    assert victims0 == []
    assert ship0.status is ShipStatus.ACTIVE

    ship1, victims1 = gs.deploy_ship(p1, ((2, 2), (3, 2)), "initial")
    assert len(victims1) == 1
    assert ship0.status is ShipStatus.COLLIDED
    assert ship1.status is ShipStatus.COLLIDED
    assert gs.board.is_functional((2, 2)) is False


def test_game_state_set_ready_starts_battle_and_pays_income(monkeypatch):
    gs = GameState("BTL1")
    p0 = gs.add_player("Alice", "tok0")
    p1 = gs.add_player("Bob", "tok1")
    gs.start_game(0)

    gs.deploy_ship(p0, ((0, 0),), "initial")
    gs.deploy_ship(p1, ((50, 50),), "initial")

    monkeypatch.setattr("game.game_state.random.choice", lambda seq: 0)
    gs.set_ready(0)
    assert gs.phase is Phase.PLACEMENT

    gs.set_ready(1)
    assert gs.phase is Phase.BATTLE
    assert gs.turn == 0
    assert p0.points == START_POINTS + TURN_INCOME
    assert p1.points == START_POINTS



def test_game_state_shoot_hit_sunk_and_turn_pass():
    gs = GameState("SHOT1")
    p0 = gs.add_player("Alice", "tok0")
    p1 = gs.add_player("Bob", "tok1")
    gs.phase = Phase.BATTLE
    gs.turn = 0
    gs.deploy_ship(p0, ((0, 1),), "initial")
    gs.deploy_ship(p1, ((5, 5),), "initial")

    # Промах передаёт ход игроку 1 и начисляет ему TURN_INCOME
    gs.shoot(0, 0, 0)
    assert gs.board.shots[(0, 0)] == "miss"
    assert gs.turn == 1
    assert p1.points == START_POINTS + TURN_INCOME

    # Возвращаем ход игроку 0 и топим корабль из 1 клетки
    gs.turn = 0
    points_before = p0.points
    gs.shoot(0, 5, 5)
    assert p0.points == points_before + REWARDS["hit"] + REWARDS["sunk"]
    assert gs.phase is Phase.FINISHED
    assert gs.winner == 0
    assert gs.finish_reason == "all_ships_sunk"



def test_game_state_shoot_strict_rejects_repeat_and_own_ship():
    gs = GameState("STRICT1")
    p0 = gs.add_player("Alice", "tok0")
    gs.add_player("Bob", "tok1")
    gs.phase = Phase.BATTLE
    gs.turn = 0
    gs.deploy_ship(p0, ((1, 1),), "initial")

    with pytest.raises(GameError):
        gs.shoot(0, 1, 1)

    gs.board.shots[(9, 9)] = "miss"
    with pytest.raises(GameError):
        gs.shoot(0, 9, 9)


def test_game_state_buy_and_use_gadget_lifecycle():
    gs = GameState("GAD1")
    p0 = gs.add_player("Alice", "tok0")
    p1 = gs.add_player("Bob", "tok1")
    gs.phase = Phase.BATTLE
    gs.turn = 0
    p0.points = 100
    gs.deploy_ship(p1, ((4, 4),), "initial")

    item = gs.buy_gadget(0, "scan", 3, 3)
    assert len(p0.inventory) == 1
    assert p0.points < 100

    gs.use_gadget(0, item["id"], 3, 3, rotated=False)
    assert p0.inventory == []
    assert gs.board.is_revealed_by((4, 4), 0) is True


def test_game_state_use_gadget_rejects_ship_item():
    gs = GameState("GAD2")
    p0 = gs.add_player("Alice", "tok0")
    gs.add_player("Bob", "tok1")
    gs.phase = Phase.BATTLE
    gs.turn = 0
    p0.points = 100

    ship_item = gs.buy_gadget(0, "ship", 1, 2)
    with pytest.raises(GameError):
        gs.use_gadget(0, ship_item["id"], 0, 0)

    gs.place_purchased_ship(0, ship_item["id"], 0, 0, "h")
    assert p0.inventory == []
    assert any(s.origin == "purchased" for s in p0.ships)


def test_game_state_view_for_hides_enemy_ships_and_filters_log():
    gs = GameState("VIEW1")
    p0 = gs.add_player("Alice", "tok0")
    p1 = gs.add_player("Bob", "tok1")
    gs.deploy_ship(p0, ((0, 0),), "initial")
    gs.deploy_ship(p1, ((50, 50),), "initial")
    gs.say(0, "секрет для 0", "публично для 1")

    view0 = gs.view_for(0, now=1000.0)
    view1 = gs.view_for(1, now=1000.0)

    assert [s["cells"] for s in view0["you"]["ships"]] == [[[0, 0]]]
    assert [s["cells"] for s in view1["you"]["ships"]] == [[[50, 50]]]
    assert gs.board.encode((50, 50)) not in view0["fog"]["seen"]
    assert view0["reveal"] == []
    assert view0["log"][-1]["text"] == "секрет для 0"
    assert view1["log"][-1]["text"] == "публично для 1"


def test_game_state_event_view_and_forfeit():
    gs = GameState("END1")
    gs.add_player("Alice", "tok0")
    gs.add_player("Bob", "tok1")
    gs.phase = Phase.BATTLE
    gs.turn = 0

    ev_for_0 = gs.event_view({"by": 0, "winner": 0}, viewer=0)
    ev_for_1 = gs.event_view({"by": 0, "winner": 0}, viewer=1)
    assert ev_for_0 == {"by": "you", "winner": "you"}
    assert ev_for_1 == {"by": "opponent", "winner": "opponent"}

    gs.forfeit(1, reason="disconnect")
    assert gs.phase is Phase.FINISHED
    assert gs.winner == 0
    assert gs.finish_reason == "disconnect"
    events = gs.pop_events()
    assert events[-1] == ("game_over", {"winner": 0, "reason": "disconnect"})
    assert gs.pop_events() == []

