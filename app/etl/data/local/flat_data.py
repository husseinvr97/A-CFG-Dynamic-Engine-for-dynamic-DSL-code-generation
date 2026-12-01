from abc import ABC
from enum import Enum
import os
import re
from typing import Any, override

import pandas as pd
from app.etl.data.base_data_types import (
    FieldPathBase,
    IExtractor,
    ILoader,
)


class FlatDataTypes(Enum):
    CSV = "csv"
    EXCEL = "excel"
    JSON = "json"
    XML = "xml"
    HTML = "html"


class IFlatData(FieldPathBase, IExtractor, ILoader, ABC):
    def __init__(self, path: str) -> None:
        FieldPathBase.__init__(self, path)


class CSVFlatData(IFlatData):
    def __init__(self, path: str) -> None:
        IFlatData.__init__(self, path)

    @override
    def extract(self) -> pd.DataFrame:
        return pd.read_csv(self.path)

    @override
    def load(self, data: pd.DataFrame, mode: str = "overwrite") -> None:
        # mode="overwrite" (the default - matches SELECT ... INTO and
        # UPDATE/DELETE writing back a whole table) replaces the file with
        # exactly `data`, same as this always did before. mode="append" is
        # for INSERT, which only ever builds a DataFrame of the newly
        # inserted row(s) - a plain data.to_csv(self.path, ...) in that case
        # used to replace the whole file with just those rows, silently
        # discarding every row already on disk. Appending (to_csv's own
        # mode="a") instead of overwriting fixes that; the header is
        # written only when the file doesn't already exist (or exists but
        # is empty, e.g. created and never written to), since a second
        # header row partway through the file would corrupt it for any
        # later read.
        if mode == "append":
            file_has_content = os.path.exists(self.path) and os.path.getsize(self.path) > 0
            return data.to_csv(self.path, mode="a", header=not file_has_content, index=False)
        return data.to_csv(self.path, index=False)


class EXCELFlatData(IFlatData):
    def __init__(self, path: str) -> None:
        IFlatData.__init__(self, path)

    @override
    def extract(self) -> pd.DataFrame:
        return pd.read_excel(self.path)

    @override
    def load(self, data: pd.DataFrame, mode: str = "overwrite") -> None:
        # mode="overwrite" (the default) replaces the file with exactly
        # `data` - used by SELECT ... INTO and by UPDATE/DELETE writing
        # back a whole modified/reduced table. mode="append" is for
        # INSERT, which only ever builds a DataFrame of the newly inserted
        # row(s). Unlike to_csv, to_excel has no simple append mode that
        # adds rows to an existing sheet, so appending means reading
        # whatever is already there, concatenating the new row(s) onto it,
        # and writing the combined result back as a whole file - still
        # "append" from the caller's perspective, just implemented by a
        # read-concat-write instead of to_csv's mode="a".
        #
        # This also drops the spurious index column data.to_excel used to
        # write by default (confirmed: round-tripping a single insert
        # produced a stray "Unnamed: 0" column holding the DataFrame's own
        # row index, e.g. 0, 1, 2...) - index=False is necessary here, not
        # just a cleanup: without it, every append's read-back would carry
        # that column forward as real data, NaN for whichever side of the
        # concat didn't have it that round, compounding into more and more
        # "Unnamed: 0"-style junk columns with every successive insert.
        if mode == "append" and os.path.exists(self.path):
            existing = pd.read_excel(self.path)
            combined = pd.concat([existing, data], ignore_index=True)
        else:
            combined = data
        return combined.to_excel(self.path, index=False)


class JSONFlatData(IFlatData):
    def __init__(self, path: str) -> None:
        IFlatData.__init__(self, path)

    @override
    def extract(self) -> pd.DataFrame:
        return pd.read_json(self.path)

    @override
    def load(self, data: pd.DataFrame, mode: str = "overwrite") -> None:
        # mode="overwrite" (the default) replaces the file with exactly
        # `data`. mode="append" is the same read-concat-write append as
        # EXCELFlatData.load above, and for the same reason: to_json has
        # no mode="a" that appends records to an existing file's
        # structure. Reading back with read_json and writing with to_json
        # using their shared defaults (same ones extract() above already
        # relies on) keeps this round-trip compatible with files this
        # engine already wrote before this fix. ignore_index=True avoids
        # duplicate index values in the combined frame across inserts
        # (to_json's default orient keys records by index, so a collision
        # would silently overwrite one record with another under the same
        # key).
        if mode == "append" and os.path.exists(self.path):
            existing = pd.read_json(self.path)
            combined = pd.concat([existing, data], ignore_index=True)
        else:
            combined = data
        return combined.to_json(self.path)


class XMLFlatData(IFlatData):
    def __init__(self, path: str) -> None:
        IFlatData.__init__(self, path)

    @override
    def extract(self) -> pd.DataFrame:
        return pd.read_xml(self.path)

    @override
    def load(self, data: pd.DataFrame, mode: str = "overwrite") -> None:
        def __sanitize_xml_tag_name(column_name: Any) -> str:
            tag_name = str(column_name)

            # handle empty column name
            if not tag_name:
                return "_"

            # Replace spaces with underscores
            tag_name = tag_name.replace(" ", "_")

            # Ensure it doesn't start with a number
            if tag_name[0].isdigit():
                tag_name = "_" + tag_name  # Prepend an underscore

            # Remove invalid characters (punctuation, special characters)
            tag_name = re.sub(r"[^A-Za-z0-9_-]", "", tag_name)

            # if tag_name becomes empty after removing invalid characters
            if not tag_name:
                return "_"
            # Handle colons (used only in namespaces)
            if ":" in tag_name:
                tag_name = tag_name.replace(":", "_")

            return tag_name

        # mode="overwrite" (the default) replaces the file with exactly
        # `data` (column names still sanitized, since tag-name validity
        # applies to any XML write, not just an appended one). mode=
        # "append" is the same read-concat-write append as EXCELFlatData/
        # JSONFlatData.load above. Sanitize the new data's column names
        # *before* reading the existing file back, not after
        # concatenating: whatever is already on disk was written by this
        # same sanitizer on a previous call, so its tag names are already
        # sanitized, while the incoming `data` isn't yet - concatenating
        # them first, while their column names still disagree (e.g.
        # existing "col_name" vs incoming "col name"), would line up as
        # two separate columns instead of one, each NaN on the rows that
        # came from the other side.
        sanitized_data = data.rename(columns=__sanitize_xml_tag_name)
        if mode == "append" and os.path.exists(self.path):
            existing = pd.read_xml(self.path)
            combined = pd.concat([existing, sanitized_data], ignore_index=True)
        else:
            combined = sanitized_data
        # index=False for the same reason as EXCELFlatData.load above:
        # to_xml writes the DataFrame's index as a real "index" element by
        # default, read_xml reads it back as an ordinary column rather
        # than restoring it as the actual index, and without index=False
        # this compounds on every append - confirmed directly: a second
        # insert's to_xml call crashed with "cannot insert level_0,
        # already exists", because to_xml's own internal reset_index()
        # found the fallback column names "index" and "level_0" already
        # taken by columns the previous round trip had left behind.
        return combined.to_xml(self.path, index=False)


class HTMLFlatData(IFlatData):
    def __init__(self, path: str) -> None:
        IFlatData.__init__(self, path)

    @override
    def extract(self) -> pd.DataFrame:
        # A "|N" suffix picks which table to read off a page with several
        # (1-indexed, e.g. "{html:page.html|2}" for the second <table> on
        # the page) - this used to be required unconditionally, which
        # meant a bare path with no suffix crashed here with "not enough
        # values to unpack" instead of just reading the page's one table.
        # That was never reachable from INSERT (its DATASOURCE never
        # includes a suffix - see HTMLFlatData.load below) since INSERT
        # never calls extract() on its own destination, but UPDATE/DELETE
        # do: both need to read a destination back before rewriting it,
        # through the exact same bare, no-suffix path INSERT already
        # writes with. Falling back to the first (0th) table when no "|"
        # is present fixes that, while a path that does include a
        # suffix keeps behaving exactly as before.
        if "|" in self.path:
            file_path, table_number = self.path.split("|", 1)
            return pd.read_html(file_path)[int(table_number) - 1]
        return pd.read_html(self.path)[0]

    @override
    def load(self, data: pd.DataFrame, mode: str = "overwrite") -> None:
        # mode="overwrite" (the default) replaces the file with exactly
        # `data`. mode="append" is the same read-concat-write append as
        # EXCELFlatData/JSONFlatData.load above. Unlike extract() above,
        # self.path here has no "|N" table number suffix - INSERT's
        # DATASOURCE never includes one, since writing always means the
        # one table this engine itself maintains in that file - so
        # read_html(self.path)[0] reads that same table straight back,
        # with no splitting needed.
        if mode == "append" and os.path.exists(self.path):
            existing = pd.read_html(self.path)[0]
            combined = pd.concat([existing, data], ignore_index=True)
        else:
            combined = data
        # index=False for the same reason as EXCELFlatData/XMLFlatData.load
        # above: to_html writes the DataFrame's index as its own table
        # column by default, read_html reads it back as an ordinary
        # "Unnamed: 0"-style column rather than restoring it as the actual
        # index, and without index=False this compounds on every append -
        # confirmed directly: a third insert produced "Unnamed: 0",
        # "Unnamed: 0.1" and "Unnamed: 0.2" columns, one more surviving
        # from each previous round trip.
        return combined.to_html(self.path, index=False)
