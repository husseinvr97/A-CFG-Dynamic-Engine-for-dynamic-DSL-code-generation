"""
Regression tests for app.gui.results_frame.table_result_frame.chart_types
and .result_views (quality scan, item 11/12: registry pattern for GUI
chart/result-view types).

DataVisualizer (visualization.py) used to hardcode its three chart tabs
in create_visualization_window() and string-match the active tab's
label in generate_graph() ("Count" in tab / "Histogram" in tab / else).
TableResultFrame (table_frame.py) used to hardcode its two "view"
buttons in __init__, then repeat the map button's show/hide logic again
in set_gee_metadata() and clear_table(). Both are now driven by a small
registry (CHART_TYPES / RESULT_VIEWS) plus one lookup/decision function
each (resolve_chart_type() / available_result_view_keys()), so adding a
new chart or result-view type means registering an entry rather than
editing those methods.

visualization.py and table_frame.py themselves can't be imported in this
environment at all - they transitively need matplotlib's tkinter-specific
backend, tksheet, mplcursors and folium, none of which import here (no
real Tk install - see tests/test_gui_constructors.py's docstring for the
established precedent). chart_types.py and result_views.py were
deliberately written with zero such dependencies (just dataclasses/
typing) specifically so the registries and their dispatch/decision logic
- the actual subject of this backlog item - could still be imported and
exercised live here, independent of the GUI wiring around them. The GUI
wiring itself (table_frame.py/visualization.py) is additionally checked
with static source-text assertions below, mirroring how item 7 verified
the same import-blocked files.

Run with:  pytest tests/test_gui_result_view_registries.py
"""

import pathlib

import pytest

from app.gui.results_frame.table_result_frame.chart_types import (
    CHART_TYPES,
    ChartType,
    resolve_chart_type,
)
from app.gui.results_frame.table_result_frame.result_views import (
    RESULT_VIEWS,
    ResultView,
    available_result_view_keys,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


# ──────────────────────────────────────────────────────────────────────────
# chart_types.py
# ──────────────────────────────────────────────────────────────────────────


def test_chart_types_registry_has_the_three_original_tabs_in_order():
    assert [c.label for c in CHART_TYPES] == [
        "📈  Charts",
        "📊  Count Plot",
        "🔢  Histogram",
    ]
    assert [c.setup_method for c in CHART_TYPES] == [
        "setup_standard_plots_tab",
        "setup_count_plot_tab",
        "setup_histogram_tab",
    ]
    assert [c.generate_method for c in CHART_TYPES] == [
        "generate_standard_plot",
        "generate_count_plot",
        "generate_histogram",
    ]


@pytest.mark.parametrize(
    "label, expected_generate_method",
    [
        ("📈  Charts", "generate_standard_plot"),
        ("📊  Count Plot", "generate_count_plot"),
        ("🔢  Histogram", "generate_histogram"),
    ],
)
def test_resolve_chart_type_matches_each_real_tab_label_exactly(
    label, expected_generate_method
):
    assert resolve_chart_type(label).generate_method == expected_generate_method


@pytest.mark.parametrize("bogus_label", ["", "Charts", "Count", "nonsense"])
def test_resolve_chart_type_falls_back_to_the_charts_tab_for_an_unknown_label(
    bogus_label,
):
    # Mirrors generate_graph()'s old if/elif chain's final `else` branch,
    # which always meant "the Charts tab" for anything that didn't match
    # "Count"/"Histogram".
    assert resolve_chart_type(bogus_label) is CHART_TYPES[0]


def test_resolve_chart_type_accepts_a_custom_registry():
    custom = (
        ChartType("A", "setup_a", "generate_a"),
        ChartType("B", "setup_b", "generate_b"),
    )
    assert resolve_chart_type("B", custom).generate_method == "generate_b"
    assert resolve_chart_type("nope", custom) is custom[0]


# ──────────────────────────────────────────────────────────────────────────
# result_views.py
# ──────────────────────────────────────────────────────────────────────────


class _FakeFrame:
    """Everything available_result_view_keys()'s is_available predicates
    actually read - just a .gee_metadata attribute - without constructing
    a real TableResultFrame (which can't be built in this environment)."""

    def __init__(self, gee_metadata=None):
        self.gee_metadata = gee_metadata


def test_result_views_registry_has_the_two_original_views():
    assert [v.key for v in RESULT_VIEWS] == ["chart", "map"]
    assert [v.label for v in RESULT_VIEWS] == ["Show Visualization", "Show on Map"]
    chart, map_view = RESULT_VIEWS
    assert chart.open_method == "_open_chart_view"
    assert map_view.open_method == "show_map"
    assert map_view.fg_color == "#2B7A0B"
    assert map_view.hover_color == "#1f5a08"


def test_chart_view_is_always_available():
    assert available_result_view_keys(_FakeFrame(gee_metadata=None)) >= {"chart"}
    assert available_result_view_keys(_FakeFrame(gee_metadata={"dataset": "x"})) >= {
        "chart"
    }


def test_map_view_is_only_available_with_gee_metadata():
    assert "map" not in available_result_view_keys(_FakeFrame(gee_metadata=None))
    assert "map" in available_result_view_keys(
        _FakeFrame(gee_metadata={"dataset": "elevation"})
    )
    # The list-metadata shape set_gee_metadata() also accepts (multiple
    # GEE datasets) should count as available too - it's still "not None".
    assert "map" in available_result_view_keys(
        _FakeFrame(gee_metadata=[{"dataset": "a"}, {"dataset": "b"}])
    )


def test_available_result_view_keys_accepts_a_custom_registry():
    custom = (
        ResultView(
            key="always",
            label="Always",
            open_method="open_always",
            is_available=lambda frame: True,
        ),
        ResultView(
            key="never",
            label="Never",
            open_method="open_never",
            is_available=lambda frame: False,
        ),
    )
    assert available_result_view_keys(_FakeFrame(), custom) == {"always"}


# ──────────────────────────────────────────────────────────────────────────
# Static checks on the GUI wiring itself (visualization.py/table_frame.py
# can't be imported live here - see the module docstring above).
# ──────────────────────────────────────────────────────────────────────────


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text()


def test_visualization_module_uses_the_chart_type_registry_not_hardcoded_tabs():
    source = _read("app/gui/results_frame/table_result_frame/visualization.py")
    assert "from app.gui.results_frame.table_result_frame.chart_types import" in source
    assert "resolve_chart_type(self.tabview.get())" in source
    # The old per-tab hardcoding and string-matching dispatch must be gone.
    assert "self.tab1" not in source
    assert "self.tab2" not in source
    assert "self.tab3" not in source
    assert '"Count" in tab' not in source
    assert '"Histogram" in tab' not in source


def test_table_frame_module_uses_the_result_view_registry_not_hardcoded_buttons():
    source = _read("app/gui/results_frame/table_result_frame/table_frame.py")
    assert "from app.gui.results_frame.table_result_frame.result_views import" in source
    assert "available_result_view_keys(self)" in source
    # The old dedicated attributes/triplicated show-hide logic must be gone,
    # replaced by one button.pack_forget() call inside
    # _refresh_result_view_visibility().
    assert "self.visualize_button" not in source
    assert "self.map_button" not in source
    assert "self.map_button.pack_forget()" not in source
    assert "button.pack_forget()" in source
    assert source.count("def _refresh_result_view_visibility") == 1


def test_no_other_file_references_the_removed_button_attribute_names():
    # These two attributes were replaced by self._result_view_buttons - make
    # sure nothing else in the live source tree (ignoring editor-history
    # snapshots under .history/, which aren't part of the running app)
    # still expects them to exist.
    offenders = []
    for path in (REPO_ROOT / "app").rglob("*.py"):
        text = path.read_text()
        if "self.visualize_button" in text or "self.map_button" in text:
            offenders.append(str(path))
    assert offenders == []
