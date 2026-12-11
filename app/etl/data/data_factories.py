"""
Factories that turn a DATASOURCE's type string (e.g. "csv", "mssql", "gee")
into the IExtractor/ILoader implementation that handles it.

This used to be a two-step dispatch in each factory: a private
__getType() first mapped the string to a member of one of four Enums
(DatabaseTypes, FlatDataTypes, MediaTypes, RemoteDataTypes), and create()
then mapped that Enum member to a concrete class via a match/case block -
duplicated near-identically between ExtractorDataFactory and
LoaderDataFactory. The Enums existed only to carry a value from __getType()
to the match/case right after it; nothing else in the codebase ever
referenced them.

Both steps are replaced here with one: a registry (a plain dict) mapping
every supported type string - including its aliases - directly to the
constructor that builds it. Adding a new supported type going forward is a
one-line addition to the relevant registry instead of touching an Enum
class's members *and* a match/case block in lockstep; the four now-unused
Enums (and their now-unused `from enum import Enum` imports) have been
removed from app/etl/data/local/database.py, flat_data.py, media.py and
app/etl/data/remote/remote_data.py accordingly.
"""

from typing import Callable

from app.etl.data.base_data_types import IExtractor, ILoader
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

# Types that can be both extracted from and loaded into (a database table
# or a flat file) - shared as-is between ExtractorDataFactory and
# LoaderDataFactory below.
_DATABASE_AND_FLAT_FILE_REGISTRY: dict[str, Callable[[str], object]] = {
    "mssql": MSSQLDatabase,
    "sqlite": SQLITEDatabase,
    "json": JSONFlatData,
    "html": HTMLFlatData,
    "csv": CSVFlatData,
    "xml": XMLFlatData,
    "excel": EXCELFlatData,
}


class ExtractorDataFactory:
    # Extraction additionally supports media (images/video) and remote
    # (Google Earth Engine) sources. Those only ever act as a SELECT's
    # DATASOURCE, never as an INSERT/UPDATE/SELECT...INTO destination, so
    # LoaderDataFactory's registry below doesn't include them - same split
    # the old two factories' __getType()/match blocks already had.
    _REGISTRY: dict[str, Callable[[str], IExtractor]] = {
        **_DATABASE_AND_FLAT_FILE_REGISTRY,
        "video": VideoMaximumBirdsInFrameMedia,
        "images": BirdImagesMedia,
        "folder": BirdImagesMedia,
        "image": BirdImagesMedia,
        "google_earth_engine": GEEDataExtractor,
        "gee": GEEDataExtractor,
    }

    @classmethod
    def create(cls, type: str, path: str) -> IExtractor:
        constructor = cls._REGISTRY.get(type.lower())
        if constructor is None:
            raise ValueError(type + " is not supported datasource type")
        return constructor(path)


class LoaderDataFactory:
    _REGISTRY: dict[str, Callable[[str], ILoader]] = _DATABASE_AND_FLAT_FILE_REGISTRY

    @classmethod
    def create(cls, type: str, path: str) -> ILoader:
        constructor = cls._REGISTRY.get(type.lower())
        if constructor is None:
            raise ValueError(type + " is not supported data destination type")
        return constructor(path)
