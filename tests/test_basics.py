from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np

from chforecast import astro, forecast
from chforecast.sources import camera_of, wanted

CT = ZoneInfo("America/Denver")


def test_camera_of():
    assert camera_of("feeder/IMG_1.JPG") == "feeder"
    assert camera_of("10-03-2026/IMG_1.JPG") == "main"
    assert camera_of("IMG_1.JPG") == "main"


def test_wanted_skips_thumbnails_hidden_and_non_jpeg():
    names = {"251101_063000_1_1_P.jpg", "251101_063000_1_1_PH.jpg"}
    assert not wanted("cam/251101_063000_1_1_P.jpg", names)
    assert wanted("cam/251101_063000_1_1_PH.jpg", names)
    assert wanted("cam/251101_063000_1_1_P.jpg", {"251101_063000_1_1_P.jpg"})   # no full-size copy: keep
    assert not wanted("_trash/a.jpg", {"a.jpg"})
    assert not wanted("cam/a.mp4", {"a.mp4"})


def test_corrected_time_always_dst():
    # in January a camera stuck on daylight time reads one hour fast
    assert astro.corrected_time(datetime(2026, 1, 10, 7), "always_dst", 0, CT) == datetime(2026, 1, 10, 6)
    assert astro.corrected_time(datetime(2026, 7, 10, 7), "always_dst", 0, CT) == datetime(2026, 7, 10, 7)
    assert astro.corrected_time(datetime(2026, 7, 10, 7), "always_std", 0, CT) == datetime(2026, 7, 10, 8)
    assert astro.corrected_time(datetime(2026, 7, 10, 7), "local", -0.5, CT) == datetime(2026, 7, 10, 6, 30)


def test_moon_and_sun():
    assert astro.moon_phase(date(2000, 1, 6)) == "New"
    rise, sset = astro.sun_times(date(2026, 6, 21), 33.3, -108.45, ZoneInfo("America/Denver"))
    # NOAA solar equations for 33.3N 108.45W on the solstice: sunrise ~06:04, sunset ~20:25 MDT
    assert abs((rise - rise.replace(hour=6, minute=4, second=0)).total_seconds()) < 300
    assert abs((sset - sset.replace(hour=20, minute=25, second=0)).total_seconds()) < 300


def test_fit_logistic_recovers_rates():
    # two groups with visit rates 10% and 40%: fitted probabilities should land close to them
    X = np.array([[1, 0]] * 1000 + [[0, 1]] * 1000, float)
    y = np.array([1] * 100 + [0] * 900 + [1] * 400 + [0] * 600, float)
    w, b = forecast.fit_logistic(X, y, c=100)
    p = 1 / (1 + np.exp(-(np.array([[1, 0], [0, 1]]) @ w + b)))
    assert abs(p[0] - 0.1) < 0.01 and abs(p[1] - 0.4) < 0.01


def test_windows_pick_best_non_overlapping():
    hours = [datetime(2026, 11, 1, h) for h in range(6, 12)]
    p = np.array([0.1, 0.5, 0.5, 0.1, 0.3, 0.3])
    out = forecast.windows(hours, p, [True] * 6)
    assert out[0]["start"] == "2026-11-01T07:00:00"
    assert out[1]["start"] == "2026-11-01T10:00:00"
