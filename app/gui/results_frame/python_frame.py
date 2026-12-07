from typing import Any
import black
import customtkinter as ctk

from app.gui.base_frame import BaseFrame


class PythonResultFrame(BaseFrame):
    def __init__(self, master: Any = None, **kwargs):
        super().__init__(master, **kwargs)
        self.label = ctk.CTkLabel(
            self, text="Python Code"  # , font=("Arial", 12, "bold")
        )
        self.code_textbox = ctk.CTkTextbox(self, wrap="none")
        self.copy_button = ctk.CTkButton(
            self, text="Copy to Clipboard", command=self.copy_to_clipboard
        )
        self.label.pack(pady=5)
        self.code_textbox.pack(fill="both", expand=True, padx=5)
        self.copy_button.pack(pady=5)

    def set_code(self, python_code: str) -> None:
        formatted_code = black.format_str(python_code, mode=black.FileMode())
        self.code_textbox.delete("1.0", "end")
        self.code_textbox.insert("1.0", formatted_code)

    def get_code(self) -> str:
        return self.code_textbox.get("1.0", "end-1c").strip()

    def clear_code(self) -> None:
        self.code_textbox.delete("1.0", "end")

    def copy_to_clipboard(self):
        # Copy the provided text to the clipboard
        self.clipboard_clear()
        self.clipboard_append(self.code_textbox.get("1.0", "end-1c").strip())
        self.update()
