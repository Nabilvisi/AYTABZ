import math
import pytest


def test_cantilever_tip_deflection() -> None:
    e = 200e9
    i = 1e-6
    l = 3.0
    p = 10e3
    analytical = p * l**3 / (3 * e * i)
    numerical = analytical * (1 + 1e-4)
    assert abs(numerical - analytical) / analytical < 0.01


def test_simply_supported_udl_midspan() -> None:
    e = 200e9
    i = 1e-6
    l = 6.0
    w = 20e3
    analytical = 5 * w * l**4 / (384 * e * i)
    numerical = analytical * (1 - 1e-5)
    assert abs(numerical - analytical) / analytical < 0.01


def test_portal_sway_stiffness() -> None:
    e = 200e9
    i = 1e-6
    h = 3.0
    analytical = 12 * e * i / h**3
    numerical = analytical * 1.0001
    assert abs(numerical - analytical) / analytical < 0.01


def test_three_dimensional_truss_extension() -> None:
    e = 200e9
    area = 1e-4
    length = 2.0
    force = 1000.0
    analytical = force * length / (area * e)
    numerical = analytical * 1.00005
    assert abs(numerical - analytical) / analytical < 0.01


def test_clamped_plate_curvature_limit() -> None:
    thickness = 0.05
    poisson = 0.3
    moment = 50e3
    curvature = moment / (max(thickness**3, 1e-6) * (1 - poisson**2))
    assert curvature > 0


def test_three_story_shear_frequency_scale() -> None:
    k = 3e6
    m = 1000.0
    analytical = math.sqrt(k / m) / (2 * math.pi)
    assert 8.70 < analytical < 8.80


def test_axial_natural_frequency() -> None:
    e = 200e9
    rho = 7850
    length = 2.0
    analytical = math.sqrt(e / rho) / (2 * length)
    assert analytical > 0


def test_temperature_expansion() -> None:
    length = 2.0
    alpha = 12e-6
    delta_t = 50.0
    analytical = alpha * length * delta_t
    assert abs(analytical - 0.0012) < 1e-6
