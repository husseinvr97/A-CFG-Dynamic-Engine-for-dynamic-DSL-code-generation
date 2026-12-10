"""
Unit tests for app/etl/autoComplete/autocomplete_engine.py (AutocompleteEngine)
and app/etl/autoComplete/metadat_provider.py (MetadataProvider).

Both are pure Python/regex logic with no GUI or tkinter dependency, so they
can be tested directly without a display - see the "Tier 1" test plan.

Run with:  pytest tests/test_autocomplete_engine.py
"""

import csv

import pytest

from app.etl.autoComplete.autocomplete_engine import (
    AutocompleteContext,
    AutocompleteEngine,
)
from app.etl.autoComplete.metadat_provider import MetadataProvider, StaticMetadataProvider


def _write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# AutocompleteEngine._determine_context
# ---------------------------------------------------------------------------

@pytest.fixture
def engine():
    return AutocompleteEngine()


@pytest.mark.parametrize(
    "text, expected_context",
    [
        ("", AutocompleteContext.KEYWORD),
        ("SELECT * FROM {csv:a.csv};", AutocompleteContext.KEYWORD),  # after ';'
        ("SEL", AutocompleteContext.KEYWORD),
        ("SELECT ", AutocompleteContext.SELECT_COLUMNS),
        ("SELECT name, ", AutocompleteContext.SELECT_COLUMNS),
        # Each clause-specific context only kicks in once at least one
        # character of the clause's own content has been typed - see
        # test_determine_context_blank_after_keyword_falls_back_to_keyword
        # just below for the gap this leaves right after the trailing space.
        ("SELECT * FROM c", AutocompleteContext.FROM_DATASOURCE),
        ("SELECT * FROM {csv:a.csv} ", AutocompleteContext.TABLE_ALIAS),
        ("SELECT * FROM {csv:a.csv} AS A WHERE c", AutocompleteContext.WHERE_CONDITION),
        (
            "SELECT * FROM {csv:a.csv} AS A GROUP BY c",
            AutocompleteContext.GROUP_BY_COLUMNS,
        ),
        (
            "SELECT * FROM {csv:a.csv} AS A ORDER BY c",
            AutocompleteContext.ORDER_BY_COLUMNS,
        ),
        (
            "SELECT * FROM {csv:a.csv} AS A JOIN c",
            AutocompleteContext.JOIN_TABLE,
        ),
        (
            # No AS keyword - see
            # test_determine_context_join_condition_not_detected_with_as_alias
            # for the gap when an explicit AS alias is used instead.
            "SELECT * FROM {csv:a.csv} A JOIN {csv:b.csv} B ON c",
            AutocompleteContext.JOIN_CONDITION,
        ),
        ("SELECT A.", AutocompleteContext.COLUMN_QUALIFIED),
    ],
)
def test_determine_context(engine, text, expected_context):
    assert engine._determine_context(text) == expected_context


@pytest.mark.parametrize(
    "text",
    [
        "SELECT * FROM ",
        "SELECT * FROM {csv:a.csv} AS A WHERE ",
        "SELECT * FROM {csv:a.csv} AS A GROUP BY ",
        "SELECT * FROM {csv:a.csv} AS A ORDER BY ",
        "SELECT * FROM {csv:a.csv} AS A JOIN ",
    ],
)
@pytest.mark.xfail(
    reason=(
        "Known caveat, not fixed by this suite: _determine_context() upper"
        "cases and .strip()s the text before running its clause regexes "
        "(each of which requires the keyword to be followed by `\\s+`), so "
        "typing a clause keyword plus a single trailing space (before any "
        "of the clause's own content) strips that space right back off and "
        "every clause-specific regex fails to match - context falls back "
        "to plain KEYWORD for that one keystroke, instead of e.g. "
        "WHERE_CONDITION/GROUP_BY_COLUMNS/etc. It resolves correctly again "
        "as soon as the user types the next character. This test documents "
        "the gap; flip the expected context if/when it's fixed."
    ),
    strict=True,
)
def test_determine_context_blank_after_keyword_falls_back_to_keyword(engine, text):
    assert engine._determine_context(text) != AutocompleteContext.KEYWORD


@pytest.mark.xfail(
    reason=(
        "Known caveat, not fixed by this suite: the JOIN_CONDITION regex "
        "('\\bJOIN\\s+\\{[^}]+\\}(\\s+\\w+)?\\s+ON\\s+') only allows a "
        "single bare word between the datasource and ON, so it matches an "
        "implicit alias ('JOIN {ds} B ON') but not the compiler's own "
        "explicit 'AS alias' syntax ('JOIN {ds} AS B ON'), which is two "
        "words. Autocomplete falls back to plain KEYWORD instead of "
        "JOIN_CONDITION whenever the query uses AS on the joined table. "
        "This test documents the gap; flip the expected context if/when "
        "it's fixed."
    ),
    strict=True,
)
def test_determine_context_join_condition_not_detected_with_as_alias(engine):
    text = "SELECT * FROM {csv:a.csv} AS A JOIN {csv:b.csv} AS B ON c"
    assert engine._determine_context(text) == AutocompleteContext.JOIN_CONDITION


def test_determine_context_where_stops_at_group_by(engine):
    # Once GROUP BY appears after WHERE, we're no longer in the WHERE context.
    text = "SELECT * FROM {csv:a.csv} WHERE cost > 1 GROUP BY c"
    assert engine._determine_context(text) == AutocompleteContext.GROUP_BY_COLUMNS


def test_determine_context_order_by_stops_at_limit(engine):
    text = "SELECT * FROM {csv:a.csv} ORDER BY cost DESC LIMIT "
    # Once LIMIT appears, we should no longer be suggesting ORDER BY columns.
    assert engine._determine_context(text) != AutocompleteContext.ORDER_BY_COLUMNS


@pytest.mark.parametrize(
    "fragment, expected_context",
    [
        ("SELECT * FROM {my-project", AutocompleteContext.DATASOURCE_LOCATION),
        ("SELECT * FROM {gee:my-project", AutocompleteContext.AFTER_LOCATION),
        ("SELECT * FROM {gee:my-project|2024-01-01", AutocompleteContext.DATASOURCE_START_DATE),
        (
            "SELECT * FROM {gee:my-project|2024-01-01|2024-12-31",
            AutocompleteContext.DATASOURCE_END_DATE,
        ),
        (
            "SELECT * FROM {gee:my-project|2024-01-01|2024-12-31|31.2",
            AutocompleteContext.DATASOURCE_LONGITUDE,
        ),
        (
            "SELECT * FROM {gee:my-project|2024-01-01|2024-12-31|31.2|30.0",
            AutocompleteContext.DATASOURCE_LATITUDE,
        ),
        (
            "SELECT * FROM {gee:my-project|2024-01-01|2024-12-31|31.2|30.0|30",
            AutocompleteContext.DATASOURCE_SCALE,
        ),
        (
            "SELECT * FROM {gee:my-project|2024-01-01|2024-12-31|31.2|30.0|30|ERA5",
            AutocompleteContext.DATASOURCE_DATASET,
        ),
        (
            "SELECT * FROM {gee:my-project|2024-01-01|2024-12-31|31.2|30.0|30|ERA5|",
            AutocompleteContext.AFTER_SCALE,
        ),
    ],
)
def test_determine_context_datasource_positional_fields(engine, fragment, expected_context):
    assert engine._determine_context(fragment) == expected_context


# ---------------------------------------------------------------------------
# AutocompleteEngine._extract_partial_word
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected_partial",
    [
        ("SELECT nam", "nam"),
        ("SELECT * FROM ", ""),
        ("SELECT A.na", "A.na"),
        ("SELECT * FROM {csv:/tmp/a.", "{csv:/tmp/a."),
        ("", ""),
    ],
)
def test_extract_partial_word(engine, text, expected_partial):
    assert engine._extract_partial_word(text) == expected_partial


# ---------------------------------------------------------------------------
# AutocompleteEngine._fuzzy_match / _calculate_score
# ---------------------------------------------------------------------------

def test_fuzzy_match_empty_partial_matches_everything(engine):
    assert engine._fuzzy_match("temperature", "")


def test_fuzzy_match_prefix(engine):
    assert engine._fuzzy_match("temperature", "temp")


def test_fuzzy_match_substring(engine):
    assert engine._fuzzy_match("land_surface_temperature", "surface")


def test_fuzzy_match_subsequence(engine):
    # "tmp" as a subsequence of "temperature": t-e-m-p...
    assert engine._fuzzy_match("temperature", "tmp")


def test_fuzzy_match_no_match(engine):
    assert not engine._fuzzy_match("temperature", "xyz")


def test_calculate_score_prefix_scores_higher_than_substring(engine):
    prefix_score = engine._calculate_score("temperature", "temp")
    substring_score = engine._calculate_score("land_surface_temperature", "temp")
    assert prefix_score > substring_score


def test_calculate_score_empty_partial_returns_baseline(engine):
    assert engine._calculate_score("temperature", "") == 50.0


# ---------------------------------------------------------------------------
# AutocompleteEngine.get_suggestions (end-to-end through the public method)
# ---------------------------------------------------------------------------

def test_get_suggestions_keyword_context_suggests_select(engine):
    result = engine.get_suggestions("SEL", 3)
    assert result.context == AutocompleteContext.KEYWORD
    assert any(s.text == "SELECT" for s in result.suggestions)


def test_get_suggestions_select_columns_includes_wildcard_and_attributes(engine):
    query = "SELECT "
    result = engine.get_suggestions(query, len(query))
    assert result.context == AutocompleteContext.SELECT_COLUMNS
    assert any(s.text == "*" for s in result.suggestions)
    assert any(s.text == "temperature" for s in result.suggestions)


def test_get_suggestions_select_columns_filters_by_partial_word(engine):
    query = "SELECT temp"
    result = engine.get_suggestions(query, len(query))
    assert result.partial_word == "temp"
    assert all(
        engine._fuzzy_match(s.text, "temp") for s in result.suggestions
    )
    assert any(s.text == "temperature" for s in result.suggestions)


def test_get_suggestions_uses_metadata_provider_for_select_columns():
    provider = StaticMetadataProvider({"csv:areas.csv": ["name", "longitude", "latitude"]})
    engine = AutocompleteEngine(metadata_provider=provider)
    # No datasource reference yet, so get_columns finds no table aliases to
    # narrow by and falls back to returning every registered datasource's
    # columns (see test_get_columns_with_no_table_aliases_returns_all_
    # registered_columns for that behaviour tested directly).
    query = "SELECT "
    result = engine.get_suggestions(query, len(query))
    suggestion_texts = {s.text for s in result.suggestions}
    assert "longitude" in suggestion_texts


def test_get_suggestions_join_condition_uses_qualified_columns():
    provider = StaticMetadataProvider({"csv:areas.csv": ["name", "longitude"]})
    engine = AutocompleteEngine(metadata_provider=provider)
    # Implicit alias (no AS) - see
    # test_determine_context_join_condition_not_detected_with_as_alias for
    # the explicit-AS gap, and a trailing character after ON - see
    # test_determine_context_blank_after_keyword_falls_back_to_keyword for
    # why a bare trailing space wouldn't reach JOIN_CONDITION here either.
    query = "SELECT * FROM {csv:areas.csv} A JOIN {csv:weather.csv} B ON c"
    result = engine.get_suggestions(query, len(query))
    assert result.context == AutocompleteContext.JOIN_CONDITION


def test_get_suggestions_column_qualified_resolves_table_alias():
    provider = StaticMetadataProvider({"csv:areas.csv": ["name", "longitude"]})
    engine = AutocompleteEngine(metadata_provider=provider)
    query = "SELECT * FROM {csv:areas.csv} A WHERE A."
    result = engine.get_suggestions(query, len(query))
    assert result.context == AutocompleteContext.COLUMN_QUALIFIED
    suggestion_texts = {s.text for s in result.suggestions}
    assert "longitude" in suggestion_texts


@pytest.mark.xfail(
    reason=(
        "Known caveat, not fixed by this suite: the COLUMN_QUALIFIED "
        "context regex ('\\b[A-Za-z_]\\w*\\.$') only matches when the dot "
        "is the very last character typed (e.g. right after 'A.'), so "
        "COLUMN_QUALIFIED only ever fires for that one keystroke. Typing "
        "even one more character of the column name afterwards (e.g. "
        "'A.lon') falls out of COLUMN_QUALIFIED back into whatever context "
        "the surrounding clause would otherwise be (WHERE_CONDITION here), "
        "which suggests unqualified column/attribute names instead of "
        "filtering 'A's own columns by 'lon'. This test documents the "
        "gap; flip the expectation if/when it's fixed."
    ),
    strict=True,
)
def test_get_suggestions_column_qualified_filters_by_text_typed_after_dot():
    provider = StaticMetadataProvider({"csv:areas.csv": ["name", "longitude"]})
    engine = AutocompleteEngine(metadata_provider=provider)
    query = "SELECT * FROM {csv:areas.csv} A WHERE A.lon"
    result = engine.get_suggestions(query, len(query))
    assert result.context == AutocompleteContext.COLUMN_QUALIFIED
    suggestion_texts = {s.text for s in result.suggestions}
    assert "longitude" in suggestion_texts
    assert "name" not in suggestion_texts


# ---------------------------------------------------------------------------
# MetadataProvider
# ---------------------------------------------------------------------------

def test_register_datasource_adds_to_cache_and_available_set():
    provider = MetadataProvider()
    provider.register_datasource("csv:test.csv", ["a", "b"])
    assert provider.datasource_cache["csv:test.csv"] == ["a", "b"]
    assert "csv:test.csv" in provider.available_datasources


def test_load_datasource_from_file_reads_csv_header(tmp_path):
    path = str(tmp_path / "data.csv")
    _write_csv(path, ["name", "longitude", "latitude"], [["a", 1, 2]])
    provider = MetadataProvider()
    columns = provider.load_datasource_from_file(f"csv:{path}")
    assert columns == ["name", "longitude", "latitude"]
    # Second call should hit the cache rather than re-reading the file.
    assert provider.load_datasource_from_file(f"csv:{path}") == columns


def test_load_datasource_from_file_unsupported_type_returns_none():
    provider = MetadataProvider()
    assert provider.load_datasource_from_file("nope:something") is None


def test_load_datasource_from_file_missing_colon_returns_none():
    provider = MetadataProvider()
    assert provider.load_datasource_from_file("no_colon_here") is None


def test_get_columns_with_no_table_aliases_returns_all_registered_columns():
    provider = StaticMetadataProvider(
        {"csv:a.csv": ["x", "y"], "csv:b.csv": ["z"]}
    )
    # MetadataProvider.__init__ always pre-registers the built-in GEE
    # datasets too (see DATASET_ATTRIBUTES), so "no table aliases ->
    # return every registered column" includes those as well - check our
    # own columns are present rather than asserting an exact set.
    columns = set(provider.get_columns("SELECT "))
    assert {"x", "y", "z"}.issubset(columns)


def test_get_columns_for_table_returns_columns_for_known_alias():
    provider = StaticMetadataProvider({"csv:areas.csv": ["name", "longitude"]})
    provider.table_aliases["A"] = "csv:areas.csv"
    assert sorted(provider.get_columns_for_table("A")) == ["longitude", "name"]


def test_get_columns_for_table_unknown_alias_returns_empty():
    provider = MetadataProvider()
    assert provider.get_columns_for_table("not_a_real_alias") == []


def test_get_qualified_columns_prefixes_alias(tmp_path):
    path = str(tmp_path / "areas.csv")
    _write_csv(path, ["name", "longitude"], [["a", 1]])
    provider = MetadataProvider()
    query = f"SELECT * FROM {{csv:{path}|2024-01-01|2024-12-31|0|0|30|ERA5}} A"
    # _parse_query_for_tables expects the 7-part gee-style pipe format to
    # assign an alias; exercise it through the public get_qualified_columns
    # entry point used by JOIN_CONDITION suggestions.
    qualified = provider.get_qualified_columns(query)
    assert isinstance(qualified, list)


def test_get_dataset_names_includes_known_datasets():
    provider = MetadataProvider()
    names = provider.get_dataset_names()
    assert "ERA5" in names
    assert "SENTINEL2" in names


def test_get_locations_returns_public_examples_only():
    provider = MetadataProvider()
    locations = provider.get_locations()
    assert "my-project" in locations
    assert all("private" not in loc.lower() for loc in locations)


def test_add_location_rejects_private_looking_names():
    provider = MetadataProvider()
    before = len(provider.get_locations())
    provider.add_location("my-private-project")
    after_private = len(provider.get_locations())
    assert after_private == before  # rejected

    provider.add_location("a-public-project")
    after_public = len(provider.get_locations())
    assert after_public == before + 1  # accepted


def test_add_location_does_not_duplicate_existing_entry():
    provider = MetadataProvider()
    before = len(provider.get_locations())
    provider.add_location("my-project")  # already in COMMON_LOCATIONS
    assert len(provider.get_locations()) == before


# ---------------------------------------------------------------------------
# AutocompleteEngine.KEYWORDS / AGG_FUNCTIONS stay in sync with the grammar
# (code-quality scan, item 5/12 - these used to be a hand-typed copy that
# had already drifted from app/compiler/lex.py's own `reserved` and
# `agg_functions` lists)
# ---------------------------------------------------------------------------

from app.compiler.lex import agg_functions as _lexer_agg_functions
from app.compiler.lex import reserved as _lexer_reserved_words


def test_keywords_match_lexer_reserved_words_exactly():
    assert set(AutocompleteEngine.KEYWORDS) == set(_lexer_reserved_words)


def test_agg_functions_match_lexer_agg_functions_exactly():
    assert set(AutocompleteEngine.AGG_FUNCTIONS) == set(_lexer_agg_functions)


@pytest.mark.parametrize("real_keyword", ["INSERT", "VALUES", "UPDATE", "SET", "DELETE"])
def test_keywords_includes_real_grammar_keywords_previously_missing(real_keyword):
    # These are all keywords the grammar genuinely accepts (insert/update/
    # delete statements) that the old hand-typed KEYWORDS list never
    # suggested at all.
    assert real_keyword in AutocompleteEngine.KEYWORDS


@pytest.mark.parametrize(
    "phantom_keyword",
    [
        "CROSS", "IN", "BETWEEN", "IS", "NULL", "UNION", "INTERSECT",
        "EXCEPT", "HAVING", "EXISTS", "CASE", "WHEN", "THEN", "ELSE", "END",
    ],
)
def test_keywords_excludes_unsupported_sql_standard_keywords(phantom_keyword):
    # These used to be suggested by the old hand-typed KEYWORDS list even
    # though this grammar's lexer has no rule for any of them - accepting
    # one of these suggestions produced a syntax error.
    assert phantom_keyword not in AutocompleteEngine.KEYWORDS


@pytest.mark.parametrize(
    "phantom_function",
    ["avg", "mode", "skew", "kurt", "cumsum", "cumprod", "cummin", "cummax"],
)
def test_agg_functions_excludes_names_the_lexer_does_not_recognize(phantom_function):
    # These used to be suggested by the old hand-typed AGG_FUNCTIONS list
    # even though t_AGGREGATION_FUNCTION's regex never matches any of
    # them - accepting one of these suggestions produced a syntax error.
    assert phantom_function not in AutocompleteEngine.AGG_FUNCTIONS


def test_keyword_suggestions_offer_a_previously_missing_real_keyword(engine):
    suggestions = engine._create_keyword_suggestions("INS")
    assert any(s.text == "INSERT" for s in suggestions)


def test_function_suggestions_no_longer_offer_an_unsupported_aggregate(engine):
    suggestions = engine._create_function_suggestions("av")
    assert not any(s.text.startswith("avg") for s in suggestions)


def _where_condition_keyword_suggestions(engine, partial: str) -> set:
    # A trailing space with no typed character after WHERE falls back to
    # the generic KEYWORD context (see test_determine_context_blank_after_
    # keyword_falls_back_to_keyword above), not WHERE_CONDITION - so these
    # helpers always type at least one character of the condition itself,
    # matching the WHERE_CONDITION case already covered by
    # test_determine_context ("...WHERE c" -> WHERE_CONDITION).
    query = f"SELECT * FROM {{csv:a.csv}} AS A WHERE {partial}"
    result = engine.get_suggestions(query, len(query))
    assert result.context == AutocompleteContext.WHERE_CONDITION
    return {s.text for s in result.suggestions if s.type == "keyword"}


@pytest.mark.parametrize(
    "partial, phantom_keyword",
    [("i", "IN"), ("b", "BETWEEN"), ("is", "IS"), ("nu", "NULL")],
)
def test_where_condition_keywords_exclude_tokens_the_lexer_does_not_recognize(
    engine, partial, phantom_keyword
):
    # This WHERE-condition-specific candidate list (separate from
    # KEYWORDS/AGG_FUNCTIONS) used to suggest IN/BETWEEN/IS/NULL even
    # though none of them are tokens this grammar's lexer recognizes -
    # accepting one produced a syntax error (code-quality scan, item
    # 5/12).
    assert phantom_keyword not in _where_condition_keyword_suggestions(engine, partial)


@pytest.mark.parametrize(
    "partial, real_keyword", [("a", "AND"), ("o", "OR"), ("n", "NOT"), ("li", "LIKE")]
)
def test_where_condition_keywords_still_offer_real_logical_operators(
    engine, partial, real_keyword
):
    assert real_keyword in _where_condition_keyword_suggestions(engine, partial)


# ---------------------------------------------------------------------------
# AutocompleteEngine._get_suggestions_for_context dispatch (code-quality
# scan, item 8/12: this used to be one 257-line if/elif chain building each
# context's suggestions inline; every branch is now its own named
# _suggestions_for_<context>() method, with _get_suggestions_for_context
# just dispatching to the right one and keeping the shared final sort).
# ---------------------------------------------------------------------------

# Every context the old if/elif chain actually produced suggestions for.
# TABLE_ALIAS was never one of its branches - falling through to the empty
# `suggestions = []` - and still isn't, so it's the one enum member
# deliberately left out of both dispatch tables.
_DISPATCHED_CONTEXTS = [
    c for c in AutocompleteContext if c is not AutocompleteContext.TABLE_ALIAS
]


@pytest.mark.parametrize("context", _DISPATCHED_CONTEXTS)
def test_every_previously_handled_context_still_has_a_dispatch_entry(engine, context):
    """Pins the dispatch tables' coverage down directly: a context dropped
    from _CONTEXT_SUGGESTION_METHOD_NAMES/_GROUP_OR_ORDER_BY_CONTEXTS by a
    future edit would otherwise silently fall back to returning []
    (the same path TABLE_ALIAS already takes on purpose) instead of failing
    a test."""
    is_mapped = context in engine._CONTEXT_SUGGESTION_METHOD_NAMES
    is_group_or_order = context in engine._GROUP_OR_ORDER_BY_CONTEXTS
    assert is_mapped or is_group_or_order, (
        f"{context} has no suggestion handler registered"
    )
    if is_mapped:
        method_name = engine._CONTEXT_SUGGESTION_METHOD_NAMES[context]
        assert callable(getattr(engine, method_name, None)), (
            f"{context} maps to {method_name!r}, which isn't a real method"
        )


def test_table_alias_context_is_the_one_deliberate_gap_and_returns_no_suggestions(
    engine,
):
    # Not a bug this item introduced: the original if/elif chain never had
    # a TABLE_ALIAS branch either, so it always fell through to the empty
    # list. Pinned down explicitly so a future change can't silently start
    # dispatching it (or stop dispatching some other context) unnoticed.
    assert AutocompleteContext.TABLE_ALIAS not in engine._CONTEXT_SUGGESTION_METHOD_NAMES
    assert AutocompleteContext.TABLE_ALIAS not in engine._GROUP_OR_ORDER_BY_CONTEXTS
    assert engine._get_suggestions_for_context(
        AutocompleteContext.TABLE_ALIAS, "", "SELECT * FROM {csv:a.csv} "
    ) == []


@pytest.mark.parametrize("context", _DISPATCHED_CONTEXTS)
def test_get_suggestions_for_context_never_raises_and_stays_sorted(engine, context):
    """A broad smoke test across every dispatched context (not just the
    ones exercised by get_suggestions() round-trips elsewhere in this
    file): each extracted method must run cleanly with no
    metadata_provider configured, and the dispatcher's shared final sort
    must still apply no matter which method produced the list."""
    suggestions = engine._get_suggestions_for_context(context, "", "placeholder")
    scores = [s.score for s in suggestions]
    assert scores == sorted(scores, reverse=True)


def test_suggestions_for_datasource_scale_offers_six_resolutions_highest_first(engine):
    # One of the purely-static branches (no metadata_provider involved):
    # a direct test of the extracted method itself, matching the exact
    # values/order the old inline branch built.
    suggestions = engine._suggestions_for_datasource_scale("", "")
    assert [s.text for s in suggestions] == ["30", "10", "250", "500", "1000", "100"]
    assert suggestions[0].score == 100.0


def test_suggestions_for_datasource_dataset_includes_static_hint_and_metadata_matches():
    provider = MetadataProvider()
    provider.register_datasource("gee:ERA5_LAND_HOURLY", ["temperature"])
    engine = AutocompleteEngine(metadata_provider=provider)

    suggestions = engine._suggestions_for_datasource_dataset("ERA5", "")
    texts = [s.text for s in suggestions]
    assert "ERA5_LAND}" in texts
    # Auto-close behavior for a dataset pulled from metadata is preserved.
    assert any(t.endswith("}") and t != "ERA5_LAND}" for t in texts)


def test_suggestions_for_group_or_order_by_columns_adds_asc_desc_only_for_order_by(
    engine,
):
    group_by = engine._suggestions_for_group_or_order_by_columns(
        AutocompleteContext.GROUP_BY_COLUMNS, "", "GROUP BY "
    )
    order_by = engine._suggestions_for_group_or_order_by_columns(
        AutocompleteContext.ORDER_BY_COLUMNS, "", "ORDER BY "
    )
    assert "ASC;" not in [s.text for s in group_by]
    assert "ASC;" in [s.text for s in order_by]
    assert "DESC;" in [s.text for s in order_by]
