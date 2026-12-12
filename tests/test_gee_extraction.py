"""
Regression tests for known issue #7: Google Earth Engine's point-coordinate
query form was broken.

Background: GoogleEarthAPIDataCollector.collect() (the point-coordinate
extraction path, used by every `{project|dataset|start|end|lon|lat|scale}`
GEE query without an AREA(...) clause) took no `dataset` argument at all and
unconditionally queried "ECMWF/ERA5_LAND/DAILY_AGGR", then ran the result
through __process_data(), which only knows how to derive ERA5-specific
weather columns and raises a KeyError against any other dataset's bands.
Worse, its only caller - GEEDataExtractor.extract(), in remote_data.py -
always called it with a `satellite=<requested dataset>` keyword argument,
which the old signature didn't accept at all, so every single call raised a
TypeError before ever reaching Earth Engine, regardless of what dataset was
asked for. This matches known issue #7 exactly: "hardcoded to the wrong
dataset, always errors".

The fix gives collect() a `dataset` parameter and routes it through
__load_generic_dataset - the same band-homogenizing, arbitrary-dataset
loader collect_area() already uses (successfully) for the AREA(...) polygon
form - instead of the old ERA5-only path. remote_data.py's call site was
updated to pass `dataset=` (not `satellite=`) to match.

These tests exercise the real production code path (GEEDataExtractor.extract
-> GoogleEarthAPIDataCollector.collect/collect_area -> __load_generic_dataset
/__load_area_from_dataset) with a fake `ee` module standing in for the real
earthengine-api, since the real one needs live Google Cloud authentication
and network access this sandbox doesn't have. The fakes only stand in for
Earth Engine's own API surface (ee.Geometry.Point/Polygon,
ee.ImageCollection, ee.Image) - none of QueryFlow's own code is faked.
"""

from unittest import mock

import pandas as pd
import pytest

from app.etl.data.remote.remote_data import GEEDataExtractor


class _FakeEEException(Exception):
    pass


class _FakeImage:
    def __init__(self, *args, **kwargs):
        pass

    def bandNames(self):
        return ["band_a", "band_b"]


class _FakeImageCollection:
    """Stands in for ee.ImageCollection. Records every dataset name (or
    Image list) it was constructed with, so tests can assert exactly what
    reached Earth Engine - this is how we catch the dataset being silently
    swapped for a hardcoded one."""

    def __init__(self, dataset_or_list):
        _FakeImageCollection.constructed_with.append(dataset_or_list)
        self._dataset = dataset_or_list

    constructed_with = []

    def filterDate(self, start, end):
        return self

    def limit(self, n):
        return self

    def size(self):
        class _Size:
            def getInfo(_self):
                return 1

        return _Size()

    def first(self):
        return _FakeImage()

    def select(self, bands):
        return self

    def mosaic(self):
        return _FakeImage()

    def getRegion(self, point_or_polygon, scale):
        class _Region:
            def getInfo(_self):
                return [
                    ["id", "longitude", "latitude", "time", "band_a", "band_b"],
                    ["pt1", 31.2, 29.9, 1700000000000, 1.1, 2.2],
                ]

        return _Region()


class _FakeGeometry:
    @staticmethod
    def Point(coords):
        return ("POINT", tuple(coords))

    @staticmethod
    def Polygon(coords):
        return ("POLYGON", coords)


@pytest.fixture
def fake_ee():
    """Patches the `ee` name inside google_earth_api_data_collector (the
    only module that touches the real earthengine-api) with a fake that
    needs no live Google Cloud auth or network access, and resets the
    dataset-name recorder for each test."""
    _FakeImageCollection.constructed_with = []

    fake = mock.MagicMock()
    fake.Authenticate = lambda: None
    fake.Initialize = lambda project=None: None
    fake.ImageCollection = _FakeImageCollection
    fake.Image = _FakeImage
    fake.Geometry = _FakeGeometry
    fake.EEException = _FakeEEException

    with mock.patch(
        "app.etl.data.remote.gee.google_earth_api_data_collector.ee", fake
    ):
        yield fake


def test_point_query_passes_the_requested_dataset_through(fake_ee):
    # Before the fix, this call raised TypeError (collect() didn't accept a
    # dataset/satellite argument at all) before ever reaching Earth Engine.
    path = "{myproj|MODIS/061/MOD11A1|2024-01-01|2024-01-31|31.2|29.9|1000}"
    df = GEEDataExtractor(path).extract()

    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    # The dataset that actually reached ee.ImageCollection() must be the one
    # requested in the query - not a hardcoded "ECMWF/ERA5_LAND/DAILY_AGGR".
    assert _FakeImageCollection.constructed_with == ["MODIS/061/MOD11A1"]


def test_point_query_for_a_non_era5_dataset_does_not_require_era5_bands(fake_ee):
    # Before the fix, even a hypothetically-signature-compatible call would
    # still have run the result through __process_data(), which unpacks
    # ERA5-specific band names (temperature_2m, soil_temperature_level_1,
    # ...) via raw dict/column access and would KeyError on any other
    # dataset's bands. The fix drops that ERA5-only post-processing for the
    # generic point path entirely, so an arbitrary dataset's own bands
    # (here "band_a"/"band_b", nothing like an ERA5 band) come back as-is.
    path = "{myproj|USGS/SRTMGL1_003|2024-01-01|2024-01-31|31.2|29.9|30}"
    df = GEEDataExtractor(path).extract()

    assert set(df.columns) >= {"band_a", "band_b"}


def test_point_query_with_multiple_datasets_still_auto_joins(fake_ee):
    path = (
        "{myproj|[MODIS/061/MOD11A1,USGS/SRTMGL1_003]"
        "|2024-01-01|2024-01-31|31.2|29.9|1000}"
    )
    df = GEEDataExtractor(path).extract()

    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    # Quality-scan note (item 12/12: multi-dataset fetches now run
    # concurrently via a thread pool - see _fetch_all() in remote_data.py)
    # - which of several worker threads actually calls ee.ImageCollection()
    # first is unspecified, so this only asserts which datasets reached
    # Earth Engine, not the order _FakeImageCollection recorded them being
    # constructed in. The joined output's own row/column ordering is
    # unaffected: _fetch_all() still returns per-dataset results in
    # `datasets` order regardless of completion order, which is what the
    # auto-join loop actually combines.
    assert set(_FakeImageCollection.constructed_with) == {
        "MODIS/061/MOD11A1",
        "USGS/SRTMGL1_003",
    }
    assert len(_FakeImageCollection.constructed_with) == 2


def test_area_polygon_form_is_unaffected_by_the_point_form_fix(fake_ee):
    # collect_area()/__load_area_from_dataset() were already correct and
    # untouched by this fix - confirm the point-form fix didn't regress them.
    path = (
        "{myproj|MODIS/061/MOD11A1|2024-01-01|2024-01-31|_|_|_|"
        "AREA((31.0,29.5),(31.5,29.5),(31.5,30.0),(31.0,30.0))}"
    )
    df = GEEDataExtractor(path).extract()

    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    assert _FakeImageCollection.constructed_with == ["MODIS/061/MOD11A1"]
