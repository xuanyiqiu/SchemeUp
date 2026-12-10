from schemeup.ui.main_window import MainWindow


def test_a_hidden_sidebar_can_be_reopened_with_the_button(window: MainWindow) -> None:
    assert not window.sidebar_rail.isVisible()

    window.toggle_sidebar()
    assert not window.sidebar.isVisible()
    assert window.sidebar_rail.isVisible()

    window.show_sidebar_button.click()
    assert window.sidebar.isVisible()
    assert not window.sidebar_rail.isVisible()


def test_a_sidebar_dragged_shut_can_be_reopened(window: MainWindow) -> None:
    window.splitter.setSizes([0, 1000])
    window.splitter.splitterMoved.emit(0, 1)
    assert window.sidebar_rail.isVisible()

    window.toggle_sidebar()
    assert window.splitter.sizes()[0] > 0
    assert not window.sidebar_rail.isVisible()


def test_focus_mode_hides_the_reopen_button(window: MainWindow) -> None:
    window.toggle_sidebar()
    window.toggle_focus_mode()
    assert not window.sidebar_rail.isVisible()

    window.toggle_focus_mode()
    assert window.sidebar_rail.isVisible()
