"""Finding room for a new shape beside the ones already on the canvas."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from itertools import islice

from schemeup.domain.document import Document
from schemeup.domain.elements import Diamond, Ellipse, Image, Rectangle, Text, element_bounds
from schemeup.domain.geometry import Point, Rect

MARGIN = 16.0
MAX_TRIES = 96
# Lines, arrows and scribbles are not obstacles: a new shape may sit across them.
_SOLID = (Rectangle, Diamond, Ellipse, Text, Image)


def _obstacles(document: Document) -> list[tuple[str, Rect]]:
    return document.cached(
        "obstacles",
        lambda: [(e.id, element_bounds(e)) for e in document.ordered() if isinstance(e, _SOLID)],
    )


def is_free(
    document: Document, rect: Rect, *, margin: float = MARGIN, ignore: Collection[str] = ()
) -> bool:
    """True when `rect`, with `margin` around it, touches no shape, text or image."""
    box = rect.inflated(margin)
    return not any(box.intersects(r) for i, r in _obstacles(document) if i not in ignore)


def ring_offsets(step_x: float, step_y: float, rings: int = 8) -> Iterator[Point]:
    """Shifts on ever wider rings around the start: right, down, left, up, then the corners."""
    for k in range(1, rings + 1):
        for dx, dy in (
            (1, 0),
            (0, 1),
            (-1, 0),
            (0, -1),
            (1, 1),
            (-1, 1),
            (-1, -1),
            (1, -1),
        ):
            yield Point(dx * k * step_x, dy * k * step_y)


def sweep_offsets(
    side: int, step_x: float, step_y: float, columns: int = 8, rows: int = 4
) -> Iterator[Point]:
    """Shifts that go further out on one `side` (-1 left, 1 right) along a row, then drop to
    the next row and do it again."""
    for row in range(rows):
        for column in range(columns):
            if row or column:
                yield Point(side * column * step_x, row * step_y)


def free_spot(
    document: Document,
    preferred: Rect,
    offsets: Iterable[Point] | None = None,
    *,
    margin: float = MARGIN,
    ignore: Collection[str] = (),
) -> Rect:
    """The first of `preferred` and `preferred` shifted by each of `offsets` that is free.

    Without `offsets` it looks on rings around `preferred`. Gives up after `MAX_TRIES`
    candidates and returns `preferred` itself. Elements in `ignore` do not count as
    obstacles."""
    if is_free(document, preferred, margin=margin, ignore=ignore):
        return preferred
    if offsets is None:
        offsets = ring_offsets(preferred.width + 2 * margin, preferred.height + 2 * margin)
    for offset in islice(offsets, MAX_TRIES):
        candidate = preferred.translated(offset.x, offset.y)
        if is_free(document, candidate, margin=margin, ignore=ignore):
            return candidate
    return preferred


def room_near(document: Document, box: Rect) -> Point:
    """How far to shift something occupying `box` so it lands on free canvas near where it is.

    The steps are a third of its size, so it only moves as far as it has to."""
    step_x, step_y = max(box.width / 3, 40.0), max(box.height / 3, 40.0)
    spot = free_spot(document, box, ring_offsets(step_x, step_y, rings=12))
    return Point(spot.x - box.x, spot.y - box.y)
