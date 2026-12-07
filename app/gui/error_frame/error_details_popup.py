from typing import Any, Tuple
import customtkinter as ctk

from app.gui.base_frame import BaseFrame


class ErrorDetailsFrame(BaseFrame):
    def __init__(self, master: Any = None, error: str = "", **kwargs):
        super().__init__(master, **kwargs)

        self.error_textbox = ctk.CTkTextbox(self)
        self.error_textbox.insert("1.0", error)
        self.error_textbox.configure(state="disabled")
        self.copy_button = ctk.CTkButton(
            self, text="Copy to Clipboard", command=self.copy_to_clipboard
        )
        self.error_textbox.pack(fill="both", expand=True, padx=5)
        self.copy_button.pack(pady=5)

    def copy_to_clipboard(self):
        # Copy the provided text to the clipboard
        self.clipboard_clear()
        self.clipboard_append(self.error_textbox.get("1.0", "end-1c").strip())
        self.update()


class ErrorDetailsPopUp(ctk.CTkToplevel):
    def __init__(
        self,
        *args,
        fg_color: str | Tuple[str, str] | None = None,
        error: str = "",
        **kwargs
    ):
        super().__init__(*args, fg_color=fg_color, **kwargs)
        self.title("Errors")
        self.geometry("400x250")
        self.grab_set()
        self.error_frame = ErrorDetailsFrame(self, error=error)
        self.error_frame.pack(fill="both", expand=True)
        self.error_frame.pack_propagate(False)
