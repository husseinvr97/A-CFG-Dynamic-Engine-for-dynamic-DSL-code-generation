from typing import Any
import customtkinter as ctk

from app.gui.base_frame import BaseFrame
from app.gui.results_frame.python_frame import PythonResultFrame
from app.gui.results_frame.table_result_frame.table_frame import TableResultFrame


class ResultsFrame(BaseFrame):
    def __init__(self, master: Any = None, **kwargs):
        super().__init__(master, **kwargs)
        self.python_section = PythonResultFrame(self)
        self.table_section = TableResultFrame(self)
        self.python_section.pack(side="left", fill="both", expand=True, padx=5)
        self.python_section.pack_propagate(False)
        self.table_section.pack(side="right", fill="both", expand=True, padx=5)