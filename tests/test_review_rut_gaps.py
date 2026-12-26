"""Fresh-eyes review of the rut lookup (qa-r3/review-rut). All points are made-up test spots in public places."""
import pytest

from chforecast import rut


@pytest.mark.parametrize("name,lat,lon,want", [
    ("Windsor ON riverfront, 0.8 km from the river", 42.3149, -83.0364, "ON"),
    ("Port Huron MI", 42.9709, -82.4249, "MI"),
    ("International Falls MN", 48.601, -93.411, "MN"),
    ("Calais ME", 45.189, -67.279, "ME"),
    ("El Paso TX, by the river", 31.75, -106.49, "TX"),
    ("Sackville NB", 45.9, -64.37, "NB"),
    ("Haida Gwaii BC", 53.25, -132.1, "BC"),
])
def test_border_towns_get_their_own_side(name, lat, lon, want):
    assert rut.region_at(lat, lon) == want, name


def test_the_florida_panhandle_is_not_given_an_october_date():
    # the table's own note: mean conception "to February in the panhandle"; one statewide date is months off there
    v = rut.preset(30.6, -86.5)["value"]
    assert v is None or v[:2] in ("01", "02"), v
