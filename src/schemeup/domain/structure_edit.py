"""Changing a drawn data structure: add and remove cells, nodes, rows and columns.

A structure is read back from the canvas, so a value typed into a cell by hand counts.
Cell-based structures (arrays, matrices, stacks, queues, maps) are redrawn in place, in the
same group, as one change. Node-based ones (linked lists, trees, graphs) are free: their
nodes are independent shapes and a structure is whatever its arrows connect, so an edit
only adds or removes the nodes and arrows it concerns and moves nothing else.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, cast

from schemeup.domain.binding import CENTER, rebound
from schemeup.domain.document import Document
from schemeup.domain.elements import (
    Arrow,
    Element,
    Ellipse,
    Rectangle,
    Text,
    new_id,
    new_seed,
    touched,
    translated,
)
from schemeup.domain.free_space import free_spot, is_free, sweep_offsets
from schemeup.domain.geometry import Point, Rect
from schemeup.domain.structures import (
    EMPTY_WORDS,
    LEFT_SIDE,
    LEVEL_GAP,
    MAX_ITEMS,
    NODE_GAP,
    RIGHT_SIDE,
    Edge,
    GraphModel,
    Model,
    StructureKind,
    TreeNode,
    build_model,
    link,
    link_style,
    union_bounds,
)
from schemeup.domain.style import Arrowhead, Style

type Shape = Rectangle | Ellipse


class StructureOp(StrEnum):
    INSERT_AFTER = "insert-after"  # arrays, lists, stacks, queues, map rows
    INSERT_BEFORE = "insert-before"
    DELETE = "delete"  # a cell, a map row, a tree node and its subtree, a graph node
    ADD_LEFT = "add-left"  # tree children
    ADD_RIGHT = "add-right"
    ADD_NEIGHBOUR = "add-neighbour"  # graph: a new node linked to this one
    ADD_ROW = "add-row"  # matrices
    DELETE_ROW = "delete-row"
    ADD_COLUMN = "add-column"
    DELETE_COLUMN = "delete-column"


@dataclass(frozen=True, slots=True)
class Control:
    """A button to show on a node. `where` is its center as a fraction of the node's box:
    (1, 0) is the top right corner, (0, 1) the bottom left, and values outside 0..1 sit
    beside the node."""

    node_id: str
    op: StructureOp
    where: Point


@dataclass(slots=True)
class Reading:
    """A structure as it is on the canvas right now."""

    kind: StructureKind
    model: Model
    locators: dict[str, Any]  # value shape id -> its key in the model (index, (row, col), node)
    members: list[Element]  # everything that belongs to the structure
    group_ids: tuple[str, ...]
    frame_id: str | None
    base: Style
    nodes: list[Shape] = field(default_factory=list)  # the value shapes
    arrows: list[Arrow] = field(default_factory=list)  # links between nodes, and to null markers
    markers: list[Rectangle] = field(default_factory=list)  # the "null" ends of linked lists
    caption: Text | None = None  # the "head" of a linked list


@dataclass(frozen=True, slots=True)
class StructureEdit:
    """What one button press changes. Nothing outside these lists is touched."""

    remove: tuple[str, ...]
    add: tuple[Element, ...]
    update: tuple[Element, ...]  # existing elements, replaced (a re-targeted arrow...)
    focus: str | None  # the new value shape, so its text can be typed straight away
    select: tuple[str, ...]


# A lone node is tagged as a graph node, so every kind but NODE is a tag.
KINDS = {kind.value: kind for kind in StructureKind if kind is not StructureKind.NODE}
CELL_KINDS = frozenset(
    {
        StructureKind.ARRAY,
        StructureKind.MATRIX,
        StructureKind.STACK,
        StructureKind.QUEUE,
        StructureKind.MAP,
    }
)
LIST_KINDS = (
    StructureKind.ARRAY,
    StructureKind.LINKED_LIST,
    StructureKind.DOUBLY_LINKED_LIST,
    StructureKind.STACK,
    StructureKind.QUEUE,
)
LINKED_KINDS = (StructureKind.LINKED_LIST, StructureKind.DOUBLY_LINKED_LIST)


# Reading


def read(document: Document, node_id: str) -> Reading | None:
    """The structure that value shape `node_id` belongs to, or None if what is on the canvas
    no longer makes a whole structure (a link was deleted, a cell moved away...)."""
    node = document.get(node_id)
    if not isinstance(node, Rectangle | Ellipse) or node.structure not in KINDS:
        return None
    kind = KINDS[node.structure]
    if kind in CELL_KINDS:
        return _read_cells(document, node, kind)
    return _read_connected(document, node, kind)


def _read_cells(document: Document, node: Shape, kind: StructureKind) -> Reading | None:
    if not node.group_ids:
        return None
    group = node.group_ids[0]
    members = [e for e in document.ordered() if group in e.group_ids]
    nodes = [e for e in members if e.structure == kind.value and isinstance(e, Rectangle | Ellipse)]
    if not nodes:
        return None
    result: tuple[Model, dict[str, Any]] | None
    match kind:
        case StructureKind.MATRIX | StructureKind.MAP:
            result = _read_matrix(nodes)
            if (
                result is not None
                and kind is StructureKind.MAP
                and len(cast(list[list[str]], result[0])[0]) != 2
            ):
                result = None
        case _:
            if kind is StructureKind.STACK:  # the first value is at the bottom
                ordered = sorted(nodes, key=lambda n: -n.center.y)
            else:
                ordered = sorted(nodes, key=lambda n: n.center.x)
            result = [n.label for n in ordered], {n.id: i for i, n in enumerate(ordered)}
    if result is None:
        return None
    model, locators = result
    base = node.style
    if kind is StructureKind.MAP:
        # Redraw from a key cell: the value cells have no fill, and the keys would lose theirs.
        key = next((n for n in nodes if locators[n.id][1] == 0), None)
        base = key.style if key is not None else base
    return Reading(kind, model, locators, members, node.group_ids, node.frame_id, base, nodes=nodes)


def _arrows_by_shape(document: Document) -> dict[str, list[Arrow]]:
    """Every bound arrow under the ids of the shapes it touches; worked out once per document."""

    def compute() -> dict[str, list[Arrow]]:
        index: dict[str, list[Arrow]] = {}
        for e in document.ordered():
            if isinstance(e, Arrow) and e.start_binding is not None and e.end_binding is not None:
                for end in {e.start_binding.element_id, e.end_binding.element_id}:
                    index.setdefault(end, []).append(e)
        return index

    return document.cached("structure-arrows", compute)


def _is_null_marker(element: Element | None) -> bool:
    return (
        isinstance(element, Rectangle)
        and not element.structure
        and element.label.lower() in EMPTY_WORDS
    )


def _head_caption(document: Document, head: Shape) -> Text | None:
    if not head.group_ids:
        return None
    for member_id in document.group_members(head.group_ids[0]):
        member = document.get(member_id)
        if isinstance(member, Text) and member.text == "head":
            return member
    return None


def _read_connected(document: Document, start: Shape, kind: StructureKind) -> Reading | None:
    """The structure `start` is part of: everything reachable from it through arrows that join
    two nodes of the same kind (and, in linked lists, the "null" ends they run into)."""
    linked = kind in LINKED_KINDS
    index = _arrows_by_shape(document)
    queue: list[Shape] = [start]
    seen = {start.id}
    arrows: dict[str, Arrow] = {}
    markers: dict[str, Rectangle] = {}
    for shape in queue:  # the loop also walks what it appends
        for arrow in index.get(shape.id, ()):
            assert arrow.start_binding is not None and arrow.end_binding is not None
            other_id = arrow.end_binding.element_id
            if other_id == shape.id:
                other_id = arrow.start_binding.element_id
            other = document.get(other_id)
            if isinstance(other, Rectangle | Ellipse) and other.structure == start.structure:
                arrows[arrow.id] = arrow
                if other.id not in seen:
                    seen.add(other.id)
                    queue.append(other)
            elif linked and isinstance(other, Rectangle) and _is_null_marker(other):
                arrows[arrow.id] = arrow
                markers[other.id] = other
    nodes = [cast(Shape, e) for e in document.in_z_order(seen)]
    links = cast(list[Arrow], document.in_z_order(arrows))
    result: tuple[Model, dict[str, Any]] | None
    match kind:
        case StructureKind.TREE:
            result = _read_tree(nodes, links)
        case StructureKind.GRAPH:
            result = _read_graph(nodes, links)
        case _:
            result = _read_chain(nodes, links)
    if result is None:
        return None
    model, locators = result
    caption = None
    if linked:
        head = next(n for n in nodes if locators[n.id] == 0)
        caption = _head_caption(document, head)
    shapes = document.in_z_order({*seen, *markers})
    members = [*shapes, *links, *([caption] if caption is not None else [])]
    return Reading(
        kind,
        model,
        locators,
        members,
        (),
        start.frame_id,
        start.style,
        nodes=nodes,
        arrows=links,
        markers=cast(list[Rectangle], document.in_z_order(markers)),
        caption=caption,
    )


def _clusters(values: list[float]) -> list[float]:
    """The distinct positions in `values`, merging those within a pixel of each other."""
    result: list[float] = []
    for value in sorted(values):
        if not result or value - result[-1] > 1.0:
            result.append(value)
    return result


def _nearest(positions: list[float], value: float) -> int:
    return min(range(len(positions)), key=lambda i: abs(positions[i] - value))


def _read_matrix(nodes: list[Rectangle | Ellipse]) -> tuple[Model, dict[str, Any]] | None:
    tops = _clusters([n.y for n in nodes])
    lefts = _clusters([n.x for n in nodes])
    if len(tops) * len(lefts) != len(nodes):
        return None
    rows = [["" for _ in lefts] for _ in tops]
    locators: dict[str, Any] = {}
    filled: set[tuple[int, int]] = set()
    for n in nodes:
        cell = (_nearest(tops, n.y), _nearest(lefts, n.x))
        if cell in filled:
            return None
        filled.add(cell)
        rows[cell[0]][cell[1]] = n.label
        locators[n.id] = cell
    return rows, locators


def _read_tree(nodes: list[Shape], arrows: Sequence[Arrow]) -> tuple[Model, dict[str, Any]] | None:
    by_id = {n.id: TreeNode(n.label) for n in nodes}
    shapes = {n.id: n for n in nodes}
    children: dict[str, list[str]] = {n.id: [] for n in nodes}
    has_parent: set[str] = set()
    for e in arrows:
        if e.start_binding is None or e.end_binding is None:
            continue
        parent, child = e.start_binding.element_id, e.end_binding.element_id
        if parent in by_id and child in by_id:
            children[parent].append(child)
            has_parent.add(child)
    roots = [n.id for n in nodes if n.id not in has_parent]
    if len(roots) != 1:
        return None
    seen: set[str] = set()
    stack = [roots[0]]
    while stack:
        current = stack.pop()
        if current in seen:
            return None  # a cycle
        seen.add(current)
        kids = sorted(children[current], key=lambda i: shapes[i].center.x)
        if len(kids) > 2:
            return None
        node = by_id[current]
        if len(kids) == 2:
            node.left, node.right = by_id[kids[0]], by_id[kids[1]]
        elif len(kids) == 1:
            only = shapes[kids[0]]
            if only.center.x < shapes[current].center.x:
                node.left = by_id[kids[0]]
            else:
                node.right = by_id[kids[0]]
        stack.extend(kids)
    if len(seen) != len(nodes):
        return None
    return by_id[roots[0]], dict(by_id)


def _read_graph(nodes: list[Shape], arrows: Sequence[Arrow]) -> tuple[Model, dict[str, Any]] | None:
    index = {n.id: i for i, n in enumerate(nodes)}
    edges: list[Edge] = []
    for e in arrows:
        if e.start_binding is None or e.end_binding is None:
            continue
        a, b = index.get(e.start_binding.element_id), index.get(e.end_binding.element_id)
        if a is not None and b is not None:
            edges.append(Edge(a, b, e.style.end_head != Arrowhead.NONE, e.label))
    return GraphModel([n.label for n in nodes], edges), dict(index)


def _read_chain(nodes: list[Shape], arrows: Sequence[Arrow]) -> tuple[Model, dict[str, Any]] | None:
    """A linked list is read by following its arrows from the node nothing points to, so the
    nodes can sit anywhere."""
    ids = {n.id for n in nodes}
    following: dict[str, str] = {}
    pointed_to: set[str] = set()
    for e in arrows:
        if e.start_binding is None or e.end_binding is None:
            continue
        a, b = e.start_binding.element_id, e.end_binding.element_id
        if a in ids and b in ids:
            if a == b or a in following or b in pointed_to:
                return None
            following[a] = b
            pointed_to.add(b)
    heads = [n for n in nodes if n.id not in pointed_to]
    if len(heads) != 1:
        return None
    by_id = {n.id: n for n in nodes}
    order: list[Shape] = []
    current: str | None = heads[0].id
    while current is not None:
        order.append(by_id[current])
        current = following.get(current)
    if len(order) != len(nodes):
        return None
    return [n.label for n in order], {n.id: i for i, n in enumerate(order)}


# Buttons


def controls(reading: Reading) -> list[Control]:
    """The buttons that make sense on each node of `reading` right now."""
    result: list[Control] = []
    kind, model = reading.kind, reading.model
    if kind in LIST_KINDS:
        values = cast(list[str], model)
        room = len(values) < MAX_ITEMS
        for node_id, i in reading.locators.items():
            if room:
                result.append(Control(node_id, StructureOp.INSERT_AFTER, Point(1.0, 0.0)))
                if i == 0 and kind in (
                    StructureKind.ARRAY,
                    StructureKind.LINKED_LIST,
                    StructureKind.DOUBLY_LINKED_LIST,
                ):
                    result.append(Control(node_id, StructureOp.INSERT_BEFORE, Point(0.0, 0.0)))
            if len(values) > 1:
                result.append(Control(node_id, StructureOp.DELETE, Point(0.0, 1.0)))
    elif kind is StructureKind.MATRIX:
        rows = cast(list[list[str]], model)
        count_rows, count_columns = len(rows), len(rows[0])
        room = count_rows * count_columns < MAX_ITEMS
        for node_id, (r, c) in reading.locators.items():
            if r == count_rows - 1:  # column buttons sit under the last row
                if room:
                    result.append(Control(node_id, StructureOp.ADD_COLUMN, Point(0.72, 1.3)))
                if count_columns > 1:
                    result.append(Control(node_id, StructureOp.DELETE_COLUMN, Point(0.28, 1.3)))
            if c == count_columns - 1:  # row buttons sit beside the last column
                if room:
                    result.append(Control(node_id, StructureOp.ADD_ROW, Point(1.3, 0.72)))
                if count_rows > 1:
                    result.append(Control(node_id, StructureOp.DELETE_ROW, Point(1.3, 0.28)))
    elif kind is StructureKind.MAP:
        entries = len(cast(list[list[str]], model))
        for node_id, (_row, c) in reading.locators.items():
            if c == 1 and entries < MAX_ITEMS:
                result.append(Control(node_id, StructureOp.INSERT_AFTER, Point(1.0, 0.0)))
            if c == 0 and entries > 1:
                result.append(Control(node_id, StructureOp.DELETE, Point(0.0, 1.0)))
    elif kind is StructureKind.TREE:
        root = cast(TreeNode, model)
        size = len(_tree_nodes(root))
        for node_id, node in reading.locators.items():
            if size < MAX_ITEMS:
                if node.left is None:
                    result.append(Control(node_id, StructureOp.ADD_LEFT, Point(0.15, 0.85)))
                if node.right is None:
                    result.append(Control(node_id, StructureOp.ADD_RIGHT, Point(0.85, 0.85)))
            if node is not root:
                result.append(Control(node_id, StructureOp.DELETE, Point(0.85, 0.15)))
    elif kind is StructureKind.GRAPH:
        graph = cast(GraphModel, model)
        for node_id in reading.locators:
            if len(graph.labels) < MAX_ITEMS:
                result.append(Control(node_id, StructureOp.ADD_NEIGHBOUR, Point(0.85, 0.15)))
            result.append(Control(node_id, StructureOp.DELETE, Point(0.15, 0.85)))
    return result


# Editing


def _tree_nodes(root: TreeNode) -> list[TreeNode]:
    found = [root]
    for node in found:
        found += [c for c in (node.left, node.right) if c is not None]
    return found


def _next_label(labels: list[str]) -> str:
    """A name for a new graph node that goes with the others: the next number, or letter.
    Nodes left blank do not count."""
    labels = [label for label in labels if label]
    if all(label.isdigit() for label in labels):
        return str(max((int(label) for label in labels), default=0) + 1)
    if all(len(label) == 1 and label.isalpha() for label in labels):
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            if letter not in labels:
                return letter
    number = len(labels) + 1
    while str(number) in labels:
        number += 1
    return str(number)


def edit(document: Document, node_id: str, op: StructureOp) -> StructureEdit | None:
    """`op` applied to the structure `node_id` belongs to, as the changes to make.

    Returns None when the op is not one the node offers right now (see `controls`)."""
    reading = read(document, node_id)
    if reading is None or not any(c.node_id == node_id and c.op is op for c in controls(reading)):
        return None
    if reading.kind in CELL_KINDS:
        return _redraw(reading, node_id, op)
    if reading.kind is StructureKind.TREE:
        return _edit_tree(document, reading, node_id, op)
    if reading.kind is StructureKind.GRAPH:
        return _edit_graph(document, reading, node_id, op)
    return _edit_list(document, reading, node_id, op)


# Cells: the structure is drawn again, in the same place


def _apply(reading: Reading, node_id: str, op: StructureOp) -> Any:
    """Change `reading.model` in place; returns the key of the new value, if there is one."""
    model, place = reading.model, reading.locators[node_id]
    if reading.kind is StructureKind.MATRIX:
        rows = cast(list[list[str]], model)
        r, c = place
        if op is StructureOp.ADD_ROW:
            rows.insert(r + 1, ["" for _ in rows[0]])
            return (r + 1, 0)
        if op is StructureOp.ADD_COLUMN:
            for row in rows:
                row.insert(c + 1, "")
            return (0, c + 1)
        if op is StructureOp.DELETE_ROW:
            del rows[r]
        else:
            for row in rows:
                del row[c]
        return None
    if reading.kind is StructureKind.MAP:
        entries = cast(list[list[str]], model)
        if op is StructureOp.INSERT_AFTER:
            entries.insert(place[0] + 1, ["", ""])
            return (place[0] + 1, 0)
        del entries[place[0]]
        return None
    values = cast(list[str], model)
    if op is StructureOp.INSERT_AFTER:
        values.insert(place + 1, "")
        return place + 1
    if op is StructureOp.INSERT_BEFORE:
        values.insert(place, "")
        return place
    del values[place]
    return None


def _redraw(reading: Reading, node_id: str, op: StructureOp) -> StructureEdit:
    old = union_bounds(reading.members)
    focus_key = _apply(reading, node_id, op)
    built = build_model(
        reading.kind,
        reading.model,
        reading.base,
        group_ids=reading.group_ids,
        frame_id=reading.frame_id,
    )
    new = union_bounds(built.elements)
    # Keep the structure where it was: a stack grows upwards from its base, everything else
    # from its top left corner.
    if reading.kind is StructureKind.STACK:
        dx, dy = old.left - new.left, old.bottom - new.bottom
    else:
        dx, dy = old.left - new.left, old.top - new.top
    placed = tuple(translated(e, dx, dy) for e in built.elements)
    focus = built.nodes[focus_key].id if focus_key is not None else None
    return StructureEdit(
        tuple(m.id for m in reading.members), placed, (), focus, tuple(e.id for e in placed)
    )


# Nodes: only what the edit concerns changes


def _settle(
    document: Document,
    *,
    remove: Iterable[str] = (),
    add: Sequence[Element] = (),
    update: Sequence[Element] = (),
    focus: str | None = None,
) -> StructureEdit:
    """Package an edit, with every arrow it touches (or whose ends it moved) put back on the
    outlines of the shapes it is bound to."""
    changes: dict[str, Element | None] = {i: None for i in remove}
    changes.update({e.id: e for e in (*update, *add)})
    after = document.with_elements(changes)
    moved = {e.id for e in update if not isinstance(e, Arrow)}
    arrows = {e.id: e for e in (*update, *add) if isinstance(e, Arrow)}
    for arrow in after.arrows_bound_to(moved):
        arrows.setdefault(arrow.id, arrow)
    fixed = {i: rebound(after, a) for i, a in arrows.items()}
    added = {e.id for e in add}
    updated = {e.id: fixed.get(e.id, e) for e in update}
    updated.update({i: a for i, a in fixed.items() if i not in added and i not in updated})
    return StructureEdit(
        tuple(remove),
        tuple(fixed.get(e.id, e) for e in add),
        tuple(updated.values()),
        focus,
        (focus,) if focus is not None else (),
    )


def _clone(template: Shape, rect: Rect) -> Shape:
    """An empty node that looks like `template`, in `rect`."""
    return replace(
        template,
        id=new_id(),
        seed=new_seed(),
        version=1,
        x=rect.x,
        y=rect.y,
        label="",
        group_ids=(),
        locked=False,
        angle=0.0,
    )


def _joined(
    source: Shape,
    target: Shape,
    like: Arrow | None,
    heads: tuple[Arrowhead, Arrowhead],
    *,
    source_anchor: Point = CENTER,
    target_anchor: Point = CENTER,
) -> Arrow:
    """An arrow from `source` to `target` drawn like `like`, or like a fresh link."""
    style = like.style if like is not None else link_style(source.style, source.style, heads)
    return link(source, target, style, source_anchor=source_anchor, target_anchor=target_anchor)


def _toward(arrow: Arrow, *, end: str, shape: Shape, anchor: Point) -> Arrow:
    """`arrow` with its start or end bound to `shape`."""
    if end == "end":
        assert arrow.end_binding is not None
        return touched(
            arrow, end_binding=replace(arrow.end_binding, element_id=shape.id, anchor=anchor)
        )
    assert arrow.start_binding is not None
    return touched(
        arrow, start_binding=replace(arrow.start_binding, element_id=shape.id, anchor=anchor)
    )


def _any_arrow(reading: Reading) -> Arrow | None:
    return reading.arrows[0] if reading.arrows else None


def _arrow_touching(arrows: Iterable[Arrow], ids: set[str]) -> list[str]:
    return [
        a.id
        for a in arrows
        if a.start_binding is not None
        and a.end_binding is not None
        and (a.start_binding.element_id in ids or a.end_binding.element_id in ids)
    ]


# Graphs


def _edit_graph(
    document: Document, reading: Reading, node_id: str, op: StructureOp
) -> StructureEdit:
    node = next(n for n in reading.nodes if n.id == node_id)
    if op is StructureOp.DELETE:
        return _settle(document, remove=[node_id, *_arrow_touching(reading.arrows, {node_id})])
    graph = cast(GraphModel, reading.model)
    new = _clone(node, _graph_spot(document, reading, node))
    new = replace(new, label=_next_label(graph.labels))
    directed = bool(graph.edges) and all(e.directed for e in graph.edges)
    like = _any_arrow(reading)
    if like is not None and (like.style.end_head != Arrowhead.NONE) != directed:
        like = None
    heads = (Arrowhead.NONE, Arrowhead.ARROW if directed else Arrowhead.NONE)
    return _settle(document, add=[new, _joined(node, new, like, heads)], focus=new.id)


def _graph_spot(document: Document, reading: Reading, node: Shape) -> Rect:
    """Beside `node`, on the side facing away from the rest of the graph."""
    size = max(node.width, node.height)
    count = len(reading.nodes)
    cx = sum(n.center.x for n in reading.nodes) / count
    cy = sum(n.center.y for n in reading.nodes) / count
    dx, dy = node.center.x - cx, node.center.y - cy
    length = math.hypot(dx, dy)
    ux, uy = (dx / length, dy / length) if length > 1e-6 else (1.0, 0.0)
    distance = size + 60.0

    def around(angle: float, radius: float) -> Rect:
        c, s = math.cos(angle), math.sin(angle)
        x = node.center.x + (ux * c - uy * s) * radius
        y = node.center.y + (ux * s + uy * c) * radius
        return Rect(x - node.width / 2, y - node.height / 2, node.width, node.height)

    preferred = around(0.0, distance)

    def offsets() -> Iterator[Point]:
        for ring in range(4):
            for degrees in (0, 35, -35, 70, -70, 110, -110, 150, -150, 180):
                if ring or degrees:
                    rect = around(math.radians(degrees), distance + ring * size * 0.6)
                    yield Point(rect.x - preferred.x, rect.y - preferred.y)

    return free_spot(document, preferred, offsets())


# Trees


def _edit_tree(
    document: Document, reading: Reading, node_id: str, op: StructureOp
) -> StructureEdit:
    node = next(n for n in reading.nodes if n.id == node_id)
    if op is StructureOp.DELETE:
        doomed = {id(t) for t in _tree_nodes(reading.locators[node_id])}
        ids = {i for i, t in reading.locators.items() if id(t) in doomed}
        return _settle(document, remove=[*ids, *_arrow_touching(reading.arrows, ids)])
    side = -1 if op is StructureOp.ADD_LEFT else 1
    spot = Rect(
        node.x + side * 0.8 * node.width,
        node.y + node.height + LEVEL_GAP,
        node.width,
        node.height,
    )
    rect = free_spot(document, spot, sweep_offsets(side, node.width * 0.6, node.height + LEVEL_GAP))
    new = _clone(node, rect)
    heads = (Arrowhead.NONE, Arrowhead.NONE)
    return _settle(
        document, add=[new, _joined(node, new, _any_arrow(reading), heads)], focus=new.id
    )


# Linked lists


def _edit_list(
    document: Document, reading: Reading, node_id: str, op: StructureOp
) -> StructureEdit:
    doubly = reading.kind is StructureKind.DOUBLY_LINKED_LIST
    heads = (Arrowhead.ARROW if doubly else Arrowhead.NONE, Arrowhead.ARROW)
    shapes: dict[str, Shape] = {e.id: e for e in (*reading.nodes, *reading.markers)}
    marker_ids = {m.id for m in reading.markers}
    chain = [shapes[i] for i, _ in sorted(reading.locators.items(), key=lambda kv: kv[1])]
    outgoing = {a.start_binding.element_id: a for a in reading.arrows if a.start_binding}
    incoming = {a.end_binding.element_id: a for a in reading.arrows if a.end_binding}
    position = reading.locators[node_id]
    current = chain[position]
    out, into = outgoing.get(current.id), incoming.get(current.id)

    if op is StructureOp.DELETE:
        remove = [current.id]
        update: list[Element] = []
        if out is not None:
            remove.append(out.id)
        if into is not None:
            if out is not None and out.end_binding is not None:
                update.append(touched(into, end_binding=out.end_binding))
            else:
                remove.append(into.id)
        if position == 0:
            update += _hand_over(document, reading, current, chain[1], release=False)
        return _settle(document, remove=remove, update=update)

    if op is StructureOp.INSERT_BEFORE:
        marker = _end_of(into, "start", shapes, marker_ids)
        ignore = {current.id, *([marker.id] if marker is not None else [])}
        spot = Rect(current.x - current.width - NODE_GAP, current.y, current.width, current.height)
        inline = is_free(document, spot, ignore=ignore)
        rect = spot
        if not inline:
            offsets = sweep_offsets(-1, spot.width + NODE_GAP, spot.height + 40)
            rect = free_spot(document, spot, offsets, ignore=ignore)
        new = _clone(current, rect)
        like = into or out or _any_arrow(reading)
        source_anchor, target_anchor = (RIGHT_SIDE, LEFT_SIDE) if inline else (CENTER, CENTER)
        update = []
        if into is not None:
            update.append(_toward(into, end="end", shape=new, anchor=target_anchor))
        if inline and marker is not None:
            shift = rect.x - NODE_GAP - marker.width - marker.x
            if shift < 0:
                update.append(translated(marker, shift, 0.0))
        promoted_new, rest = new, _hand_over(document, reading, current, new, release=True)
        if rest:
            promoted_new = cast(Shape, rest.pop(0))
        arrow = _joined(
            promoted_new,
            current,
            like,
            heads,
            source_anchor=source_anchor,
            target_anchor=target_anchor,
        )
        return _settle(
            document, add=[promoted_new, arrow], update=[*update, *rest], focus=promoted_new.id
        )

    # INSERT_AFTER
    target = _end_of(out, "end", shapes, marker_ids | {n.id for n in reading.nodes})
    is_tail = position == len(chain) - 1
    marker = target if target is not None and target.id in marker_ids else None
    if is_tail:
        ignore = {current.id, *([marker.id] if marker is not None else [])}
        spot = Rect(current.x + current.width + NODE_GAP, current.y, current.width, current.height)
        inline = is_free(document, spot, ignore=ignore)
        rect = spot
        if not inline:
            offsets = sweep_offsets(1, spot.width + NODE_GAP, spot.height + 40)
            rect = free_spot(document, spot, offsets, ignore=ignore)
    else:
        assert target is not None
        inline = False
        middle = (current.center.x + target.center.x) / 2
        spot = Rect(
            middle - current.width / 2,
            current.y + current.height + 40,
            current.width,
            current.height,
        )
        rect = free_spot(document, spot)
    new = _clone(current, rect)
    update = []
    add: list[Element] = [new]
    if out is not None and out.end_binding is not None and target is not None:
        update.append(_toward(out, end="end", shape=new, anchor=LEFT_SIDE if inline else CENTER))
        add.append(
            _joined(
                new,
                target,
                out,
                heads,
                source_anchor=RIGHT_SIDE if inline else CENTER,
                target_anchor=out.end_binding.anchor,
            )
        )
    else:
        anchors = (RIGHT_SIDE, LEFT_SIDE) if inline else (CENTER, CENTER)
        add.append(
            _joined(
                current,
                new,
                _any_arrow(reading),
                heads,
                source_anchor=anchors[0],
                target_anchor=anchors[1],
            )
        )
    if inline and marker is not None:
        shift = rect.x + rect.width + NODE_GAP - marker.x
        if shift > 0:
            update.append(translated(marker, shift, 0.0))
    return _settle(document, add=add, update=update, focus=new.id)


def _end_of(
    arrow: Arrow | None, end: str, shapes: dict[str, Shape], allowed: set[str]
) -> Shape | None:
    """The shape at the `end` ("start" or "end") of `arrow`, if it is one of `allowed`."""
    if arrow is None:
        return None
    binding = arrow.start_binding if end == "start" else arrow.end_binding
    if binding is None or binding.element_id not in allowed:
        return None
    return shapes.get(binding.element_id)


def _hand_over(
    document: Document, reading: Reading, old: Shape, new: Shape, *, release: bool
) -> list[Element]:
    """Move the "head" caption from `old` to `new`, which becomes the head. The first element
    returned is `new` itself, now in the caption's group. With `release` the old head
    leaves that group, unless the group is a whole older structure and not just the pair."""
    caption = reading.caption
    if caption is None:
        return []
    groups = caption.group_ids
    moved = touched(caption, x=new.x, y=caption.y + new.y - old.y, width=new.width)
    changed: list[Element] = [
        replace(new, group_ids=(*groups, *(g for g in new.group_ids if g not in groups))),
        moved,
    ]
    if release and len(document.group_members(groups[0])) <= 2:
        changed.append(touched(old, group_ids=tuple(g for g in old.group_ids if g not in groups)))
    return changed
