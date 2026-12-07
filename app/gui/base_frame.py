"""
Shared base class for this app's ctk.CTkFrame subclasses.

Code-quality scan, item 4/12: roughly 10 classes across app/gui/** each
hand-spelled CTkFrame's own constructor signature - master, width,
height, corner_radius, border_width, bg_color, fg_color, border_color,
background_corner_colors, overwrite_preferred_drawing_method, **kwargs -
purely to forward every one of them positionally to super().__init__().

Checking the installed customtkinter==6.0.0 source (CTkFrame.__init__ in
customtkinter/windows/widgets/ctk_frame.py) confirms every one of those
repeated defaults is a verbatim restatement of CTkFrame's own defaults
(width=200, height=200, corner_radius=None, border_width=None,
bg_color="transparent", fg_color=None, border_color=None,
background_corner_colors=None, overwrite_preferred_drawing_method=None),
so the list changed no behavior - it was ~10 lines of copy-pasted
boilerplate, repeated across roughly 10 classes.

Subclassing BaseFrame instead of ctk.CTkFrame directly lets a subclass's
__init__ take and forward **kwargs only. Every call site in this codebase
already passes these (width=, fg_color=, etc.) by keyword rather than
positionally, so collapsing the signature down to **kwargs changes no
public behavior - it only removes the duplication.
"""

import customtkinter as ctk


class BaseFrame(ctk.CTkFrame):
    def __init__(self, master=None, **kwargs):
        super().__init__(master, **kwargs)
