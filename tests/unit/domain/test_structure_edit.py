import json
from collections.abc import Collection
from dataclasses import replace
from typing import cast

import pytest

from schemeup.domain import commands
from schemeup.domain.commands import ShapeKind, duplicate
from schemeup.domain.document import Document
from schemeup.domain.elements import (
    Arrow,
    Element,
    Ellipse,
    Rectangle,
    Text,
    element_bounds,
    world_points,
)
from schemeup.domain.geometry import Rect
from schemeup.domain.serialization import document_from_dict, document_to_dict
from schemeup.domain.structure_edit import (
    Control,
    StructureEdit,
    StructureOp,
    controls,
    edit,
    read,
)
from schemeup.domain.structures import (
    EXAMPLES,
    MAX_ITEMS,
    GraphModel,
    StructureKind,
    TreeNode,
    build,
    link,
)
from schemeup.domain.style import Arrowhead, Style

BASE = Style()


def drawn(kind: StructureKind, text: str) -> Document:
    return Document.of(build(kind, text, BASE))


def nodes(document: Document, kind: StructureKind) -> list[Rectangle | Ellipse]:
    tag = "graph" if kind is StructureKind.NODE else kind.value
    found = [
        e for e in document.ordered() if e.structure == tag and isinstance(e, Rectangle | Ellipse)
    ]
    return sorted(found, key=lambda n: (n.y, n.x))


def by_label(document: Document, kind: StructureKind, label: str) -> Rectangle | Ellipse:
    return next(n for n in nodes(document, kind) if n.label == label)


def run(document: Document, node_id: str, op: StructureOp) -> tuple[Document, StructureEdit]:
    result = edit(document, node_id, op)
    assert result is not None, f"{op} is not offered on that node"
    changes: dict[str, Element | None] = {i: None for i in result.remove}
    changes.update({e.id: e for e in result.update})
    changes.update({e.id: e for e in result.add})
    return document.with_elements(changes), result


def values(document: Document, kind: StructureKind) -> list[str]:
    """Labels of a structure's value shapes, in reading order."""
    shapes = nodes(document, kind)
    if kind is StructureKind.STACK:
        return [n.label for n in sorted(shapes, key=lambda n: -n.y)]
    return [n.label for n in sorted(shapes, key=lambda n: n.x)]


def offered(document: Document, node_id: str) -> set[StructureOp]:
    reading = read(document, node_id)
    assert reading is not None
    return {c.op for c in controls(reading) if c.node_id == node_id}


def level_order(root: TreeNode) -> list[str | None]:
    out: list[str | None] = []
    queue: list[TreeNode | None] = [root]
    for node in queue:
        out.append(None if node is None else node.value)
        if node is not None:
            queue += [node.left, node.right]
    while out and out[-1] is None:
        out.pop()
    return out


# Reading the canvas back


@pytest.mark.parametrize(
    ("kind", "text", "expected"),
    [
        (StructureKind.ARRAY, "3, 1, 4", ["3", "1", "4"]),
        (StructureKind.LINKED_LIST, "a -> b -> c", ["a", "b", "c"]),
        (StructureKind.DOUBLY_LINKED_LIST, "1, 2", ["1", "2"]),
        (StructureKind.STACK, "1, 2, 3", ["1", "2", "3"]),
        (StructureKind.QUEUE, "x, y", ["x", "y"]),
    ],
)
def test_lists_are_read_back_in_order(kind: StructureKind, text: str, expected: list[str]) -> None:
    document = drawn(kind, text)
    reading = read(document, nodes(document, kind)[0].id)
    assert reading is not None and reading.model == expected


def test_a_matrix_is_read_back_as_rows() -> None:
    document = drawn(StructureKind.MATRIX, "1 2 3; 4 5 6")
    reading = read(document, nodes(document, StructureKind.MATRIX)[0].id)
    assert reading is not None and reading.model == [["1", "2", "3"], ["4", "5", "6"]]


def test_a_tree_is_read_back_from_its_links() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3, null, 4")
    reading = read(document, by_label(document, StructureKind.TREE, "1").id)
    assert reading is not None
    assert level_order(cast(TreeNode, reading.model)) == ["1", "2", "3", None, "4"]


def test_a_graph_is_read_back_with_directions_and_weights() -> None:
    document = drawn(StructureKind.GRAPH, "A-B:4, B->C")
    reading = read(document, by_label(document, StructureKind.GRAPH, "A").id)
    assert reading is not None
    graph = cast(GraphModel, reading.model)
    assert graph.labels == ["A", "B", "C"]
    assert [(e.a, e.b, e.directed, e.weight) for e in graph.edges] == [
        (0, 1, False, "4"),
        (1, 2, True, ""),
    ]


def test_a_value_typed_into_a_cell_is_part_of_what_is_read() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2, 3")
    middle = by_label(document, StructureKind.ARRAY, "2")
    typed = document.with_elements({middle.id: replace(middle, label="two")})
    edited, _ = run(typed, nodes(typed, StructureKind.ARRAY)[0].id, StructureOp.INSERT_AFTER)
    assert values(edited, StructureKind.ARRAY) == ["1", "", "two", "3"]


def test_something_that_is_not_a_structure_is_not_read() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2")
    cell = nodes(document, StructureKind.ARRAY)[0]
    assert read(document, "nothing") is None
    assert read(document.with_elements({cell.id: replace(cell, group_ids=())}), cell.id) is None
    assert read(document.with_elements({cell.id: replace(cell, structure="")}), cell.id) is None


# Lists


def test_inserting_after_a_cell_adds_an_empty_cell_to_type_into() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2, 3")
    after, result = run(
        document, by_label(document, StructureKind.ARRAY, "1").id, StructureOp.INSERT_AFTER
    )
    assert values(after, StructureKind.ARRAY) == ["1", "", "2", "3"]
    focus = after.get(result.focus or "")
    assert isinstance(focus, Rectangle) and focus.label == ""


def test_inserting_before_is_only_offered_on_the_first_cell() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2, 3")
    first = by_label(document, StructureKind.ARRAY, "1")
    assert StructureOp.INSERT_BEFORE in offered(document, first.id)
    assert StructureOp.INSERT_BEFORE not in offered(
        document, by_label(document, StructureKind.ARRAY, "2").id
    )
    after, _ = run(document, first.id, StructureOp.INSERT_BEFORE)
    assert values(after, StructureKind.ARRAY) == ["", "1", "2", "3"]


def test_deleting_a_cell_removes_just_that_one() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2, 3")
    after, result = run(
        document, by_label(document, StructureKind.ARRAY, "2").id, StructureOp.DELETE
    )
    assert values(after, StructureKind.ARRAY) == ["1", "3"]
    assert result.focus is None


def test_the_last_cell_cannot_be_deleted() -> None:
    document = drawn(StructureKind.ARRAY, "1")
    only = nodes(document, StructureKind.ARRAY)[0]
    assert StructureOp.DELETE not in offered(document, only.id)
    assert edit(document, only.id, StructureOp.DELETE) is None


def test_a_linked_list_keeps_its_links_after_an_insert() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2")
    after, _ = run(
        document, by_label(document, StructureKind.LINKED_LIST, "1").id, StructureOp.INSERT_AFTER
    )
    arrows = [e for e in after.ordered() if isinstance(e, Arrow)]
    assert len(arrows) == 3  # 1-new, new-2, 2-null
    ids = set(after.elements)
    assert all(
        a.start_binding
        and a.end_binding
        and {a.start_binding.element_id, a.end_binding.element_id} <= ids
        for a in arrows
    )


def test_pushing_onto_a_stack_adds_above_the_top_and_keeps_the_base_still() -> None:
    document = drawn(StructureKind.STACK, "1, 2")
    base_before = by_label(document, StructureKind.STACK, "1")
    top = by_label(document, StructureKind.STACK, "2")
    after, _ = run(document, top.id, StructureOp.INSERT_AFTER)
    assert values(after, StructureKind.STACK) == ["1", "2", ""]
    base_after = by_label(after, StructureKind.STACK, "1")
    assert base_after.y + base_after.height == pytest.approx(base_before.y + base_before.height)
    assert base_after.x == pytest.approx(base_before.x)


def test_an_array_keeps_its_top_left_corner_when_it_grows() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2")
    first = by_label(document, StructureKind.ARRAY, "1")
    after, _ = run(document, first.id, StructureOp.INSERT_AFTER)
    again = by_label(after, StructureKind.ARRAY, "1")
    assert (again.x, again.y) == pytest.approx((first.x, first.y))


def test_the_buttons_stop_offering_inserts_at_the_size_limit() -> None:
    text = ", ".join(str(i) for i in range(MAX_ITEMS))
    document = drawn(StructureKind.ARRAY, text)
    cell = nodes(document, StructureKind.ARRAY)[0]
    assert StructureOp.INSERT_AFTER not in offered(document, cell.id)
    assert StructureOp.DELETE in offered(document, cell.id)


# Keeping it in place


def test_a_redrawn_structure_keeps_its_groups_and_frame() -> None:
    elements = [
        replace(e, group_ids=(*e.group_ids, "outer"), frame_id="frame")
        for e in build(StructureKind.ARRAY, "1, 2", BASE)
    ]
    document = Document.of(elements)
    after, result = run(
        document, by_label(document, StructureKind.ARRAY, "1").id, StructureOp.INSERT_AFTER
    )
    assert {e.group_ids for e in result.add} == {elements[0].group_ids}
    assert {e.frame_id for e in result.add} == {"frame"}
    assert not set(result.remove) & {e.id for e in result.add}
    assert len(after) == len(result.add)


def test_the_style_of_the_cells_is_kept() -> None:
    chosen = Style(stroke_color="#c92a2a", font_size=28.0)
    document = Document.of(build(StructureKind.ARRAY, "1, 2", chosen))
    after, _ = run(document, nodes(document, StructureKind.ARRAY)[0].id, StructureOp.INSERT_AFTER)
    assert {n.style.stroke_color for n in nodes(after, StructureKind.ARRAY)} == {"#c92a2a"}
    assert {n.style.font_size for n in nodes(after, StructureKind.ARRAY)} == {28.0}


# Matrices


def test_matrix_rows_and_columns_can_be_added_and_removed() -> None:
    document = drawn(StructureKind.MATRIX, "1 2; 3 4")
    one = by_label(document, StructureKind.MATRIX, "1").id
    four = by_label(document, StructureKind.MATRIX, "4").id

    wider, _ = run(document, four, StructureOp.ADD_COLUMN)
    assert len(nodes(wider, StructureKind.MATRIX)) == 6
    taller, _ = run(document, four, StructureOp.ADD_ROW)
    assert len(nodes(taller, StructureKind.MATRIX)) == 6

    narrower, _ = run(document, four, StructureOp.DELETE_COLUMN)
    assert sorted(n.label for n in nodes(narrower, StructureKind.MATRIX)) == ["1", "3"]
    shorter, _ = run(document, four, StructureOp.DELETE_ROW)
    assert sorted(n.label for n in nodes(shorter, StructureKind.MATRIX)) == ["1", "2"]
    assert one in document.elements


def test_matrix_buttons_sit_under_the_last_row_and_beside_the_last_column() -> None:
    document = drawn(StructureKind.MATRIX, "1 2; 3 4")
    reading = read(document, by_label(document, StructureKind.MATRIX, "1").id)
    assert reading is not None
    ops = {(c.node_id, c.op) for c in controls(reading)}
    top_left = by_label(document, StructureKind.MATRIX, "1").id
    bottom_right = by_label(document, StructureKind.MATRIX, "4").id
    assert (top_left, StructureOp.ADD_COLUMN) not in ops
    assert (bottom_right, StructureOp.ADD_COLUMN) in ops
    assert (bottom_right, StructureOp.ADD_ROW) in ops


def test_the_last_row_and_column_of_a_matrix_cannot_be_removed() -> None:
    document = drawn(StructureKind.MATRIX, "7")
    cell = nodes(document, StructureKind.MATRIX)[0].id
    assert {StructureOp.DELETE_ROW, StructureOp.DELETE_COLUMN}.isdisjoint(offered(document, cell))


# Trees


def test_children_can_be_added_only_where_there_is_room() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3, null, 4")
    assert offered(document, by_label(document, StructureKind.TREE, "1").id) == set()
    assert offered(document, by_label(document, StructureKind.TREE, "3").id) == {
        StructureOp.ADD_LEFT,
        StructureOp.ADD_RIGHT,
        StructureOp.DELETE,
    }
    two = offered(document, by_label(document, StructureKind.TREE, "2").id)
    assert StructureOp.ADD_LEFT in two and StructureOp.ADD_RIGHT not in two


def test_adding_a_child_puts_it_on_the_chosen_side_and_ready_to_type() -> None:
    document = drawn(StructureKind.TREE, "1, 2")
    after, result = run(
        document, by_label(document, StructureKind.TREE, "1").id, StructureOp.ADD_RIGHT
    )
    reading = read(after, by_label(after, StructureKind.TREE, "1").id)
    assert reading is not None
    assert level_order(cast(TreeNode, reading.model)) == ["1", "2", ""]
    focus = after.get(result.focus or "")
    assert isinstance(focus, Ellipse) and focus.label == ""


def test_deleting_a_node_takes_its_subtree_with_it() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3, 4, 5")
    after, _ = run(document, by_label(document, StructureKind.TREE, "2").id, StructureOp.DELETE)
    assert sorted(n.label for n in nodes(after, StructureKind.TREE)) == ["1", "3"]
    assert len([e for e in after.ordered() if isinstance(e, Arrow)]) == 1


def test_the_root_of_a_tree_has_no_delete_button() -> None:
    document = drawn(StructureKind.TREE, "1, 2")
    assert StructureOp.DELETE not in offered(
        document, by_label(document, StructureKind.TREE, "1").id
    )


def test_a_tree_with_a_cycle_or_two_parents_is_left_alone() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3")
    two, three = (by_label(document, StructureKind.TREE, label) for label in "23")
    extra = link(two, three, Style())  # 3 now has two parents
    crossed = document.with_elements({extra.id: extra})
    assert read(crossed, by_label(crossed, StructureKind.TREE, "1").id) is None
    assert (
        edit(crossed, by_label(crossed, StructureKind.TREE, "1").id, StructureOp.ADD_LEFT) is None
    )


def test_a_tree_with_a_missing_link_is_two_trees() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3")
    arrow = next(e for e in document.ordered() if isinstance(e, Arrow))
    broken = document.with_elements({arrow.id: None})
    root = read(broken, by_label(broken, StructureKind.TREE, "1").id)
    assert root is not None and len(root.nodes) == 2
    lone = read(broken, by_label(broken, StructureKind.TREE, "2").id)
    assert lone is not None and len(lone.nodes) == 1


def test_a_child_is_added_below_its_parent_on_its_side_and_nothing_moves() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3")
    parent = by_label(document, StructureKind.TREE, "2")
    for op, side in ((StructureOp.ADD_LEFT, -1), (StructureOp.ADD_RIGHT, 1)):
        after, result = run(document, parent.id, op)
        assert_nothing_moved(document, after)
        new = after.get(result.focus or "")
        assert isinstance(new, Ellipse) and new.label == ""
        assert (new.center.x - parent.center.x) * side > 0
        assert new.y > parent.y + parent.height
        assert (new.width, new.height) == (parent.width, parent.height)
        assert_no_overlap(after, new)


def test_a_new_tree_child_finds_free_space_outward_and_then_lower() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3")
    parent = by_label(document, StructureKind.TREE, "3")
    blocker = commands.make_shape(
        ShapeKind.RECTANGLE,
        Rect(parent.x + 0.8 * parent.width, parent.y + parent.height + 40, 60, 60),
        Style(),
    )
    crowded = document.with_elements({blocker.id: blocker})
    after, result = run(crowded, parent.id, StructureOp.ADD_RIGHT)
    new = after.get(result.focus or "")
    assert isinstance(new, Ellipse)
    assert new.center.x > parent.center.x
    assert_no_overlap(after, new)


def test_deleting_a_tree_node_removes_its_subtree_and_arrows_and_moves_nothing() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3, 4, 5, 6, 7")
    after, _ = run(document, by_label(document, StructureKind.TREE, "2").id, StructureOp.DELETE)
    assert sorted(n.label for n in nodes(after, StructureKind.TREE)) == ["1", "3", "6", "7"]
    assert len([e for e in after.ordered() if isinstance(e, Arrow)]) == 3
    assert_nothing_moved(document, after)


# Graphs


def test_a_new_graph_node_continues_the_naming_and_links_to_its_neighbour() -> None:
    document = drawn(StructureKind.GRAPH, "A-B")
    after, result = run(
        document, by_label(document, StructureKind.GRAPH, "B").id, StructureOp.ADD_NEIGHBOUR
    )
    assert sorted(n.label for n in nodes(after, StructureKind.GRAPH)) == ["A", "B", "C"]
    assert len([e for e in after.ordered() if isinstance(e, Arrow)]) == 2
    new = after.get(result.focus or "")
    assert isinstance(new, Ellipse) and new.label == "C"


def test_numbered_graphs_get_the_next_number() -> None:
    document = drawn(StructureKind.GRAPH, "1-2, 2-3")
    after, _ = run(
        document, by_label(document, StructureKind.GRAPH, "3").id, StructureOp.ADD_NEIGHBOUR
    )
    assert "4" in {n.label for n in nodes(after, StructureKind.GRAPH)}


def test_a_new_node_in_a_directed_graph_gets_a_directed_edge() -> None:
    document = drawn(StructureKind.GRAPH, "A->B, B->C")
    after, _ = run(
        document, by_label(document, StructureKind.GRAPH, "C").id, StructureOp.ADD_NEIGHBOUR
    )
    arrows = [e for e in after.ordered() if isinstance(e, Arrow)]
    assert all(a.style.end_head == Arrowhead.ARROW for a in arrows)


def test_deleting_a_graph_node_removes_its_edges_and_keeps_the_rest() -> None:
    document = drawn(StructureKind.GRAPH, "A-B:1, B-C:2, C-D:3")
    after, _ = run(document, by_label(document, StructureKind.GRAPH, "B").id, StructureOp.DELETE)
    assert sorted(n.label for n in nodes(after, StructureKind.GRAPH)) == ["A", "C", "D"]
    remaining = [e for e in after.ordered() if isinstance(e, Arrow)]
    assert [a.label for a in remaining] == ["3"]


def test_a_single_graph_node_can_be_deleted_and_nothing_is_selected_after() -> None:
    document = drawn(StructureKind.GRAPH, "A")
    only = nodes(document, StructureKind.GRAPH)[0]
    assert offered(document, only.id) == {StructureOp.ADD_NEIGHBOUR, StructureOp.DELETE}
    after, result = run(document, only.id, StructureOp.DELETE)
    assert len(after) == 0 and result.select == ()


# Buttons


def test_every_button_is_on_a_node_of_its_own_structure() -> None:
    for kind in StructureKind:
        document = drawn(kind, EXAMPLES[kind])
        node = nodes(document, kind)[0]
        reading = read(document, node.id)
        assert reading is not None
        found = controls(reading)
        assert found, kind
        assert all(isinstance(c, Control) and c.node_id in document.elements for c in found)


def test_an_op_the_node_does_not_offer_is_refused() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2")
    cell = nodes(document, StructureKind.ARRAY)[0]
    assert edit(document, cell.id, StructureOp.ADD_LEFT) is None
    assert edit(document, "missing", StructureOp.DELETE) is None


def test_a_structure_is_still_editable_after_saving_and_loading() -> None:
    document = drawn(StructureKind.TREE, "1, 2, 3")
    restored = document_from_dict(json.loads(json.dumps(document_to_dict(document))))
    root = by_label(restored, StructureKind.TREE, "1")
    after, _ = run(restored, by_label(restored, StructureKind.TREE, "3").id, StructureOp.ADD_LEFT)
    assert root.structure == "tree"
    assert len(nodes(after, StructureKind.TREE)) == 4


def test_a_duplicated_structure_is_edited_on_its_own() -> None:
    document = drawn(StructureKind.ARRAY, "1, 2")
    changes, new_ids = duplicate(document, [e.id for e in document.ordered()])
    both = document.with_elements(changes)
    copies = [both.elements[i] for i in new_ids if both.elements[i].structure]
    original_count = len(nodes(document, StructureKind.ARRAY))
    after, _ = run(both, copies[0].id, StructureOp.INSERT_AFTER)
    assert len(nodes(after, StructureKind.ARRAY)) == original_count * 2 + 1
    untouched = {e.id for e in document.ordered()}
    assert untouched <= set(after.elements)


# Helpers for the free (node-based) structures


def assert_nothing_moved(
    before: Document, after: Document, *, except_ids: Collection[str] = ()
) -> None:
    """Every element that is still there is where it was (but `except_ids`, which may only
    move on purpose)."""
    for old in before.ordered():
        new = after.get(old.id)
        if new is None or old.id in except_ids or isinstance(old, Arrow):
            continue
        assert (new.x, new.y) == (old.x, old.y), old


def assert_no_overlap(document: Document, new: Element) -> None:
    for other in document.ordered():
        if other.id != new.id and isinstance(other, Rectangle | Ellipse | Text):
            assert not element_bounds(new).intersects(element_bounds(other)), other


def arrows_of(document: Document) -> list[Arrow]:
    return [e for e in document.ordered() if isinstance(e, Arrow)]


def chain_labels(document: Document, kind: StructureKind) -> list[str]:
    """The list as it is read back from its arrows, wherever its nodes are."""
    reading = read(document, nodes(document, kind)[0].id)
    assert reading is not None
    return cast(list[str], reading.model)


def marker_of(document: Document, *, right: bool) -> Rectangle:
    markers = [e for e in document.ordered() if isinstance(e, Rectangle) and e.label == "null"]
    return max(markers, key=lambda m: m.x) if right else min(markers, key=lambda m: m.x)


def head_group(document: Document) -> tuple[Rectangle | Ellipse, Text]:
    caption = next(e for e in document.ordered() if isinstance(e, Text) and e.text == "head")
    holder = next(
        n
        for n in document.ordered()
        if isinstance(n, Rectangle) and n.group_ids and n.group_ids == caption.group_ids
    )
    return holder, caption


# Node structures are free


def test_a_list_is_read_by_following_its_arrows_not_by_position() -> None:
    document = drawn(StructureKind.LINKED_LIST, "a -> b -> c")
    middle = by_label(document, StructureKind.LINKED_LIST, "b")
    first = by_label(document, StructureKind.LINKED_LIST, "a")
    moved = document.with_elements(
        {middle.id: replace(middle, x=first.x - 500), first.id: replace(first, y=300)}
    )
    assert chain_labels(moved, StructureKind.LINKED_LIST) == ["a", "b", "c"]
    for label in "abc":
        reading = read(moved, by_label(moved, StructureKind.LINKED_LIST, label).id)
        assert reading is not None and reading.model == ["a", "b", "c"]


def test_a_list_that_is_not_a_simple_chain_is_not_read() -> None:
    document = drawn(StructureKind.LINKED_LIST, "a, b, c")
    a, c = (by_label(document, StructureKind.LINKED_LIST, label) for label in "ac")
    forked = document.with_elements({(x := link(a, c, Style())).id: x})
    assert read(forked, a.id) is None
    ring = document.with_elements({(y := link(c, a, Style())).id: y})
    assert read(ring, a.id) is None


def test_old_documents_with_a_grouped_structure_are_still_read_and_edited() -> None:
    for kind, text, label in (
        (StructureKind.TREE, "1, 2, 3", "3"),
        (StructureKind.GRAPH, "A-B, B-C", "B"),
        (StructureKind.LINKED_LIST, "1, 2, 3", "2"),
        (StructureKind.DOUBLY_LINKED_LIST, "1, 2", "1"),
    ):
        grouped = Document.of(replace(e, group_ids=("old",)) for e in build(kind, text, BASE))
        node = by_label(grouped, kind, label)
        reading = read(grouped, node.id)
        assert reading is not None, kind
        assert len(reading.nodes) == len(nodes(grouped, kind))
        op = {
            StructureKind.TREE: StructureOp.ADD_LEFT,
            StructureKind.GRAPH: StructureOp.ADD_NEIGHBOUR,
        }.get(kind, StructureOp.INSERT_AFTER)
        after, _ = run(grouped, node.id, op)
        assert len(nodes(after, kind)) == len(nodes(grouped, kind)) + 1


def test_a_node_of_a_free_structure_is_read_from_any_of_its_nodes() -> None:
    document = drawn(StructureKind.GRAPH, "A-B, B-C, D")
    reading = read(document, by_label(document, StructureKind.GRAPH, "A").id)
    assert reading is not None
    assert sorted(n.label for n in reading.nodes) == ["A", "B", "C"]  # D is its own graph
    lone = read(document, by_label(document, StructureKind.GRAPH, "D").id)
    assert lone is not None and [n.label for n in lone.nodes] == ["D"]


def test_structures_of_different_kinds_do_not_join_through_an_arrow() -> None:
    tree = drawn(StructureKind.TREE, "1, 2")
    graph = Document.of(build(StructureKind.GRAPH, "A-B", BASE))
    both = tree.with_elements({e.id: e for e in graph.ordered()})
    bridge = link(
        by_label(both, StructureKind.TREE, "2"), by_label(both, StructureKind.GRAPH, "A"), Style()
    )
    joined = both.with_elements({bridge.id: bridge})
    reading = read(joined, by_label(joined, StructureKind.TREE, "1").id)
    assert reading is not None and len(reading.nodes) == 2


@pytest.mark.parametrize(
    ("kind", "text", "label", "op"),
    [
        (StructureKind.TREE, "1, 2, 3", "3", StructureOp.ADD_LEFT),
        (StructureKind.TREE, "1, 2, 3", "2", StructureOp.DELETE),
        (StructureKind.GRAPH, "A-B, B-C, C-A", "A", StructureOp.ADD_NEIGHBOUR),
        (StructureKind.GRAPH, "A-B, B-C, C-A", "B", StructureOp.DELETE),
        (StructureKind.GRAPH, "A", "A", StructureOp.ADD_NEIGHBOUR),
        (StructureKind.LINKED_LIST, "1, 2, 3", "1", StructureOp.INSERT_AFTER),
        (StructureKind.LINKED_LIST, "1, 2, 3", "2", StructureOp.INSERT_AFTER),
        (StructureKind.LINKED_LIST, "1, 2, 3", "1", StructureOp.INSERT_BEFORE),
        (StructureKind.LINKED_LIST, "1, 2, 3", "1", StructureOp.DELETE),
        (StructureKind.LINKED_LIST, "1, 2, 3", "2", StructureOp.DELETE),
        (StructureKind.LINKED_LIST, "1, 2, 3", "3", StructureOp.DELETE),
        (StructureKind.DOUBLY_LINKED_LIST, "1, 2, 3", "3", StructureOp.INSERT_AFTER),
        (StructureKind.DOUBLY_LINKED_LIST, "1, 2, 3", "1", StructureOp.INSERT_BEFORE),
        (StructureKind.DOUBLY_LINKED_LIST, "1, 2, 3", "1", StructureOp.DELETE),
    ],
)
def test_no_other_node_moves_and_the_new_node_is_in_free_space(
    kind: StructureKind, text: str, label: str, op: StructureOp
) -> None:
    document = drawn(kind, text)
    markers = {e.id for e in document.ordered() if isinstance(e, Rectangle) and e.label == "null"}
    captions = {e.id for e in document.ordered() if isinstance(e, Text)}  # "head" follows the head
    after, result = run(document, by_label(document, kind, label).id, op)
    assert_nothing_moved(document, after, except_ids=markers | captions)
    shifted = [
        i
        for i in markers & set(after.elements)
        if (after.elements[i].x, after.elements[i].y)
        != (document.elements[i].x, document.elements[i].y)
    ]
    assert len(shifted) <= 1  # a null marker may make way, nothing else
    if result.focus is not None:
        new = after.get(result.focus)
        assert new is not None and result.select == (result.focus,)
        assert_no_overlap(after, new)
    else:
        assert result.select == ()


def test_inserting_at_the_tail_puts_the_node_where_null_was_and_only_null_shifts() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2, 3")
    tail = by_label(document, StructureKind.LINKED_LIST, "3")
    null = marker_of(document, right=True)
    after, result = run(document, tail.id, StructureOp.INSERT_AFTER)
    new = after.get(result.focus or "")
    assert new is not None
    assert (new.x, new.y) == (null.x, tail.y)
    shifted = after.get(null.id)
    assert shifted is not None and shifted.x > null.x and shifted.y == null.y
    assert shifted.x >= new.x + new.width
    assert_nothing_moved(document, after, except_ids={null.id})
    assert chain_labels(after, StructureKind.LINKED_LIST) == ["1", "2", "3", ""]
    # the new node points at null, and the tail at the new node
    ends = {
        (a.start_binding.element_id, a.end_binding.element_id)
        for a in arrows_of(after)
        if a.start_binding and a.end_binding
    }
    assert (tail.id, new.id) in ends and (new.id, null.id) in ends
    assert (tail.id, null.id) not in ends


def test_the_tail_spot_taken_by_something_else_uses_free_space_and_leaves_null_alone() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2")
    tail = by_label(document, StructureKind.LINKED_LIST, "2")
    null = marker_of(document, right=True)
    blocker = commands.make_shape(
        ShapeKind.RECTANGLE, Rect(null.x + null.width + 8, tail.y - 10, 120, 120), Style()
    )
    crowded = document.with_elements({blocker.id: blocker})
    after, result = run(crowded, tail.id, StructureOp.INSERT_AFTER)
    new = after.get(result.focus or "")
    assert new is not None
    assert_no_overlap(after, new)
    assert_nothing_moved(crowded, after)
    assert chain_labels(after, StructureKind.LINKED_LIST) == ["1", "2", ""]


def test_inserting_in_the_middle_goes_below_the_gap_and_rewires_the_arrows() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2, 3")
    one, two = (by_label(document, StructureKind.LINKED_LIST, label) for label in "12")
    after, result = run(document, one.id, StructureOp.INSERT_AFTER)
    new = after.get(result.focus or "")
    assert new is not None
    middle = (one.center.x + two.center.x) / 2
    assert new.center.x == pytest.approx(middle)
    assert new.y > one.y + one.height
    assert chain_labels(after, StructureKind.LINKED_LIST) == ["1", "", "2", "3"]
    assert len(arrows_of(after)) == len(arrows_of(document)) + 1
    assert_nothing_moved(document, after)
    for arrow in arrows_of(after):  # every arrow still ends on its shapes
        assert arrow.start_binding and arrow.end_binding
        assert after.get(arrow.start_binding.element_id) and after.get(arrow.end_binding.element_id)


def test_the_new_arrows_copy_the_style_of_the_one_they_replace() -> None:
    document = drawn(StructureKind.DOUBLY_LINKED_LIST, "1, 2")
    after, _ = run(
        document,
        by_label(document, StructureKind.DOUBLY_LINKED_LIST, "1").id,
        StructureOp.INSERT_AFTER,
    )
    assert {a.style for a in arrows_of(after)} == {a.style for a in arrows_of(document)}


def test_inserting_before_the_head_moves_the_caption_and_the_left_null_in_a_doubly_list() -> None:
    document = drawn(StructureKind.DOUBLY_LINKED_LIST, "1, 2")
    head = by_label(document, StructureKind.DOUBLY_LINKED_LIST, "1")
    left = marker_of(document, right=False)
    after, result = run(document, head.id, StructureOp.INSERT_BEFORE)
    new = after.get(result.focus or "")
    assert new is not None
    assert new.x < head.x
    shifted = after.get(left.id)
    assert shifted is not None and shifted.x < left.x
    assert chain_labels(after, StructureKind.DOUBLY_LINKED_LIST) == ["", "1", "2"]
    holder, caption = head_group(after)
    assert holder.id == new.id
    assert caption.x == pytest.approx(new.x)
    assert not after.elements[head.id].group_ids  # the old head let go of the caption
    assert_nothing_moved(document, after, except_ids={left.id, caption.id})


def test_deleting_in_a_list_retargets_the_arrow_that_pointed_at_it() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2, 3")
    one, two, three = (by_label(document, StructureKind.LINKED_LIST, label) for label in "123")
    after, _ = run(document, two.id, StructureOp.DELETE)
    assert two.id not in after.elements
    assert chain_labels(after, StructureKind.LINKED_LIST) == ["1", "3"]
    incoming = next(
        a for a in arrows_of(after) if a.start_binding and a.start_binding.element_id == one.id
    )
    assert incoming.end_binding is not None and incoming.end_binding.element_id == three.id
    assert len(arrows_of(after)) == len(arrows_of(document)) - 1
    assert_nothing_moved(document, after)
    # the arrow was redrawn to end on the new target, not left where it was
    end = world_points(incoming)[-1]
    assert element_bounds(three).inflated(12).contains(end)


def test_deleting_the_tail_points_the_previous_node_at_null() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2")
    one, two = (by_label(document, StructureKind.LINKED_LIST, label) for label in "12")
    null = marker_of(document, right=True)
    after, _ = run(document, two.id, StructureOp.DELETE)
    arrow = next(
        a for a in arrows_of(after) if a.start_binding and a.start_binding.element_id == one.id
    )
    assert arrow.end_binding is not None and arrow.end_binding.element_id == null.id


def test_deleting_the_head_hands_the_caption_to_the_next_node() -> None:
    document = drawn(StructureKind.LINKED_LIST, "1, 2, 3")
    head, two = (by_label(document, StructureKind.LINKED_LIST, label) for label in "12")
    after, _ = run(document, head.id, StructureOp.DELETE)
    holder, caption = head_group(after)
    assert holder.id == two.id and caption.x == pytest.approx(two.x)
    assert_nothing_moved(document, after, except_ids={head.id, caption.id})


def test_deleting_the_head_of_a_doubly_list_points_the_left_null_at_the_next_node() -> None:
    document = drawn(StructureKind.DOUBLY_LINKED_LIST, "1, 2")
    head, two = (by_label(document, StructureKind.DOUBLY_LINKED_LIST, label) for label in "12")
    left = marker_of(document, right=False)
    after, _ = run(document, head.id, StructureOp.DELETE)
    arrow = next(
        a for a in arrows_of(after) if a.start_binding and a.start_binding.element_id == left.id
    )
    assert arrow.end_binding is not None and arrow.end_binding.element_id == two.id
    assert chain_labels(after, StructureKind.DOUBLY_LINKED_LIST) == ["2"]


def test_deleting_a_graph_node_removes_every_edge_touching_it_and_moves_nothing() -> None:
    document = drawn(StructureKind.GRAPH, "A-B, B-C, C-A, A-D")
    a = by_label(document, StructureKind.GRAPH, "A")
    after, _ = run(document, a.id, StructureOp.DELETE)
    assert sorted(n.label for n in nodes(after, StructureKind.GRAPH)) == ["B", "C", "D"]
    assert len(arrows_of(after)) == 1
    assert_nothing_moved(document, after)


def test_a_new_graph_node_goes_away_from_the_rest_of_the_graph() -> None:
    document = drawn(StructureKind.GRAPH, "A-B, B-C, C-A")
    a = by_label(document, StructureKind.GRAPH, "A")
    reading = read(document, a.id)
    assert reading is not None
    cx = sum(n.center.x for n in reading.nodes) / 3
    cy = sum(n.center.y for n in reading.nodes) / 3
    after, result = run(document, a.id, StructureOp.ADD_NEIGHBOUR)
    new = after.get(result.focus or "")
    assert new is not None
    away = (a.center.x - cx) * (new.center.x - a.center.x) + (a.center.y - cy) * (
        new.center.y - a.center.y
    )
    assert away > 0
    assert (new.width, new.height) == (a.width, a.height)
    assert_no_overlap(after, new)
    assert_nothing_moved(document, after)


def test_a_graph_of_one_node_grows_to_the_right() -> None:
    document = drawn(StructureKind.GRAPH, "A")
    only = nodes(document, StructureKind.GRAPH)[0]
    after, result = run(document, only.id, StructureOp.ADD_NEIGHBOUR)
    new = after.get(result.focus or "")
    assert new is not None and new.x > only.x + only.width and new.y == pytest.approx(only.y)


# Nodes on their own


def test_a_lone_node_is_a_graph_of_one_that_grows_and_shrinks() -> None:
    document = drawn(StructureKind.NODE, "")
    node = nodes(document, StructureKind.NODE)[0]
    assert offered(document, node.id) == {StructureOp.ADD_NEIGHBOUR, StructureOp.DELETE}
    grown, result = run(document, node.id, StructureOp.ADD_NEIGHBOUR)
    assert len(nodes(grown, StructureKind.NODE)) == 2
    new = grown.get(result.focus or "")
    assert isinstance(new, Ellipse) and new.label == "1"  # a blank label does not count
    removed, _ = run(grown, node.id, StructureOp.DELETE)
    assert [n.id for n in nodes(removed, StructureKind.NODE)] == [new.id]


def test_connecting_a_lone_node_to_a_graph_joins_it() -> None:
    graph = drawn(StructureKind.GRAPH, "A-B")
    lone = Document.of(build(StructureKind.NODE, "Z", BASE))
    both = graph.with_elements({e.id: e for e in lone.ordered()})
    z = by_label(both, StructureKind.GRAPH, "Z")
    arrow = link(by_label(both, StructureKind.GRAPH, "B"), z, Style())
    joined = both.with_elements({arrow.id: arrow})
    reading = read(joined, z.id)
    assert reading is not None
    assert sorted(n.label for n in reading.nodes) == ["A", "B", "Z"]


# Maps


def test_a_map_is_read_back_as_rows() -> None:
    document = drawn(StructureKind.MAP, "apple: 3, pear: 5")
    reading = read(document, nodes(document, StructureKind.MAP)[0].id)
    assert reading is not None and reading.model == [["apple", "3"], ["pear", "5"]]
    from_value = read(document, by_label(document, StructureKind.MAP, "5").id)
    assert from_value is not None and from_value.model == reading.model


def test_a_map_offers_insert_on_values_and_delete_on_keys() -> None:
    document = drawn(StructureKind.MAP, "a: 1, b: 2")
    assert offered(document, by_label(document, StructureKind.MAP, "1").id) == {
        StructureOp.INSERT_AFTER
    }
    assert offered(document, by_label(document, StructureKind.MAP, "a").id) == {StructureOp.DELETE}


def test_inserting_a_map_row_adds_it_below_and_focuses_its_key() -> None:
    document = drawn(StructureKind.MAP, "a: 1, b: 2")
    top_left = min(nodes(document, StructureKind.MAP), key=lambda n: (n.x, n.y))
    after, result = run(
        document, by_label(document, StructureKind.MAP, "1").id, StructureOp.INSERT_AFTER
    )
    reading = read(after, nodes(after, StructureKind.MAP)[0].id)
    assert reading is not None and reading.model == [["a", "1"], ["", ""], ["b", "2"]]
    focus = after.get(result.focus or "")
    assert isinstance(focus, Rectangle) and focus.label == "" and focus.x == top_left.x
    again = min(nodes(after, StructureKind.MAP), key=lambda n: (n.x, n.y))
    assert (again.x, again.y) == pytest.approx((top_left.x, top_left.y))
    assert {e.group_ids for e in result.add} == {top_left.group_ids}


def test_deleting_a_map_row_and_the_last_row_cannot_go() -> None:
    document = drawn(StructureKind.MAP, "a: 1, b: 2")
    after, _ = run(document, by_label(document, StructureKind.MAP, "a").id, StructureOp.DELETE)
    reading = read(after, nodes(after, StructureKind.MAP)[0].id)
    assert reading is not None and reading.model == [["b", "2"]]
    only = nodes(after, StructureKind.MAP)[0]
    assert StructureOp.DELETE not in offered(after, only.id)


def test_the_map_limit_stops_row_inserts() -> None:
    text = ", ".join(f"k{i}: {i}" for i in range(MAX_ITEMS))
    document = drawn(StructureKind.MAP, text)
    value = by_label(document, StructureKind.MAP, "0")
    assert StructureOp.INSERT_AFTER not in offered(document, value.id)


def test_a_map_row_added_from_a_value_keeps_the_keys_filled() -> None:
    document = drawn(StructureKind.MAP, "a: 1, b: 2")
    key_fill = by_label(document, StructureKind.MAP, "a").style.fill_color
    after, _ = run(
        document, by_label(document, StructureKind.MAP, "1").id, StructureOp.INSERT_AFTER
    )
    assert by_label(after, StructureKind.MAP, "a").style.fill_color == key_fill
    assert by_label(after, StructureKind.MAP, "b").style.fill_color == key_fill
