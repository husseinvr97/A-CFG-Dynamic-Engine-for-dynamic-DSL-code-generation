from typing import Any, Tuple, Optional, Dict
import logging
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.simpledialog as simpledialog
import customtkinter as ctk
from pandas import DataFrame

from app.gui.base_frame import BaseFrame
from app.gui.results_frame.table_result_frame.table_widget import TableWidget
from app.gui.results_frame.table_result_frame.visualization import visualize
from app.gui.results_frame.table_result_frame.map_visualization import MapVisualizationWindow
from app.gui.results_frame.table_result_frame.result_views import (
    RESULT_VIEWS,
    available_result_view_keys,
)

logger = logging.getLogger(__name__)


class TableResultFrame(BaseFrame):
    def __init__(self, master: Any = None, **kwargs):
        super().__init__(master, **kwargs)

        self.label = ctk.CTkLabel(
            self,
            text="Table",
        )
        
        # Label for GEE datasets info
        self.datasets_label = ctk.CTkLabel(
            self,
            text="",
            text_color="gray",
            font=("Arial", 9)
        )
        
        self.table = TableWidget(self)
        
        # Button frame for visualization buttons and table actions
        self.button_frame = ctk.CTkFrame(self, fg_color="transparent")

        self.sort_button = ctk.CTkButton(
            self.button_frame,
            text="Sort",
            command=self.sort_by_selected_column,
            width=100,
        )
        self.delete_column_button = ctk.CTkButton(
            self.button_frame,
            text="Delete Column",
            command=self.delete_selected_column,
            width=120,
            fg_color="#B03E3E",
            hover_color="#862C2C",
        )
        self.compute_column_button = ctk.CTkButton(
            self.button_frame,
            text="Compute Column",
            command=self.add_computed_column,
            width=150,
        )
        
        # Add "Save CSV" button
        self.save_csv_button = ctk.CTkButton(
            self.button_frame,
            text="Save CSV",
            command=self.save_table_csv,
            width=120,
            fg_color="#3E6BB0",
            hover_color="#2C5186"
        )

        # Result-view buttons ("Show Visualization" / "Show on Map", and any
        # further view added to RESULT_VIEWS in the future) are built from
        # that registry instead of one hardcoded CTkButton per view - see
        # result_views.py.
        self._result_view_buttons: Dict[str, ctk.CTkButton] = {}
        for view in RESULT_VIEWS:
            style_kwargs: Dict[str, str] = {}
            if view.fg_color:
                style_kwargs["fg_color"] = view.fg_color
            if view.hover_color:
                style_kwargs["hover_color"] = view.hover_color
            self._result_view_buttons[view.key] = ctk.CTkButton(
                self.button_frame,
                text=view.label,
                command=lambda view=view: getattr(self, view.open_method)(),
                width=view.width,
                **style_kwargs,
            )

        # Store table data for filtering and sorting
        self.full_data: DataFrame = DataFrame()
        self.current_view: DataFrame = DataFrame()
        self.gee_metadata: Optional[Dict] = None
        
        self.table_theme = ""
        self.label.pack(pady=5)
        self.datasets_label.pack(pady=2)
        self.table.pack(fill="both", expand=True, padx=5)
        self.table.pack_propagate(False)
        
        # Pack buttons side by side
        self.button_frame.pack(pady=5)
        self.sort_button.pack(side="left", padx=4)
        self.delete_column_button.pack(side="left", padx=4)
        self.compute_column_button.pack(side="left", padx=4)
        self._result_view_buttons["chart"].pack(side="left", padx=4)
        self.save_csv_button.pack(side="left", padx=4)
        self._result_view_buttons["map"].pack(side="left", padx=4)

        # Show/hide each result-view button according to its own
        # availability rule (e.g. the map view only becomes available once
        # a GEE query's metadata is set - see set_gee_metadata() below).
        self._refresh_result_view_visibility()
        
        if ctk.get_appearance_mode().lower() == "dark":
            self.change_table_theme("dark")
        else:
            self.table_theme = "light"

    def set_table(self, data_frame: DataFrame) -> None:
        self.full_data = data_frame.copy()
        self.current_view = data_frame.copy()
        self.table.set_data(self.current_view)

    def get_table(self) -> DataFrame:
        return self.table.get_data()

    def clear_table(self) -> None:
        self.table.reset_data()
        self.full_data = DataFrame()
        self.current_view = DataFrame()
        # Clear GEE metadata when table is cleared
        self.gee_metadata = None
        # Hide any result-view button that's no longer available (currently
        # just the map view, which needs GEE metadata).
        self._refresh_result_view_visibility()

    def set_gee_metadata(self, metadata: Optional[Dict]) -> None:
        """Store Google Earth Engine query metadata and show/hide result-view buttons"""
        self.gee_metadata = metadata

        if metadata is not None:
            # Format metadata for display
            if isinstance(metadata, list):
                dataset_names = ", ".join([m['dataset'] for m in metadata])
                self.datasets_label.configure(text=f"Datasets: {dataset_names}")
                logger.debug(f"GEE datasets: {dataset_names}")
            else:
                self.datasets_label.configure(text=f"Dataset: {metadata['dataset']}")
                logger.debug(f"GEE dataset: {metadata['dataset']}")
        else:
            # Hide the datasets label for non-GEE queries
            self.datasets_label.configure(text="")

        # Show/hide each result-view button according to its own
        # availability rule (see result_views.py).
        self._refresh_result_view_visibility()

    def _refresh_result_view_visibility(self) -> None:
        """Show every result-view button RESULT_VIEWS currently makes
        available, and hide the rest - the single place that decides this,
        replacing what used to be a separate map_button.pack()/pack_forget()
        call duplicated across __init__, set_gee_metadata() and
        clear_table()."""
        visible_keys = available_result_view_keys(self)
        for view in RESULT_VIEWS:
            button = self._result_view_buttons[view.key]
            if view.key in visible_keys:
                button.pack(side="left", padx=4)
            else:
                button.pack_forget()

    def _open_chart_view(self) -> None:
        """Open the standard chart/count-plot/histogram visualizer"""
        visualize(self, self.get_table())

    def show_map(self):
        """Open enhanced map visualization window with data"""
        # Pass both metadata and actual data to the map window
        MapVisualizationWindow(self, self.gee_metadata, self.get_table())

    def change_table_theme(self, theme: str) -> None:
        self.table_theme = theme
        self.table.sheet.change_theme(theme.lower() + " blue")

    # ------------------------------------------------------------------
    # Table actions (Sort / Delete Column / Compute Column / Save CSV)
    # ------------------------------------------------------------------
    def _get_selected_column(self) -> Optional[int]:
        """Return the index of the selected column (or the column of the
        selected cell), or None if nothing is selected."""
        sheet = self.table.sheet
        try:
            columns = sorted(sheet.get_selected_columns())
            if columns:
                return int(columns[0])
            current = sheet.get_currently_selected()
            column = getattr(current, "column", None)
            if column is not None:
                return int(column)
        except Exception:
            pass
        return None

    def _require_table_and_column(self) -> Optional[Tuple[DataFrame, int]]:
        """Shared checks: table has data and a column is selected."""
        df = self.get_table()
        if df.empty and len(df.columns) == 0:
            messagebox.showinfo("No data", "The table is empty.", parent=self)
            return None
        index = self._get_selected_column()
        if index is None or index >= len(df.columns):
            messagebox.showinfo(
                "Select a column",
                "Click a column header (or any cell in the column) first.",
                parent=self,
            )
            return None
        return df, index

    def sort_by_selected_column(self) -> None:
        checked = self._require_table_and_column()
        if checked is None:
            return
        df, index = checked
        name = df.columns[index]
        ascending = messagebox.askyesnocancel(
            "Sort",
            f"Sort by '{name}'.\n\nYes = ascending\nNo = descending",
            parent=self,
        )
        if ascending is None:
            return
        try:
            sorted_df = df.sort_values(
                by=df.columns[index], ascending=ascending, kind="stable", na_position="last"
            )
        except TypeError:
            # Mixed types in the column: fall back to sorting as text
            sorted_df = df.sort_values(
                by=df.columns[index],
                ascending=ascending,
                kind="stable",
                key=lambda col: col.astype(str),
            )
        self.set_table(sorted_df.reset_index(drop=True))

    def delete_selected_column(self) -> None:
        checked = self._require_table_and_column()
        if checked is None:
            return
        df, index = checked
        name = df.columns[index]
        if not messagebox.askyesno(
            "Delete column", f"Delete column '{name}' from the table?", parent=self
        ):
            return
        keep = [i for i in range(len(df.columns)) if i != index]
        self.set_table(df.iloc[:, keep].copy())

    def add_computed_column(self) -> None:
        df = self.get_table()
        if len(df.columns) == 0:
            messagebox.showinfo("No data", "The table is empty.", parent=self)
            return
        new_name = simpledialog.askstring(
            "Compute column", "Name of the new column:", parent=self
        )
        if not new_name or not new_name.strip():
            return
        new_name = new_name.strip()
        if new_name in df.columns:
            if not messagebox.askyesno(
                "Column exists",
                f"'{new_name}' already exists. Overwrite it?",
                parent=self,
            ):
                return
        expression = simpledialog.askstring(
            "Compute column",
            "Expression using existing columns, e.g.  price * quantity\n"
            "(wrap names containing spaces in backticks: `unit price` * 2)",
            parent=self,
        )
        if not expression or not expression.strip():
            return
        try:
            result = df.eval(expression.strip())
            df = df.copy()
            df[new_name] = result
        except Exception as e:
            messagebox.showerror(
                "Compute column", f"Could not evaluate the expression:\n{e}", parent=self
            )
            return
        self.set_table(df)

    def save_table_csv(self) -> None:
        df = self.get_table()
        if len(df.columns) == 0:
            messagebox.showinfo("No data", "There is no table to save.", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save table as CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            df.to_csv(path, index=False, encoding="utf-8-sig")
        except Exception as e:
            messagebox.showerror("Save CSV", f"Could not save the file:\n{e}", parent=self)
            return
        messagebox.showinfo("Save CSV", f"Saved {len(df)} rows to:\n{path}", parent=self)