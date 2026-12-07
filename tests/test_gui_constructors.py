"""
Constructor-level regression tests for app/gui/base_frame.py and the
classes that subclass it.

Code-quality scan, item 4/12 collapsed ~10 duplicated CTkFrame
constructors into a single shared BaseFrame, reducing each subclass's
__init__ down to just the parameters it actually adds beyond CTkFrame's
own. These tests actually construct a representative sample of those
classes (not just import them), to catch the kind of mistake static
analysis can miss: a wrong base class, a broken import, a dropped
parameter, or a hook method (add_children_widget()/
add_children_widgets()) that silently stops firing.

This environment has no system tkinter, so real customtkinter can't be
imported here; gui_stubs installs a minimal fake in its place (only when
the real one isn't importable - see gui_stubs.py) so these tests can run
actual GUI __init__ methods end to end instead of only checking that the
files parse.

Scope: only classes whose constructors don't transitively require a
third-party GUI library unavailable in this environment (black, tksheet,
mplcursors, folium) or matplotlib's tkinter-specific backend are covered
here - BaseFrame, ErrorFrame, ErrorDetailsFrame, TabButton and
MultiSelectionDropDown. PythonResultFrame (needs black), TableWidget
(needs tksheet), TableResultFrame/ResultsFrame (both pull those plus
mplcursors/folium in transitively) and TabContent/VerticalTabView (pull
in ResultsFrame) can't be constructed in this environment; they're still
covered by py_compile, grep-based dead-reference checks and the full
pytest suite at commit time, just not by a dedicated constructor test
here. If one of those optional dependencies becomes available, extending
this file to cover them too is straightforward: stub the missing package
the same way gui_stubs.py stubs customtkinter/tkinter.
"""

from gui_stubs import install_gui_stubs

install_gui_stubs()

from app.gui.base_frame import BaseFrame  # noqa: E402
from app.gui.error_frame.error_frame import ErrorFrame  # noqa: E402
from app.gui.error_frame.error_details_popup import ErrorDetailsFrame  # noqa: E402
from app.gui.vertical_tab_view.tab_button import TabButton  # noqa: E402
from app.gui.results_frame.table_result_frame.multi_selection_dropdown import (  # noqa: E402
    MultiSelectionDropDown,
)


FAKE_MASTER = object()


def test_base_frame_direct_construction():
    BaseFrame(FAKE_MASTER)


def test_base_frame_forwards_kwargs():
    # Would raise if BaseFrame stopped accepting/forwarding **kwargs.
    BaseFrame(FAKE_MASTER, width=300, fg_color="red")


def test_error_frame_zero_extra_params():
    frame = ErrorFrame(FAKE_MASTER)
    assert frame.error == "Errors:There is no errors"


def test_error_frame_forwards_kwargs():
    ErrorFrame(FAKE_MASTER, height=50, border_width=4, fg_color=("#fff", "#000"))


def test_error_frame_set_and_clear_error():
    frame = ErrorFrame(FAKE_MASTER)
    frame.set_error("boom")
    assert frame.error == "boom"
    frame.clear_error()
    assert frame.error == "Errors:There is no errors"


def test_error_details_frame_extra_error_kwarg():
    # ErrorDetailsFrame adds 'error' on top of BaseFrame's **kwargs -
    # would raise a TypeError if that param were dropped during the
    # constructor collapse.
    ErrorDetailsFrame(FAKE_MASTER, error="some error text")


def test_tab_button_extra_params_and_hook_runs():
    button = TabButton(
        FAKE_MASTER,
        height=50,
        corner_radius=8,
        title="My Tab",
        index=3,
        content_frame=None,
    )
    assert button.title == "My Tab"
    assert button.index == 3
    assert button.content_frame is None
    # tab_button is only ever set by add_children_widgets(); if the
    # BaseFrame refactor broke that post-super() hook call, this would
    # still be the Ellipsis placeholder set at construction time.
    assert button.tab_button is not Ellipsis


def test_multi_selection_dropdown_with_values():
    dropdown = MultiSelectionDropDown(FAKE_MASTER, values=["a", "b", "c"])
    assert set(dropdown.choices.keys()) == {"a", "b", "c"}
    dropdown.deselect_values()
    assert dropdown.get_selected_values() == []


def test_multi_selection_dropdown_default_values():
    dropdown = MultiSelectionDropDown(FAKE_MASTER)
    assert dropdown.choices == {}
