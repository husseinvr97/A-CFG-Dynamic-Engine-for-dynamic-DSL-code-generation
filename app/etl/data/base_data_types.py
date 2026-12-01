from pandas import DataFrame
from abc import ABC, abstractmethod


class FieldPathBase:
    def __init__(self, path: str):
        self.path = path


class IExtractor(ABC):
    @abstractmethod
    def extract(self) -> DataFrame:
        pass


class ILoader(ABC):
    # `mode` distinguishes two genuinely different write operations that
    # share this one interface:
    #   - "overwrite": the destination should end up containing exactly
    #     `data` (used for SELECT ... INTO, and for UPDATE/DELETE writing
    #     back a whole modified/reduced table).
    #   - "append": `data` should be added to whatever is already at the
    #     destination (used for INSERT, which only ever builds a
    #     DataFrame of the newly inserted row(s)).
    # Each implementation picks its own default to match what calling it
    # with no explicit mode has always meant for that destination kind
    # (see app.etl.core.load, which only forwards `mode` when a caller
    # explicitly asked for one, instead of forcing every destination
    # type onto the same default).
    @abstractmethod
    def load(self, data: DataFrame, mode: str = "overwrite") -> None:
        pass
