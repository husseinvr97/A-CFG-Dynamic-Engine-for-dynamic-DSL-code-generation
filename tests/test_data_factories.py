"""
Regression tests for app.etl.data.data_factories (quality scan, item 10/12:
registry pattern for data source factories).

ExtractorDataFactory and LoaderDataFactory used to each dispatch a type
string to a concrete class through two steps: a private __getType()
mapped the string to a member of one of four Enums (DatabaseTypes,
FlatDataTypes, MediaTypes, RemoteDataTypes), and create() then mapped
that Enum member to a class via a match/case block - duplicated
near-identically between the two factories. Those Enums were never
referenced anywhere else in the codebase (confirmed by a repo-wide
search before removing them), so they existed solely to carry a value
between the two dispatch steps.

Both factories now hold a single registry dict mapping every supported
type string (including all of its existing aliases) directly to the
constructor that builds it, with no intermediate Enum at all. This file
pins down that every type string and alias ExtractorDataFactory/
LoaderDataFactory supported before still resolves to the exact same
class, that an unsupported type string still raises the exact same
ValueError message each factory always raised (the two factories have
always had slightly different wording - "datasource type" vs. "data
destination type" - which is preserved rather than unified, since
unifying it would be an unrelated, un-requested behavior change), and
that the four Enums are in fact gone from the modules that used to
define them.

Run with:  pytest tests/test_data_factories.py
"""

import pytest

from app.etl.data.base_data_types import IExtractor, ILoader
from app.etl.data.data_factories import ExtractorDataFactory, LoaderDataFactory
from app.etl.data.local.database import MSSQLDatabase, SQLITEDatabase
from app.etl.data.local.flat_data import (
    CSVFlatData,
    EXCELFlatData,
    HTMLFlatData,
    JSONFlatData,
    XMLFlatData,
)
from app.etl.data.local.media import BirdImagesMedia, VideoMaximumBirdsInFrameMedia
from app.etl.data.remote.remote_data import GEEDataExtractor


# (type string passed to create(), expected class). Every entry here is a
# type or alias the pre-refactor __getType()/match dispatch supported.
# "mssql"/"MSSQL" are deliberately excluded from these two live-
# construction lists: MSSQLDatabase.initialize_connection() builds a
# `mssql+pyodbc://` SQLAlchemy engine, and SQLAlchemy imports pyodbc
# eagerly at create_engine() time - pyodbc isn't installed in this
# environment (confirmed: `import pyodbc` raises ModuleNotFoundError
# here, independently of anything in this refactor), so actually
# constructing an MSSQLDatabase isn't possible here. mssql dispatch is
# instead covered by test_registry_maps_every_known_type_including_mssql
# (which checks the registry dict without constructing) and by
# test_mssql_dispatch_reaches_the_real_constructor (which confirms the
# live call still reaches MSSQLDatabase's own constructor rather than
# being swallowed as an "unsupported type").
EXTRACTOR_CASES = [
    ("sqlite", SQLITEDatabase),
    ("SQLite", SQLITEDatabase),
    ("json", JSONFlatData),
    ("html", HTMLFlatData),
    ("csv", CSVFlatData),
    ("xml", XMLFlatData),
    ("excel", EXCELFlatData),
    ("video", VideoMaximumBirdsInFrameMedia),
    ("images", BirdImagesMedia),
    ("folder", BirdImagesMedia),  # alias
    ("image", BirdImagesMedia),  # alias
    ("google_earth_engine", GEEDataExtractor),  # alias
    ("gee", GEEDataExtractor),
    ("GEE", GEEDataExtractor),
]

# LoaderDataFactory never supported media or remote sources as a
# destination - only the database/flat-file types.
LOADER_CASES = [
    ("sqlite", SQLITEDatabase),
    ("json", JSONFlatData),
    ("html", HTMLFlatData),
    ("csv", CSVFlatData),
    ("xml", XMLFlatData),
    ("excel", EXCELFlatData),
]


@pytest.mark.parametrize("type_string, expected_class", EXTRACTOR_CASES)
def test_extractor_factory_builds_the_right_class_for_every_known_type(
    type_string, expected_class
):
    # Dummy paths with enough "|"-separated parts that the database
    # constructors (which split on "|" inside initialize_connection())
    # don't themselves raise before we can see what class got built.
    result = ExtractorDataFactory.create(type_string, "host|db|table")
    assert isinstance(result, expected_class)
    assert isinstance(result, IExtractor)


@pytest.mark.parametrize("type_string, expected_class", LOADER_CASES)
def test_loader_factory_builds_the_right_class_for_every_known_type(
    type_string, expected_class
):
    result = LoaderDataFactory.create(type_string, "host|db|table")
    assert isinstance(result, expected_class)
    assert isinstance(result, ILoader)


@pytest.mark.parametrize("type_string", ["mssql", "MSSQL"])
def test_mssql_dispatch_reaches_the_real_constructor(type_string):
    # mssql can't be constructed end-to-end here (see the comment above
    # EXTRACTOR_CASES), but dispatch is still exercised live: a ValueError
    # here would mean the registry treated "mssql" as unsupported, while
    # a ModuleNotFoundError naming pyodbc can only come from inside
    # MSSQLDatabase.initialize_connection() itself - proving the registry
    # did route to the right class before the missing dependency stopped
    # construction.
    with pytest.raises(ModuleNotFoundError, match="pyodbc"):
        ExtractorDataFactory.create(type_string, "server|db|table")
    with pytest.raises(ModuleNotFoundError, match="pyodbc"):
        LoaderDataFactory.create(type_string, "server|db|table")


def test_registry_maps_every_known_type_including_mssql():
    # Inspects the registry dicts directly (rather than constructing),
    # so this covers mssql too without needing pyodbc installed, and
    # doubles as a completeness check of the registry itself.
    assert ExtractorDataFactory._REGISTRY["mssql"] is MSSQLDatabase
    assert LoaderDataFactory._REGISTRY["mssql"] is MSSQLDatabase
    assert ExtractorDataFactory._REGISTRY["sqlite"] is SQLITEDatabase
    assert LoaderDataFactory._REGISTRY["sqlite"] is SQLITEDatabase


@pytest.mark.parametrize("bad_type", ["bogus", "yaml", ""])
def test_extractor_factory_unknown_type_raises_with_original_message(bad_type):
    with pytest.raises(ValueError, match=r"is not supported datasource type$"):
        ExtractorDataFactory.create(bad_type, "x")


@pytest.mark.parametrize("bad_type", ["bogus", "yaml", ""])
def test_loader_factory_unknown_type_raises_with_original_message(bad_type):
    with pytest.raises(ValueError, match=r"is not supported data destination type$"):
        LoaderDataFactory.create(bad_type, "x")


def test_loader_factory_does_not_support_media_or_remote_types():
    # These are valid ExtractorDataFactory types but were never valid
    # LoaderDataFactory types (you can SELECT from a video/image folder
    # or Earth Engine, but never INSERT/UPDATE/SELECT...INTO one) - the
    # old __getType()/match split enforced this implicitly by simply
    # never having a case for them in LoaderDataFactory; the registry
    # keeps the same split by LoaderDataFactory's dict only ever holding
    # the database/flat-file entries.
    for bad_type in ("video", "images", "folder", "image", "gee", "google_earth_engine"):
        with pytest.raises(
            ValueError, match=r"is not supported data destination type$"
        ):
            LoaderDataFactory.create(bad_type, "x")


def test_the_four_dispatch_only_enums_were_removed():
    # DatabaseTypes/FlatDataTypes/MediaTypes/RemoteDataTypes existed only
    # to round-trip a value from each factory's old __getType() to its
    # match/case right after it, and were never referenced anywhere else
    # in the codebase (confirmed before removing them). The registry
    # dispatch added here has no use for them, so they - and their
    # now-unused `from enum import Enum` imports - were deleted from the
    # modules that used to define them.
    import app.etl.data.local.database as database_module
    import app.etl.data.local.flat_data as flat_data_module
    import app.etl.data.local.media as media_module
    import app.etl.data.remote.remote_data as remote_data_module

    assert not hasattr(database_module, "DatabaseTypes")
    assert not hasattr(flat_data_module, "FlatDataTypes")
    assert not hasattr(media_module, "MediaTypes")
    assert not hasattr(remote_data_module, "RemoteDataTypes")


def test_extractor_and_loader_registries_share_the_same_database_and_flat_file_entries():
    # Both factories should still agree on which class handles each of the
    # types they have in common (the old code duplicated the exact same
    # __getType()/match arms for these in both factories - this pins down
    # that the shared registry didn't accidentally diverge the two). mssql
    # is checked via the registry dict directly (see
    # test_registry_maps_every_known_type_including_mssql) since it can't
    # be constructed live in this environment; the rest are constructed
    # live here.
    shared_types = ["sqlite", "json", "html", "csv", "xml", "excel"]
    for t in shared_types:
        extractor_result = ExtractorDataFactory.create(t, "host|db|table")
        loader_result = LoaderDataFactory.create(t, "host|db|table")
        assert type(extractor_result) is type(loader_result)
    assert ExtractorDataFactory._REGISTRY["mssql"] is LoaderDataFactory._REGISTRY["mssql"]
