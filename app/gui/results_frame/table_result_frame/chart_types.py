"""
Registry of DataVisualizer's chart tabs (quality scan, item 11/12:
registry pattern for GUI chart/result-view types).

DataVisualizer (visualization.py) used to hardcode its three tabs -
"Charts" / "Count Plot" / "Histogram" - in two separate places:
create_visualization_window() built each CTkTabview tab and called its
setup method by name, and generate_graph() string-matched the active
tab's label ("Count" in tab / "Histogram" in tab / else) to pick which
generate method to call. Adding a fourth chart type meant editing both
methods.

CHART_TYPES now holds one ChartType per tab, and resolve_chart_type()
is the one place that turns a tab label back into a ChartType. Adding a
chart type going forward means adding one entry here (plus the two
methods it names on DataVisualizer) - not editing
create_visualization_window() or generate_graph().

Kept in its own module, separate from visualization.py, so this
registry and resolve_chart_type()'s lookup logic can be imported and
tested on their own: visualization.py pulls in matplotlib's
tkinter-specific backend to embed figures in a CTk window, and that
backend doesn't import in this project's sandboxed test environment
(there's no real Tk install here - see tests/test_gui_constructors.py's
docstring), so visualization.py itself can't be constructed or even
imported in a test here. This module has no such dependency - just
dataclasses - so it isn't affected.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChartType:
    label: str  # exact label passed to CTkTabview.add() / returned by .get()
    setup_method: str  # DataVisualizer method building this tab's controls
    generate_method: str  # DataVisualizer method that (re)draws this tab's plot


CHART_TYPES: tuple[ChartType, ...] = (
    ChartType(
        label="📈  Charts",
        setup_method="setup_standard_plots_tab",
        generate_method="generate_standard_plot",
    ),
    ChartType(
        label="📊  Count Plot",
        setup_method="setup_count_plot_tab",
        generate_method="generate_count_plot",
    ),
    ChartType(
        label="🔢  Histogram",
        setup_method="setup_histogram_tab",
        generate_method="generate_histogram",
    ),
)


def resolve_chart_type(
    tab_label: str, chart_types: tuple[ChartType, ...] = CHART_TYPES
) -> ChartType:
    """Which registered chart type a CTkTabview.get() label refers to.

    Falls back to the first registered chart type (the "Charts" tab) for
    any label that doesn't match one exactly - the same default
    generate_graph() always had for an unrecognized tab via its old
    if/elif chain's final `else` branch.
    """
    for chart_type in chart_types:
        if chart_type.label == tab_label:
            return chart_type
    return chart_types[0]
