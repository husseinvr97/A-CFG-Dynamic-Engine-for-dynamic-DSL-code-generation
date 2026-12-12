"""
Registry of TableResultFrame's launchable result views (quality scan,
item 11/12: registry pattern for GUI chart/result-view types).

TableResultFrame (table_frame.py) used to hardcode its two
"view" buttons - "Show Visualization" (always available) and "Show on
Map" (available only once a GEE query's metadata is set) - directly in
__init__, and then repeat the map button's show/hide logic twice more
in set_gee_metadata() and clear_table(). Adding a new result view meant
adding another button in __init__ and another copy of the same
show/hide logic wherever its availability could change.

RESULT_VIEWS now holds one ResultView per view, each with its own
`is_available` predicate, and available_result_view_keys() is the one
place that decides which views are currently available. Adding a
result view going forward means adding one entry here (plus the one
method it names on TableResultFrame) - not editing
TableResultFrame.__init__, set_gee_metadata() or clear_table(), all
three of which previously needed their own copy of "show/hide the map
button".

Kept in its own module, separate from table_frame.py, so this registry
and available_result_view_keys()'s decision logic can be imported and
tested on their own: table_frame.py transitively pulls in tksheet,
mplcursors and folium (via TableWidget, visualization.py and
map_visualization.py respectively), none of which are installed in this
project's sandboxed test environment, and visualization.py additionally
needs matplotlib's tkinter-specific backend, which also doesn't import
here (there's no real Tk install - see
tests/test_gui_constructors.py's docstring). table_frame.py itself can
therefore neither be imported nor constructed in a test here. This
module has none of those dependencies - just dataclasses/typing - so
it isn't affected, and is exercised directly against a lightweight fake
frame (anything with a `.gee_metadata` attribute) instead.
"""

from dataclasses import dataclass
from typing import Callable, Protocol


class _HasGeeMetadata(Protocol):
    gee_metadata: object


@dataclass(frozen=True)
class ResultView:
    key: str
    label: str
    open_method: str  # name of the TableResultFrame method that opens this view
    is_available: Callable[[_HasGeeMetadata], bool]
    width: int = 150
    fg_color: str | None = None
    hover_color: str | None = None


RESULT_VIEWS: tuple[ResultView, ...] = (
    ResultView(
        key="chart",
        label="Show Visualization",
        open_method="_open_chart_view",
        is_available=lambda frame: True,
    ),
    ResultView(
        key="map",
        label="Show on Map",
        open_method="show_map",  # pre-existing method name, kept as-is
        is_available=lambda frame: frame.gee_metadata is not None,
        fg_color="#2B7A0B",
        hover_color="#1f5a08",
    ),
)


def available_result_view_keys(
    frame: _HasGeeMetadata, result_views: tuple[ResultView, ...] = RESULT_VIEWS
) -> frozenset[str]:
    """Which of result_views' keys `frame` currently makes available.

    This is the exact rule TableResultFrame's button show/hide logic
    defers to (see _refresh_result_view_visibility()); kept here so it
    can be tested on its own against a lightweight fake frame, without
    constructing a real TableResultFrame.
    """
    return frozenset(view.key for view in result_views if view.is_available(frame))
