import math

import pytest
from hypothesis import given, settings, strategies as st

from sw_tables.gauge_table_gen import bend_allowance, bend_deduction


@settings(max_examples=48, derandomize=True, deadline=None)
@given(st.integers(1, 170), st.integers(1, 80), st.integers(1, 10), st.integers(20, 50))
def test_neutral_circle_and_outside_tangent_geometry(angle, radius, thickness, percent):
    k = percent / 100
    args = radius, k, thickness
    arc = bend_allowance(angle, *args)
    complement = bend_allowance(180 - angle, *args)
    assert arc + complement == pytest.approx(math.pi * (radius + k * thickness))
    # Chord between outside tangency points projected onto the two legs.
    theta = math.radians(angle)
    chord = math.dist((radius + thickness, 0),
                      ((radius + thickness) * math.cos(theta),
                       (radius + thickness) * math.sin(theta)))
    assert (bend_deduction(angle, *args) + arc) * math.cos(theta / 2) == pytest.approx(chord)
