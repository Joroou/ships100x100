from game.constants import BOARD_SIZE, FLEET, shape_key
from game.ship import Ship, ShipStatus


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
