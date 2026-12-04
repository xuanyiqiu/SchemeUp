"""While a text is typed it must look, and be framed, as it will once committed."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest

from schemeup.domain import commands
from schemeup.domain.geometry import Point
from schemeup.domain.style import FontFamily, TextAlign
from schemeup.rendering.text import layout_text
from schemeup.ui.canvas.tools import ToolKind
from schemeup.ui.canvas.view import CanvasView
from schemeup.ui.main_window import MainWindow


def _open_editor(window: MainWindow) -> CanvasView:
    window.new_note(None, "blank")
    return window.editor.canvas


def test_the_editor_grows_with_every_keystroke(window: MainWindow) -> None:
    canvas = _open_editor(window)
    canvas.create_text_at(Point(0, 0))
    editor = canvas.text_editor
    QTest.keyClicks(editor, "first")
    width, height = editor.width(), editor.height()
    QTest.keyClicks(editor, " and a much longer first line")
    assert editor.width() > width
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QTest.keyClicks(editor, "second")
    assert editor.height() > height
    # Every laid-out line, the last one included, fits inside the widget.
    assert editor.document().size().height() <= editor.height()
    assert editor.document().size().width() <= editor.width()


def test_the_selection_frame_follows_the_text_being_typed(window: MainWindow) -> None:
    canvas = _open_editor(window)
    session = canvas.session
    text = commands.make_text(Point(40, 40), "one", session.style)
    session.add([text])
    canvas.edit_text(text.id)
    before = canvas.live_text_bounds()
    assert before is not None
    QTest.keyClick(canvas.text_editor, Qt.Key.Key_Return)
    QTest.keyClicks(canvas.text_editor, "another line that is longer")
    after = canvas.live_text_bounds()
    assert after is not None
    assert after.height > before.height
    assert after.width > before.width


def test_a_new_text_is_typed_with_the_current_style(window: MainWindow) -> None:
    canvas = _open_editor(window)
    session = canvas.session
    session.set_style(font_size=40.0, stroke_color="#e03131", font_family=FontFamily.CODE)
    canvas.create_text_at(Point(0, 0))
    editor = canvas.text_editor
    assert editor.font().pixelSize() == round(40 * canvas.camera.zoom)
    assert editor.palette().color(editor.palette().ColorRole.Text) == QColor("#e03131")
    assert "40px" in editor.styleSheet()


def test_changing_the_style_restyles_a_new_text_in_place(window: MainWindow) -> None:
    canvas = _open_editor(window)
    session = canvas.session
    canvas.create_text_at(Point(0, 0))
    editor = canvas.text_editor
    QTest.keyClicks(editor, "hello")
    QTest.keyClick(editor, Qt.Key.Key_Left)
    cursor = editor.textCursor().position()
    small = editor.width()

    session.set_style(font_size=48.0)
    session.set_style(stroke_color="#1971c2")
    session.set_style(text_align=TextAlign.RIGHT)

    assert editor.element_id is not None  # still being edited
    assert editor.toPlainText() == "hello"
    assert editor.textCursor().position() == cursor
    assert editor.font().pixelSize() == round(48 * canvas.camera.zoom)
    assert "48" in editor.styleSheet()
    assert editor.palette().color(editor.palette().ColorRole.Text) == QColor("#1971c2")
    assert editor.document().defaultTextOption().alignment() & Qt.AlignmentFlag.AlignRight
    assert editor.width() > small
    # What is added on commit has the style that was shown.
    QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    added = next(iter(session.document.elements.values()))
    assert added.style.font_size == 48.0
    assert added.style.stroke_color == "#1971c2"
    assert added.style.text_align == TextAlign.RIGHT


def test_changing_the_style_restyles_the_text_being_edited(window: MainWindow) -> None:
    canvas = _open_editor(window)
    session = canvas.session
    text = commands.make_text(Point(40, 40), "edit me", session.style)
    session.add([text])  # selected
    canvas.edit_text(text.id)
    editor = canvas.text_editor
    session.set_style(font_size=36.0, stroke_color="#2f9e44")
    assert editor.font().pixelSize() == round(36 * canvas.camera.zoom)
    assert editor.palette().color(editor.palette().ColorRole.Text) == QColor("#2f9e44")
    assert editor.element_id == text.id


def test_clicking_the_panel_does_not_end_the_edit(window: MainWindow) -> None:
    canvas = _open_editor(window)
    canvas.set_tool(ToolKind.TEXT)
    canvas.create_text_at(Point(0, 0))
    editor = canvas.text_editor
    panel = window.editor.properties
    window.editor.set_style_panel_open(True)
    assert panel.isVisible()
    QTest.mouseClick(panel.font_size.button(36.0), Qt.MouseButton.LeftButton)
    panel.size_spin.setFocus()
    assert editor.element_id is not None


def test_the_editor_matches_the_final_line_height(window: MainWindow) -> None:
    canvas = _open_editor(window)
    canvas.session.set_style(font_size=28.0)
    canvas.create_text_at(Point(0, 0))
    editor = canvas.text_editor
    QTest.keyClicks(editor, "a")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QTest.keyClicks(editor, "b")
    block = layout_text("a\nb", FontFamily.HAND, 28.0, None, TextAlign.LEFT)
    zoom = canvas.camera.zoom
    assert abs(editor.document().size().height() - block.line_height * 2 * zoom) <= 2
