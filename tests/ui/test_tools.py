from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import Qt

from schemeup.application.editor import EditorSession
from schemeup.domain.elements import (
    Arrow,
    Diamond,
    Ellipse,
    Freedraw,
    Rectangle,
    Text,
    element_bounds,
    world_points,
)
from schemeup.ui.canvas.tools import ToolKind
from schemeup.ui.canvas.view import CanvasView
from tests.ui.conftest import press


def only(session: EditorSession, kind: type) -> Any:
    found = [e for e in session.document.ordered() if isinstance(e, kind)]
    assert len(found) == 1, found
    return found[0]


def test_drawing_shapes_with_the_tools(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    for tool, kind, (x, y) in (
        (ToolKind.RECTANGLE, Rectangle, (100, 100)),
        (ToolKind.DIAMOND, Diamond, (400, 100)),
        (ToolKind.ELLIPSE, Ellipse, (100, 400)),
    ):
        canvas.set_tool(tool)
        mouse.drag(x, y, x + 200, y + 100)
        bounds = element_bounds(only(session, kind))
        assert bounds.width == pytest.approx(200)
        assert bounds.height == pytest.approx(100)
    # After drawing, the tool goes back to selection and the new shape is selected.
    assert canvas.tool == ToolKind.SELECT
    assert len(session.selection) == 1


def test_shift_draws_a_square(canvas: CanvasView, session: EditorSession, mouse: Any) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 300, 160, Qt.KeyboardModifier.ShiftModifier)
    shape = only(session, Rectangle)
    assert shape.width == pytest.approx(shape.height)


def test_arrow_binds_to_the_shapes_it_connects(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 250, 200)
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(500, 100, 650, 200)
    canvas.set_tool(ToolKind.ARROW)
    mouse.drag(255, 150, 495, 150)
    arrow = only(session, Arrow)
    assert arrow.start_binding is not None
    assert arrow.end_binding is not None


def test_freedraw_keeps_the_tool_active(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    canvas.set_tool(ToolKind.DRAW)
    mouse.drag(100, 100, 300, 180)
    assert len(only(session, Freedraw).points) > 3
    assert canvas.tool == ToolKind.DRAW


def test_double_click_inside_a_shape_types_its_label(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 300, 200)
    mouse.double_click(200, 150)
    assert canvas.text_editor.isVisible()
    canvas.text_editor.insertPlainText("API")
    canvas.text_editor.commit()
    assert only(session, Rectangle).label == "API"


def test_double_click_on_empty_canvas_creates_text(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    mouse.double_click(400, 300)
    canvas.text_editor.insertPlainText("meeting notes")
    canvas.text_editor.commit()
    text = only(session, Text)
    assert text.text == "meeting notes"
    assert text.width > 0


def test_empty_text_is_discarded(canvas: CanvasView, session: EditorSession, mouse: Any) -> None:
    mouse.double_click(400, 300)
    canvas.text_editor.commit()
    assert len(session.document) == 0


def test_move_selection_by_dragging_and_undo(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 300, 200)
    before = element_bounds(only(session, Rectangle))
    mouse.drag(100, 150, 160, 190)  # grab the left edge
    after = element_bounds(only(session, Rectangle))
    assert after.left - before.left == pytest.approx(60)
    session.undo()
    assert element_bounds(only(session, Rectangle)) == before


def test_rubber_band_selects_enclosed_elements(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    for x in (100, 300):
        canvas.set_tool(ToolKind.ELLIPSE)
        mouse.drag(x, 100, x + 100, 200)
    session.select(())
    mouse.drag(50, 50, 450, 260)
    assert len(session.selection) == 2


def test_eraser_removes_what_it_touches(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 300, 200)
    canvas.set_tool(ToolKind.ERASER)
    mouse.drag(80, 150, 120, 150)
    assert len(session.document) == 0


def test_copy_paste_and_duplicate(canvas: CanvasView, session: EditorSession, mouse: Any) -> None:
    canvas.set_tool(ToolKind.DIAMOND)
    mouse.drag(100, 100, 200, 200)
    canvas.copy()
    canvas.paste()
    assert len(session.document) == 2
    session.duplicate_selection()
    assert len(session.document) == 3
    assert len({e.id for e in session.document.ordered()}) == 3


def test_resize_handle_scales_the_shape(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 300, 200)
    corner = canvas.camera.to_screen(element_bounds(only(session, Rectangle)).corners()[2])
    # The handle sits 4 px outside the box.
    mouse.drag(corner.x + 4, corner.y + 4, corner.x + 104, corner.y + 54)
    resized = only(session, Rectangle)
    assert resized.width == pytest.approx(300, abs=1)
    assert resized.height == pytest.approx(150, abs=1)


def _two_rectangles(canvas: CanvasView, mouse: Any) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 400, 300)
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(600, 100, 800, 300)


def test_arrow_dropped_inside_a_shape_keeps_the_exact_point(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    _two_rectangles(canvas, mouse)
    canvas.set_tool(ToolKind.ARROW)
    mouse.drag(250, 200, 700, 200)
    arrow = only(session, Arrow)
    assert arrow.start_binding is not None and arrow.start_binding.fixed
    assert arrow.end_binding is not None and arrow.end_binding.fixed
    start, end = world_points(arrow)[0], world_points(arrow)[-1]
    assert canvas.camera.to_screen(start).x == pytest.approx(250, abs=0.5)
    assert canvas.camera.to_screen(end).x == pytest.approx(700, abs=0.5)


def test_ctrl_places_arrow_ends_without_binding(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    _two_rectangles(canvas, mouse)
    canvas.set_tool(ToolKind.ARROW)
    mouse.drag(404, 200, 596, 200, Qt.KeyboardModifier.ControlModifier)
    arrow = only(session, Arrow)
    assert arrow.start_binding is None
    assert arrow.end_binding is None


def _two_boxes(canvas: CanvasView, mouse: Any) -> None:
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(100, 100, 250, 200)
    canvas.set_tool(ToolKind.RECTANGLE)
    mouse.drag(500, 100, 650, 200)
    canvas.set_tool(ToolKind.SELECT)


def test_hovering_a_border_shows_the_cross_cursor(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    _two_boxes(canvas, mouse)
    mouse.move(130, 100)
    assert canvas.cursor().shape() == Qt.CursorShape.CrossCursor
    mouse.move(175, 150)
    assert canvas.cursor().shape() != Qt.CursorShape.CrossCursor


def test_double_click_on_a_border_draws_an_edge(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    _two_boxes(canvas, mouse)
    session.adopt_style(replace(session.style, opacity=70))
    before = len(session.document.ordered())
    mouse.double_click(130, 100)
    assert not canvas.text_editor.isVisible()
    mouse.move(575, 150)
    mouse.click(575, 150)
    arrows = [e for e in session.document.ordered() if isinstance(e, Arrow)]
    assert len(arrows) == 1
    arrow = arrows[0]
    assert arrow.start_binding is not None and arrow.end_binding is not None
    assert arrow.style.opacity == 70
    assert session.selection == frozenset({arrow.id})
    assert len(session.document.ordered()) == before + 1
    session.undo()
    assert len(session.document.ordered()) == before


def test_double_click_on_a_side_handle_of_a_selected_shape_still_draws_an_edge(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    _two_boxes(canvas, mouse)
    first = session.document.ordered()[0]
    session.select([first.id])
    mouse.double_click(250, 150)  # the middle of the right side, where its resize handle is
    assert not canvas.text_editor.isVisible()
    mouse.move(575, 150)
    mouse.click(575, 150)
    arrow = only(session, Arrow)
    assert arrow.start_binding is not None and arrow.start_binding.element_id == first.id


def test_escape_cancels_the_edge(canvas: CanvasView, session: EditorSession, mouse: Any) -> None:
    _two_boxes(canvas, mouse)
    mouse.double_click(130, 100)
    mouse.move(575, 150)
    press(canvas, Qt.Key.Key_Escape)
    mouse.click(575, 150)
    assert not [e for e in session.document.ordered() if isinstance(e, Arrow)]


def test_clicking_back_on_the_start_border_cancels_the_edge(
    canvas: CanvasView, session: EditorSession, mouse: Any
) -> None:
    _two_boxes(canvas, mouse)
    mouse.double_click(130, 100)
    mouse.move(130, 198)
    mouse.click(130, 198)
    assert not [e for e in session.document.ordered() if isinstance(e, Arrow)]
