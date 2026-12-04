from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from schemeup.application.settings import Settings
from schemeup.domain import commands
from schemeup.domain.geometry import Point
from schemeup.ui.canvas.tools import ToolKind
from schemeup.ui.main_window import MainWindow

from .conftest import Mouse


def test_the_style_panel_starts_closed_and_opens_from_its_button(window: MainWindow) -> None:
    window.new_note(None, "blank")
    page = window.editor
    assert not page.style_button.isEnabled()  # the cursor with nothing selected has no style
    page.canvas.set_tool(ToolKind.RECTANGLE)
    assert page.style_button.isEnabled()
    assert not page.properties.isVisible()
    page.style_button.click()
    assert page.properties.isVisible()
    assert page.style_button.isChecked()
    page.style_button.click()
    assert not page.properties.isVisible()


def test_pressing_the_canvas_closes_an_unpinned_panel(window: MainWindow) -> None:
    window.new_note(None, "blank")
    page = window.editor
    page.canvas.set_tool(ToolKind.RECTANGLE)
    page.set_style_panel_open(True)
    Mouse(page.canvas).click(600, 400)
    assert not page.properties.isVisible()


def test_escape_closes_the_panel_and_still_leaves_the_tool(window: MainWindow) -> None:
    window.new_note(None, "blank")
    page = window.editor
    page.canvas.set_tool(ToolKind.RECTANGLE)
    page.set_style_panel_open(True)
    QTest.keyClick(page.canvas, Qt.Key.Key_Escape)
    assert not page.properties.isVisible()
    assert page.canvas.tool == ToolKind.SELECT


def test_a_pinned_panel_stays_open_and_is_remembered(window: MainWindow) -> None:
    window.new_note(None, "blank")
    page = window.editor
    page.canvas.set_tool(ToolKind.RECTANGLE)
    page.properties.pin_button.click()
    assert page.properties.isVisible()
    assert window._settings.style_panel_pinned
    Mouse(page.canvas).click(600, 400)
    assert page.properties.isVisible()
    page.canvas.session.select(())
    page.canvas.set_tool(ToolKind.SELECT)
    assert not page.properties.isVisible()  # nothing to style
    page.canvas.set_tool(ToolKind.ELLIPSE)
    assert page.properties.isVisible()


def test_opening_the_style_panel_closes_the_canvas_menu(window: MainWindow) -> None:
    window.new_note(None, "blank")
    page = window.editor
    text = commands.make_text(Point(0, 0), "x", page.canvas.session.style)
    page.canvas.session.add([text])
    page.menu_button.click()
    assert page.canvas_menu.isVisible()
    page.toggle_style_panel()
    assert not page.canvas_menu.isVisible()
    assert page.properties.isVisible()


def test_the_pinned_flag_defaults_to_off() -> None:
    assert Settings().style_panel_pinned is False
