import math
from dataclasses import replace

import pytest

from schemeup.domain import commands
from schemeup.domain.binding import (
    CENTER,
    DEFAULT_GAP,
    bound_endpoint,
    rebound,
    resolve_binding,
)
from schemeup.domain.commands import ShapeKind
from schemeup.domain.document import Document
from schemeup.domain.elements import Arrow, Binding, Rectangle, Text, touched, world_points
from schemeup.domain.geometry import Point, Rect
from schemeup.domain.serialization import element_from_dict, element_to_dict
from schemeup.domain.style import Style

TOLERANCE = 8.0


def rect(x: float = 0, y: float = 0, w: float = 200, h: float = 100) -> Rectangle:
    element = commands.make_shape(ShapeKind.RECTANGLE, Rect(x, y, w, h), Style())
    assert isinstance(element, Rectangle)
    return element


def arrow_to(document: Document, binding: Binding, start: Point, end: Point) -> Arrow:
    arrow = commands.make_linear(True, [start, end], Style())
    assert isinstance(arrow, Arrow)
    return rebound(document, replace(arrow, end_binding=binding))


def test_outline_zone_binds_to_the_edge() -> None:
    target = rect()
    document = Document.of([target])
    found = resolve_binding(document, Point(60, -4), TOLERANCE)
    assert found is not None
    assert found.target == target
    assert not found.binding.fixed
    assert found.binding.gap == DEFAULT_GAP
    assert found.binding.anchor.y == pytest.approx(0.0)


def test_near_a_side_midpoint_snaps_to_the_named_anchor() -> None:
    document = Document.of([rect()])
    found = resolve_binding(document, Point(203, 52), TOLERANCE)
    assert found is not None
    assert found.binding.anchor == Point(1.0, 0.5)
    assert not found.binding.fixed


def test_deep_inside_keeps_the_exact_point() -> None:
    target = rect()
    document = Document.of([target])
    drop = Point(70, 30)
    found = resolve_binding(document, drop, TOLERANCE)
    assert found is not None
    assert found.binding.fixed
    assert found.binding.anchor == Point(0.35, 0.3)
    assert bound_endpoint(target, found.binding, Point(900, 900)) == drop


def test_outside_the_tolerance_does_not_bind() -> None:
    document = Document.of([rect()])
    assert resolve_binding(document, Point(100, -30), TOLERANCE) is None


def test_free_text_is_never_a_target() -> None:
    text = commands.make_text(Point(0, 0), "hello", Style())
    assert isinstance(text, Text)
    text = touched(text, width=100, height=30)
    document = Document.of([text])
    assert resolve_binding(document, Point(50, 15), TOLERANCE) is None
    assert resolve_binding(document, Point(50, 33), TOLERANCE) is None


def test_same_shape_outline_ends_are_refused_but_fixed_points_are_not() -> None:
    document = Document.of([rect()])
    first = resolve_binding(document, Point(100, -2), TOLERANCE)
    assert first is not None
    assert resolve_binding(document, Point(100, 102), TOLERANCE, other=first) is None
    inside = resolve_binding(document, Point(100, 50), TOLERANCE, other=first)
    assert inside is not None and inside.binding.fixed
    other_inside = resolve_binding(document, Point(40, 50), TOLERANCE, other=inside)
    assert other_inside is not None and other_inside.binding.fixed


def test_exclude_skips_elements() -> None:
    target = rect()
    document = Document.of([target])
    assert (
        resolve_binding(document, Point(70, 30), TOLERANCE, exclude=frozenset({target.id})) is None
    )


def test_fixed_end_follows_move_resize_and_rotation() -> None:
    target = rect()
    binding = Binding(element_id=target.id, anchor=Point(0.25, 0.5), gap=0.0, fixed=True)
    document = Document.of([target])
    arrow = arrow_to(document, binding, Point(-300, 50), Point(0, 0))
    assert arrow.end_binding is not None
    document = Document.of([target, arrow])

    def end_of(doc: Document) -> Point:
        updated = doc.get(arrow.id)
        assert isinstance(updated, Arrow)
        return world_points(updated)[-1]

    assert end_of(document) == Point(50, 50)

    moved = commands.move(document, [target.id], 10, 20)
    assert end_of(document.with_elements(moved)) == Point(60, 70)

    resized = commands.with_rebinding(document, {target.id: touched(target, width=400, height=200)})
    assert end_of(document.with_elements(resized)) == Point(100, 100)

    rotated = commands.rotate(document, [target.id], target.center, math.pi / 2)
    p = end_of(document.with_elements(rotated))
    # (50, 50) is 50 left of the center (100, 50); a quarter turn puts it 50 above.
    assert p.x == pytest.approx(100)
    assert p.y == pytest.approx(0)


def test_old_aims_at_center_bindings_still_resolve() -> None:
    target = rect()
    binding = Binding(element_id=target.id, anchor=CENTER)
    assert not binding.fixed
    end = bound_endpoint(target, binding, Point(500, 50))
    assert end.x == pytest.approx(200 + DEFAULT_GAP)
    assert end.y == pytest.approx(50)


@pytest.mark.parametrize("fixed", [False, True])
def test_serialization_round_trip(fixed: bool) -> None:
    binding = Binding(
        element_id="a", anchor=Point(0.25, 0.75), gap=0.0 if fixed else 6.0, fixed=fixed
    )
    arrow = commands.make_linear(True, [Point(0, 0), Point(50, 50)], Style())
    assert isinstance(arrow, Arrow)
    arrow = replace(arrow, end_binding=binding)
    data = element_to_dict(arrow)
    assert ("fixed" in data["end_binding"]) is fixed
    restored = element_from_dict(data)
    assert isinstance(restored, Arrow)
    assert restored.end_binding == binding


def test_files_without_fixed_load_unchanged() -> None:
    arrow = commands.make_linear(True, [Point(0, 0), Point(50, 50)], Style())
    data = element_to_dict(arrow)
    data["end_binding"] = {"element_id": "a", "anchor": [0.5, 0.5], "gap": 6.0}
    restored = element_from_dict(data)
    assert isinstance(restored, Arrow)
    assert restored.end_binding == Binding(element_id="a", anchor=CENTER, gap=6.0)


def test_magnet_pulls_in_ends_just_outside_the_outline() -> None:
    target = rect()
    document = Document.of([target])
    magnet = TOLERANCE * 2.5
    assert resolve_binding(document, Point(100, -15), TOLERANCE, magnet=magnet) is not None
    assert resolve_binding(document, Point(100, -25), TOLERANCE, magnet=magnet) is None
    assert resolve_binding(document, Point(100, -15), TOLERANCE) is None


def test_outside_the_nearest_outline_wins_over_the_topmost() -> None:
    near = rect(0, 0, 100, 100)
    far = rect(130, 0, 100, 100)  # drawn later, so on top
    document = Document.of([near, far])
    found = resolve_binding(document, Point(110, 50), TOLERANCE, magnet=TOLERANCE * 2.5)
    assert found is not None and found.target.id == near.id


def test_inside_shapes_the_topmost_wins() -> None:
    low = rect(0, 0, 300, 300)
    high = rect(100, 100, 50, 50)
    document = Document.of([low, high])
    found = resolve_binding(document, Point(125, 125), TOLERANCE, magnet=TOLERANCE * 2.5)
    assert found is not None and found.target.id == high.id


def test_structure_nodes_always_aim_at_their_centre() -> None:
    node = touched(rect(), structure="graph")
    document = Document.of([node])
    magnet = TOLERANCE * 2.5
    for p in (Point(100, 50), Point(30, 20), Point(100, -15)):
        found = resolve_binding(document, p, TOLERANCE, magnet=magnet)
        assert found is not None
        assert found.binding == Binding(element_id=node.id, anchor=CENTER, gap=DEFAULT_GAP)
