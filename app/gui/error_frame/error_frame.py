from typing import Any
import customtkinter as ctk

from app.gui.base_frame import BaseFrame
from app.gui.error_frame.error_details_popup import ErrorDetailsPopUp


class ErrorFrame(BaseFrame):
    def __init__(self, master: Any = None, **kwargs):
        super().__init__(master, **kwargs)
        self.error = "Errors:There is no errors"
        self.label = ctk.CTkLabel(self, text=self.error, anchor="w", justify="left")
        self.details_button = ctk.CTkButton(
            self, text="Details", command=self.open_error_details
        )

        self.label.pack(side="left", fill="both", expand=True, padx=10, pady=5)
        self.details_button.pack(side="right", padx=10, pady=5)

    def clear_error(self) -> None:
        self.error = "Errors:There is no errors"
        self.label.configure(text=self.error)

    def set_error(self, error: str) -> None:
        self.error = error

        if len(error_lines := error.split("\n")) > 2:
            self.label.configure(text="\n".join(error_lines[:2]) + "...")
        else:
            self.label.configure(text=self.error)

    def open_error_details(self) -> None:
        ErrorDetailsPopUp(self, error=self.error)
