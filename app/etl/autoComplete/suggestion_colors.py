"""
Shared color registry for autocomplete suggestion popups.

Known-issue cleanup (code-quality scan, item 2/12): AutocompletePopup
(autocomplete_widget.py) and AIAutocompletePopup (ai_complete.py) used to
each keep their own independent TYPE_COLORS dict, styling suggestions by
a bare string key - one keyed by the lowercase `type` values
AutocompleteEngine's suggestions use ('keyword', 'column', ...), the
other by the capitalized `description` categories AIAutocompleteEngine's
suggestions use ('Command', 'Measurement', ...). Because they were two
separately-maintained copies, they'd already drifted apart: the first was
missing an entry for 'attribute' - the single most commonly-produced
suggestion type (every SELECT/WHERE/GROUP BY/ORDER BY attribute
suggestion uses it, via autocomplete_engine.py's
_create_attribute_suggestions) - so those suggestions were silently
rendered in the popup's fallback gray instead of their own color.

The two vocabularies don't collide as dict keys (one is lowercase
singular, the other capitalized), so one merged dict safely serves both
widgets. Centralizing them here means there's exactly one place to add a
color the next time either engine introduces a new suggestion
type/category, instead of two places that can silently fall out of sync
again.
"""

SUGGESTION_TYPE_COLORS = {
    # Lowercase `type` values used by AutocompleteEngine's suggestions
    # (autocomplete_engine.py), rendered by AutocompletePopup.
    "keyword": "#569CD6",  # Blue
    "column": "#9CDCFE",  # Light blue
    "attribute": "#9CDCFE",  # Light blue - same family as 'column'
    "function": "#DCDCAA",  # Yellow
    "datasource": "#4EC9B0",  # Cyan
    "wildcard": "#CE9178",  # Orange
    "location": "#C586C0",  # Purple
    "dataset": "#4EC9B0",  # Cyan
    "date": "#CE9178",  # Orange
    "coordinate": "#B5CEA8",  # Green
    "scale": "#B5CEA8",  # Green
    "syntax": "#D4D4D4",  # Gray
    # Capitalized `description` categories used by AIAutocompleteEngine's
    # suggestions (ai_complete.py), rendered by AIAutocompletePopup.
    "Command": "#569CD6",
    "Measurement": "#9CDCFE",
    "Dataset": "#4EC9B0",
    "Location": "#C586C0",
    "Time": "#CE9178",
    "Resolution": "#B5CEA8",
    "Coordinate": "#DCDCAA",
    "Operation": "#D4D4D4",
    "Phrase": "#808080",
}
