from typing import Any
from tksheet import Sheet
from pandas import DataFrame
import customtkinter as ctk

from app.gui.base_frame import BaseFrame


class TableWidget(BaseFrame):
    def __init__(self, master: Any = None, **kwargs):
        super().__init__(master, **kwargs)
        self.data = DataFrame()
        self.sheet = Sheet(self)
        self.sheet.enable_bindings("all")
        self.sheet.pack(fill="both", expand=True)

    def set_data(self, data: DataFrame) -> None:
        self.reset_data()
        self.data = data
        self.sheet.set_data(data=self.data.values.tolist())
        self.sheet.set_header_data(list(self.data.columns))

    def get_data(self) -> DataFrame:
        total_columns = self.sheet.total_columns()
        if not total_columns:
            return DataFrame()

        headers = [self.sheet.get_header_data(c) for c in range(total_columns)]
        rows = self.sheet.get_sheet_data(get_displayed=False, get_header=False)
        if not rows:
            return DataFrame(columns=headers)
        return DataFrame(rows, columns=headers)

    def reset_data(self) -> None:
        self.data = DataFrame()
        self.sheet.reset()
