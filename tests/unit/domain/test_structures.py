import pytest

from schemeup.domain.binding import bound_endpoint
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
from schemeup.domain.geometry import Point
from schemeup.domain.structures import (
    MAX_ITEMS,
    StructureError,
    StructureKind,
    _circle_size,
    build,
    parse,
    recentered,
)
from schemeup.domain.style import TRANSPARENT, Arrowhead, Style

BASE = Style()


def made(kind: StructureKind, text: str) -> list[Element]:
    return build(kind, text, BASE)


def labelled(elements: list[Element]) -> dict[str, Rectangle | Ellipse]:
    return {e.label: e for e in elements if isinstance(e, Rectangle | Ellipse) and e.label}


def arrows(elements: list[Element]) -> list[Arrow]:
    return [e for e in elements if isinstance(e, Arrow)]


def captions(elements: list[Element]) -> list[str]:
    return [e.text for e in elements if isinstance(e, Text)]


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        (StructureKind.ARRAY, "1, 2, 3"),
        (StructureKind.MATRIX, "1 2; 3 4"),
        (StructureKind.STACK, "1, 2"),
        (StructureKind.QUEUE, "1, 2"),
        (StructureKind.MAP, "a: 1, b: 2"),
    ],
)
def test_everything_in_a_cell_structure_moves_together(kind: StructureKind, text: str) -> None:
    groups = {e.group_ids for e in made(kind, text)}
    assert len(groups) == 1 and len(next(iter(groups))) == 1


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        (StructureKind.TREE, "1, 2, 3"),
        (StructureKind.GRAPH, "A-B, B-C"),
        (StructureKind.NODE, ""),
        (StructureKind.LINKED_LIST, "1, 2, 3"),
        (StructureKind.DOUBLY_LINKED_LIST, "1, 2, 3"),
    ],
)
def test_the_nodes_of_a_node_structure_are_loose(kind: StructureKind, text: str) -> None:
    elements = made(kind, text)
    loose = [e for e in elements if not e.group_ids]
    assert any(e.structure for e in loose)
    assert all(not e.group_ids for e in elements if isinstance(e, Arrow))
    for element in elements:
        if element.group_ids:  # only the head of a list and its caption
            assert isinstance(element, Text | Rectangle) and kind.value.endswith("linked-list")


def test_the_head_caption_is_grouped_with_the_first_node_alone() -> None:
    elements = made(StructureKind.LINKED_LIST, "1, 2, 3")
    grouped = [e for e in elements if e.group_ids]
    assert len(grouped) == 2
    assert {type(e) for e in grouped} == {Rectangle, Text}
    assert {e.group_ids for e in grouped} == {grouped[0].group_ids}
    first = next(e for e in grouped if isinstance(e, Rectangle))
    assert first.label == "1"


def test_an_array_is_a_row_of_cells_with_their_indices() -> None:
    elements = made(StructureKind.ARRAY, "3, 1, 4")
    cells = [e for e in elements if isinstance(e, Rectangle)]
    assert [c.label for c in cells] == ["3", "1", "4"]
    assert cells[1].x == pytest.approx(cells[0].x + cells[0].width)  # cells touch
    assert len({c.y for c in cells}) == 1
    assert captions(elements) == ["0", "1", "2"]


def test_wide_values_widen_every_cell_equally() -> None:
    narrow = [e for e in made(StructureKind.ARRAY, "1, 2") if isinstance(e, Rectangle)]
    wide = [e for e in made(StructureKind.ARRAY, "1, hello") if isinstance(e, Rectangle)]
    assert wide[0].width > narrow[0].width
    assert wide[0].width == wide[1].width


def test_a_matrix_has_rows_columns_and_pads_short_rows() -> None:
    elements = made(StructureKind.MATRIX, "1 2 3; 4 5")
    cells = [e for e in elements if isinstance(e, Rectangle)]
    assert len(cells) == 6
    assert sorted(c.label for c in cells) == ["", "1", "2", "3", "4", "5"]
    assert captions(elements) == ["0", "1", "0", "1", "2"]  # the rows, then the columns


def test_a_linked_list_chains_its_nodes_to_null() -> None:
    elements = made(StructureKind.LINKED_LIST, "1 -> 2 -> 3")
    nodes = labelled(elements)
    assert set(nodes) == {"1", "2", "3", "null"}
    ends = [
        (a.start_binding.element_id, a.end_binding.element_id)
        for a in arrows(elements)
        if a.start_binding and a.end_binding
    ]
    assert ends == [
        (nodes["1"].id, nodes["2"].id),
        (nodes["2"].id, nodes["3"].id),
        (nodes["3"].id, nodes["null"].id),
    ]
    assert "head" in captions(elements)


def test_a_doubly_linked_list_points_both_ways_and_ends_in_null_twice() -> None:
    elements = made(StructureKind.DOUBLY_LINKED_LIST, "1, 2")
    links = arrows(elements)
    assert len(links) == 3
    assert all(
        a.style.start_head == Arrowhead.ARROW and a.style.end_head == Arrowhead.ARROW for a in links
    )
    nulls = [e for e in elements if isinstance(e, Rectangle) and e.label == "null"]
    assert len(nulls) == 2


def test_arrows_start_and_end_on_the_shapes_they_are_bound_to() -> None:
    elements = made(StructureKind.LINKED_LIST, "a, b")
    document = Document.of(elements)
    for arrow in arrows(elements):
        assert arrow.start_binding is not None and arrow.end_binding is not None
        source = document.get(arrow.start_binding.element_id)
        target = document.get(arrow.end_binding.element_id)
        assert source is not None and target is not None
        start, end = world_points(arrow)[0], world_points(arrow)[-1]
        expected_start = bound_endpoint(source, arrow.start_binding, target.center)
        expected_end = bound_endpoint(target, arrow.end_binding, source.center)
        assert start.distance_to(expected_start) < 1e-6
        assert end.distance_to(expected_end) < 1e-6


def test_the_first_value_is_at_the_bottom_of_a_stack() -> None:
    elements = made(StructureKind.STACK, "1, 2, 3")
    cells = labelled(elements)
    assert cells["1"].y > cells["2"].y > cells["3"].y
    assert len({c.x for c in cells.values()}) == 1
    assert "top" in captions(elements)


def test_a_queue_names_its_front_and_back() -> None:
    assert captions(made(StructureKind.QUEUE, "1, 2, 3")) == ["front", "back"]
    assert captions(made(StructureKind.QUEUE, "7")) == ["front / back"]


def test_a_tree_follows_the_level_order_list() -> None:
    elements = made(StructureKind.TREE, "1, 2, 3, null, 4")
    nodes = labelled(elements)
    assert set(nodes) == {"1", "2", "3", "4"}
    assert len(arrows(elements)) == 3  # 1-2, 1-3, 2-4
    assert nodes["1"].y < nodes["2"].y < nodes["4"].y
    assert nodes["2"].y == nodes["3"].y
    assert nodes["2"].x < nodes["1"].x < nodes["3"].x  # left child, parent, right child
    assert nodes["2"].x < nodes["4"].x < nodes["1"].x  # 4 is the right child of 2


def test_tree_links_are_plain_lines_between_circles() -> None:
    elements = made(StructureKind.TREE, "1, 2")
    assert all(isinstance(e, Ellipse | Arrow) for e in elements)
    link = arrows(elements)[0]
    assert link.style.start_head == Arrowhead.NONE
    assert link.style.end_head == Arrowhead.NONE


def test_a_tree_needs_a_root() -> None:
    with pytest.raises(StructureError, match="root"):
        made(StructureKind.TREE, "null, 1, 2")


def test_an_undirected_graph_has_headless_edges() -> None:
    elements = made(StructureKind.GRAPH, "A-B, B-C, C-A")
    assert set(labelled(elements)) == {"A", "B", "C"}
    links = arrows(elements)
    assert len(links) == 3
    assert all(a.style.end_head == Arrowhead.NONE for a in links)


def test_directed_and_weighted_edges() -> None:
    directed, weighted = arrows(made(StructureKind.GRAPH, "A->B, B-C:5"))
    assert directed.style.end_head == Arrowhead.ARROW
    assert weighted.label == "5"
    assert weighted.style.end_head == Arrowhead.NONE


def test_a_lone_name_is_a_node_without_edges() -> None:
    elements = made(StructureKind.GRAPH, "A-B, Z")
    assert set(labelled(elements)) == {"A", "B", "Z"}
    assert len(arrows(elements)) == 1


def test_graph_nodes_do_not_overlap() -> None:
    elements = made(StructureKind.GRAPH, "1-2, 2-3, 3-4, 4-5, 5-6, 6-1")
    boxes = [element_bounds(n) for n in labelled(elements).values()]
    assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[i + 1 :])


@pytest.mark.parametrize("kind", [k for k in StructureKind if k is not StructureKind.NODE])
def test_empty_input_explains_itself(kind: StructureKind) -> None:
    with pytest.raises(StructureError, match="type some values"):
        made(kind, "   ")


def test_too_many_items_are_refused_with_a_number() -> None:
    values = ", ".join(str(i) for i in range(MAX_ITEMS + 1))
    with pytest.raises(StructureError, match=str(MAX_ITEMS + 1)):
        made(StructureKind.ARRAY, values)


def test_a_structure_is_centered_where_it_is_asked_to_be() -> None:
    elements = recentered(made(StructureKind.ARRAY, "1, 2, 3, 4"), Point(500, 300))
    box = element_bounds(elements[0])
    for element in elements[1:]:
        box = box.union(element_bounds(element))
    assert box.center.x == pytest.approx(500)
    assert box.center.y == pytest.approx(300)


def test_the_users_colors_are_kept_when_they_chose_some() -> None:
    chosen = Style(stroke_color="#c92a2a")
    cells = [e for e in build(StructureKind.ARRAY, "1", chosen) if isinstance(e, Rectangle)]
    assert cells[0].style.stroke_color == "#c92a2a"
    default = [e for e in made(StructureKind.ARRAY, "1") if isinstance(e, Rectangle)]
    assert default[0].style.stroke_color != Style().stroke_color  # the app's blue pair


def test_a_node_is_one_empty_graph_node_as_big_as_one_with_a_short_label() -> None:
    elements = made(StructureKind.NODE, "")
    assert len(elements) == 1
    node = elements[0]
    assert isinstance(node, Ellipse) and node.label == "" and node.structure == "graph"
    assert node.width == node.height >= _circle_size(["00"], BASE.font_size)
    assert node.style.fill_color != Style().fill_color  # the blue node look


def test_a_node_can_be_labelled_and_a_long_label_makes_it_bigger() -> None:
    short = made(StructureKind.NODE, "7")[0]
    long = made(StructureKind.NODE, "a long label")[0]
    assert isinstance(short, Ellipse) and short.label == "7"
    assert isinstance(long, Ellipse) and long.label == "a long label"
    assert long.width > short.width


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("apple: 3, pear: 5", [["apple", "3"], ["pear", "5"]]),
        ("a = 1; b => 2, c -> 3", [["a", "1"], ["b", "2"], ["c", "3"]]),
        ("lonely, k:v", [["lonely", ""], ["k", "v"]]),
        ("key:", [["key", ""]]),
        (" , ,x:1,, ", [["x", "1"]]),
    ],
)
def test_map_entries_are_split_on_separators_and_pair_separators(
    text: str, expected: list[list[str]]
) -> None:
    assert parse(StructureKind.MAP, text) == expected


def test_a_map_is_two_columns_with_their_captions() -> None:
    elements = made(StructureKind.MAP, "apple: 3, fig: 100")
    cells = [e for e in elements if isinstance(e, Rectangle)]
    keys = [c for c in cells if c.x == 0]
    values = [c for c in cells if c.x > 0]
    assert [c.label for c in keys] == ["apple", "fig"]
    assert [c.label for c in values] == ["3", "100"]
    assert all(c.structure == "map" for c in cells)
    assert keys[1].y == pytest.approx(keys[0].y + keys[0].height)  # one row per entry
    assert values[0].x == pytest.approx(keys[0].width)  # touching the keys
    assert values[0].style.fill_color == TRANSPARENT != keys[0].style.fill_color
    assert values[0].style.stroke_color == keys[0].style.stroke_color
    assert captions(elements) == ["key", "value"]
    assert len({e.group_ids for e in elements}) == 1


def test_each_map_column_is_as_wide_as_its_own_longest_text() -> None:
    cells = [e for e in made(StructureKind.MAP, "a: long value here") if isinstance(e, Rectangle)]
    key, value = cells
    assert value.width > key.width


def test_map_entries_can_be_on_separate_lines() -> None:
    assert parse(StructureKind.MAP, "a: 1" + chr(10) + "b: 2") == [["a", "1"], ["b", "2"]]
