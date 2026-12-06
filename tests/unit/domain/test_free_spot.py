from collections.abc import Iterator

from schemeup.domain import commands
from schemeup.domain.commands import ShapeKind
from schemeup.domain.document import Document
from schemeup.domain.elements import Element
from schemeup.domain.free_space import (
    MAX_TRIES,
    free_spot,
    is_free,
    ring_offsets,
    sweep_offsets,
)
from schemeup.domain.geometry import Point, Rect
from schemeup.domain.style import Style

STYLE = Style()
SPOT = Rect(0, 0, 60, 60)


def shape(rect: Rect) -> Element:
    return commands.make_shape(ShapeKind.RECTANGLE, rect, STYLE)


def line(a: Point, b: Point) -> Element:
    return commands.make_linear(False, [a, b], STYLE)


def test_an_empty_canvas_gives_the_preferred_rect() -> None:
    assert free_spot(Document.of([]), SPOT) == SPOT


def test_a_free_preferred_rect_is_kept_even_when_things_are_nearby() -> None:
    document = Document.of([shape(Rect(200, 0, 60, 60))])
    assert free_spot(document, SPOT) == SPOT


def test_the_margin_counts_as_part_of_the_obstacle() -> None:
    document = Document.of([shape(Rect(70, 0, 60, 60))])  # 10 away, margin is 16
    assert not is_free(document, SPOT)
    assert is_free(document, SPOT, margin=5)
    assert free_spot(document, SPOT, margin=5) == SPOT


def test_a_taken_spot_moves_to_the_first_free_candidate() -> None:
    document = Document.of([shape(Rect(0, 0, 60, 60))])
    offsets = [Point(0, 10), Point(0, 100), Point(500, 0)]
    found = free_spot(document, SPOT, offsets)
    assert found == Rect(0, 100, 60, 60)  # the first offset still touches the shape


def test_the_default_search_rings_outward_and_finds_room() -> None:
    document = Document.of([shape(Rect(-10, -10, 80, 80))])
    found = free_spot(document, SPOT)
    assert found != SPOT
    assert is_free(document, found)
    assert found == Rect(92, 0, 60, 60)  # the first ring, to the right, is already clear


def test_lines_arrows_and_scribbles_are_not_obstacles() -> None:
    arrow = commands.make_linear(True, [Point(-50, 30), Point(150, 30)], STYLE)
    document = Document.of([line(Point(-50, 30), Point(150, 30)), arrow])
    assert free_spot(document, SPOT) == SPOT


def test_text_and_other_shapes_are_obstacles() -> None:
    text = commands.make_text(Point(10, 10), "hello", STYLE)
    document = Document.of([text])
    assert not is_free(document, SPOT)


def test_ignored_elements_do_not_block() -> None:
    blocker = shape(Rect(0, 0, 60, 60))
    document = Document.of([blocker])
    assert free_spot(document, SPOT, ignore={blocker.id}) == SPOT


def test_the_search_is_deterministic() -> None:
    document = Document.of([shape(Rect(-10, -10, 80, 80)), shape(Rect(100, 0, 60, 60))])
    assert free_spot(document, SPOT) == free_spot(document, SPOT)


def test_it_gives_up_with_the_preferred_rect_after_a_bounded_number_of_tries() -> None:
    document = Document.of([shape(Rect(-5000, -5000, 10000, 10000))])
    tried = 0

    def offsets() -> Iterator[Point]:
        nonlocal tried
        for i in range(MAX_TRIES * 3):
            tried += 1
            yield Point(i, 0)

    assert free_spot(document, SPOT, offsets()) == SPOT
    assert tried <= MAX_TRIES


def test_sweeping_goes_further_out_on_its_side_before_dropping_a_row() -> None:
    offsets = list(sweep_offsets(-1, 10, 100, columns=3, rows=2))
    assert offsets == [
        Point(-10, 0),
        Point(-20, 0),
        Point(0, 100),
        Point(-10, 100),
        Point(-20, 100),
    ]


def test_rings_start_next_to_the_start_and_widen() -> None:
    offsets = list(ring_offsets(10, 20, rings=2))
    assert offsets[0] == Point(10, 0)
    assert offsets[8] == Point(20, 0)
    assert len(offsets) == 16
