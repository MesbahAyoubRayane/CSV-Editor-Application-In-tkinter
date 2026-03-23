import pathlib as plib
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog, simpledialog, messagebox
from typing import Any, Callable, Final, Iterable, Literal


type TupleOfCallbacks = tuple[Callable[[Any],None],...]

class StateManager:
    """
    This class manage the CsvEditor Inner State, the caller can declare a variable and bind callbacks to it and when the variable is modified the callbacks are invoked automatically
    """

    DEFAULT_HISTORY_SIZE: Final[int] = 50

    def __init__(self) -> None:
        self._state: dict[str, tuple[Any, TupleOfCallbacks]] = {}
        self._history: list[dict[str, Any]] = [] # used to implement undo logic
        self._future: list[dict[str, Any]] = [] # used to implement redo logic

    def __setitem__(self, key: str, value: Any) -> None:
        """
        if `key` already exists mutate state and call callbacks, else register the `key` and initialize the `value` without calling any callbacks,
        it is very adviced to ensure `value` is an immutable variable.
        """
        if key not in self._state:
            self._state[key] = (value, ())
            return None
        _, callbacks = self._state[key]
        self._state[key] = (value, callbacks)
        for func in callbacks:
            func(value)

    def __getitem__(self, key: str):
        return self._state.get(key, (None,))[0]

    def bind(self, key: str, func: Callable[[Any], None]):
        if key not in self._state:
            raise KeyError(f"No varibale is linked to the provided key {key}")
        v, callbacks = self._state[key]
        self._state[key] = (v, callbacks + (func,))
        return None

    @property
    def current_state(self) -> dict[str, tuple[Any, TupleOfCallbacks]]:
        from copy import deepcopy
        return deepcopy(self._state)

    def take_snapshot(self) :
        # save the state to history
        self._history.append(self.current_state)
        if len(self._history) > self.DEFAULT_HISTORY_SIZE:
            self._history.pop(0)
        self._future.clear()

    def clear_snapshot_history(self) :
        self._history.clear()
        self._future.clear()

    def undo(self) :
        if self._history:
            self._future.append(self.current_state)
            self._state = self._history.pop()
            self._notify_all()

    def redo(self):
        if self._future:
            self._history.append(self._state)
            self._state = self._future.pop()
            self._notify_all()

    def _notify_all(self) -> None:
        for _, (v, callbacks) in self._state.items():
            for callback in callbacks:
                callback(v)
        return None


class CsvEditor(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.option_add("*tearoff", 0)
        self.geometry("300x400")
        self.title("unsaved.csv")
        self.state_manager = StateManager()
        self.state_manager["sheet.csvfilepath"] = None  # Path | None
        self.state_manager["sheet.isdirty?"] = False  # bool
        self.state_manager["sheet.headers"] = ()  # tuple[str,...]
        self.state_manager["sheet.rows"] = ()  # tuple[tuple[str,...],...]

        # method for building the UI, called only once, never called again
        self._build_view_menu()
        self._build_view_sheet()

        # define and links the callbacks
        self.state_manager.bind("sheet.csvfilepath", self._refresh_view_title)
        self.state_manager.bind("sheet.isdirty?", self._refresh_view_title)
        self.state_manager.bind("sheet.headers", self._refresh_view_header)
        self.state_manager.bind("sheet.rows", self._refresh_view_rows)

        # Tk level binding
        self.protocol("WM_DELETE_WINDOW", self._control_quit)
        self._sheet.bind("<Double-1>", self._control_edit_cell)

    def _control_new_file(self) -> None:
        if "abort" == self._helper_passive_save():
            return None
        self.state_manager["sheet.csvfilepath"] = None  # Path | None
        self.state_manager["sheet.isdirty?"] = False  # bool
        self.state_manager["sheet.headers"] = ()  # tuple[str,...]
        self.state_manager["sheet.rows"] = ()  # tuple[tuple[str,...],...]
        self.state_manager.clear_snapshot_history()
        return None

    def _control_open_file(self) -> None:
        if "abort" == self._helper_passive_save():
            return None
        if not (
            path_str := filedialog.askopenfilename(
                title="Select a CSV file",
                filetypes=[("CSV files", "*.csv")],
            )
        ):
            return None
        if not path_str.lower().endswith(".csv"):
            messagebox.showerror(
                "Unvalid file extension", "The selected file is not a csv file"
            )
            return None
        self.state_manager["sheet.csvfilepath"] = (csv_path := plib.Path(path_str))
        headers, rows = CsvEditor.load_csv_data_from_disk(csv_path)
        self.state_manager["sheet.headers"] = headers
        self.state_manager["sheet.rows"] = rows
        self.state_manager.clear_snapshot_history()
        return None

    def _control_save_file(self) -> None:
        if not self.state_manager["sheet.isdirty?"]:
            return None

        csv_path: plib.Path | None = self.state_manager["sheet.csvfilepath"]
        if csv_path is None:
            path_str = filedialog.asksaveasfilename(
                title="Select a CSV file",
                filetypes=[("CSV files", "*.csv")],
            )
            if not path_str:
                return None
            if not path_str.lower().endswith(".csv"):
                messagebox.showerror(
                    "Unvalid file extension", "The selected file is not a csv file"
                )
                return None
            csv_path = plib.Path(path_str)
        headers: tuple[str, ...] = self.state_manager["sheet.headers"] or ()
        rows: tuple[tuple[str, ...], ...] = self.state_manager["sheet.rows"] or ()
        data = (headers, *rows)
        CsvEditor.save_csv_data_to_disk(csv_path, data)
        self.state_manager["sheet.isdirty?"] = False
        self.state_manager["sheet.csvfilepath"] = csv_path
        self.state_manager.clear_snapshot_history()
        return None

    def _control_quit(self) -> None:
        if "abort" == self._helper_passive_save():
            return None
        return super().quit()

    def _control_undo(self) -> None:
        self.state_manager.undo()
        return None

    def _control_redo(self) -> None:
        self.state_manager.redo()
        return None

    def _control_add_column(self) -> None:
        self.state_manager["sheet.headers"] = (
            *(self.state_manager["sheet.headers"] or ()),
            "unnamed header",
        )
        self.state_manager["sheet.isdirty?"] = True
        return None

    def _control_add_row(self) -> None:
        if not (size := len(self.state_manager["sheet.headers"] or ())):
            messagebox.showerror(
                "Unable to add row",
                "The sheet is empty you should add at least one column",
            )
            return None
        self.state_manager.take_snapshot()
        self.state_manager["sheet.isdirty?"] = True
        self.state_manager["sheet.rows"] = (
            *(self.state_manager["sheet.rows"] or ()),
            ("<empty-cell>",) * size,
        )
        return None

    def _control_rename_header(self, header_index: int) -> None:
        headers: list[str] = list(self.state_manager["sheet.headers"] or ())
        old_header = headers[header_index]
        if (
            new_header := simpledialog.askstring(
                "Change Column Name",
                f"Enter the new name for column {old_header}",
                parent=self,
                initialvalue=old_header,
            )
        ) is None:
            return None
        headers[header_index] = new_header
        self.state_manager.take_snapshot()
        self.state_manager["sheet.isdirty?"] = True
        self.state_manager["sheet.headers"] = tuple(headers)
        return None

    def _control_edit_cell(self, e: tk.Event) -> None:
        if "cell" != self._sheet.identify_region(e.x, e.y):
            return None
        rows_index, column_index = (
            self._sheet.get_children("").index(self._sheet.identify_row(e.y)),
            int(self._sheet.identify_column(e.x)[1:]) - 1,
        )
        assert 0 <= rows_index and 0 <= column_index

        entry = ttk.Entry(self._sheet, justify="center")
        bbox = self._sheet.bbox(
            self._sheet.get_children("")[rows_index],
            self._sheet["columns"][column_index],
        )
        assert isinstance(bbox, tuple)
        x, y, w, h = bbox
        entry.insert(
            0,
            (
                inti_value := (self.state_manager["sheet.rows"] or ())[rows_index][
                    column_index
                ]
            ),
        )

        def on_save(_: tk.Event) -> None:
            rows: list[tuple[str, ...]] = list(self.state_manager["sheet.rows"] or ())
            if entry.get() == inti_value:
                entry.destroy()
                return None
            (row := list(rows[rows_index]))[column_index] = entry.get()
            rows[rows_index] = tuple(row)
            self.state_manager.take_snapshot()
            self.state_manager["sheet.isdirty?"] = True
            self.state_manager["sheet.rows"] = tuple(rows)
            entry.destroy()
            return None

        entry.bind("<Escape>", lambda _: entry.destroy())  # not <Escap>
        entry.bind("<FocusOut>", lambda _: entry.destroy())
        entry.bind("<Return>", on_save)
        entry.place(x=x, y=y, width=w, height=h)
        entry.focus()
        return None

    # View

    def _build_view_menu(self) -> None:
        menu = tk.Menu(self)

        # File menu
        file_menu = tk.Menu(menu, tearoff=0)
        file_menu.add_command(label="New", command=self._control_new_file)
        file_menu.add_command(label="Open", command=self._control_open_file)
        file_menu.add_command(label="Save", command=self._control_save_file)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._control_quit)
        menu.add_cascade(label="File", menu=file_menu)

        # Edit menu
        edit_menu = tk.Menu(menu, tearoff=0)
        edit_menu.add_command(label="Undo", command=self._control_undo)
        edit_menu.add_command(label="Redo", command=self._control_redo)
        edit_menu.add_separator()
        edit_menu.add_command(label="Add Row", command=self._control_add_row)  # TODO
        edit_menu.add_command(
            label="Add Column", command=self._control_add_column
        )  # TODO
        menu.add_cascade(label="Edit", menu=edit_menu)

        # Set the menu for the window
        self.config(menu=menu)

    def _build_view_sheet(self) -> None:
        columns: tuple[str, ...] = tuple(
            map(str, range(len(self.state_manager["sheet.headers"] or ())))
        )
        self._sheet: ttk.Treeview = (
            treeview := ttk.Treeview(self, columns=columns, show="headings")
        )

        vsb = ttk.Scrollbar(self, orient="vertical", command=treeview.yview)
        hsb = ttk.Scrollbar(self, orient="horizontal", command=treeview.xview)
        treeview.config(xscrollcommand=hsb.set, yscrollcommand=vsb.set)

        # layout
        treeview.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        # responsive layout
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        for i, h in enumerate(columns):

            def func(i: int = i) -> None:
                self._control_rename_header(i)

            treeview.heading(str(i), text=h, command=func)
            treeview.column(str(i), width=100, anchor="center", stretch=True)

        for row in self.state_manager["sheet.rows"] or ():
            treeview.insert("", "end", values=tuple(row))

    def _refresh_view_header(self, headers: list[str]) -> None:
        self._sheet["column"] = tuple(map(str, range(len(headers))))

        for i, h in enumerate(headers):

            def func(i: int = i) -> None:
                self._control_rename_header(i)

            self._sheet.heading(str(i), text=h, command=func)
            self._sheet.column(str(i), width=100, anchor="center", stretch=True)

        return None

    def _refresh_view_rows(self, rows: list[list[str]]) -> None:
        self._sheet.delete(*self._sheet.get_children())
        for row in rows:
            self._sheet.insert("", "end", values=tuple(row))

    def _refresh_view_title(self, *_) -> None:
        csv_path: plib.Path = self.state_manager["sheet.csvfilepath"] or plib.Path(
            "unsaved.csv"
        )
        suffix = "(*)" if self.state_manager["sheet.isdirty?"] else ""
        self.title(csv_path.name + suffix)
        return None

    # Helper methods

    def _helper_passive_save(self) -> Literal["abort", "continue"]:
        """
        This method attempt to save any unsaved sheet, based on the state_manager.get("sheet is dirty ?")
        """
        if not self.state_manager["sheet.isdirty?"]:
            return "continue"

        if not (
            ans := messagebox.askyesnocancel(
                "Unsaved modification", "Would you like to save to disk ?"
            )
        ):
            return "abort" if ans is None else "continue"

        csv_path: plib.Path | None = self.state_manager["sheet.csvfilepath"]
        if csv_path is None:
            path_str = filedialog.askopenfilename(
                title="Select a CSV file",
                filetypes=[("CSV files", "*.csv")],
            )
            if not path_str:
                return "abort"
            if not path_str.lower().endswith(".csv"):
                messagebox.showerror(
                    "Unvalid file extension", "The selected file is not a csv file"
                )
                return "abort"
            csv_path = plib.Path(path_str)
        headers: tuple[str, ...] = self.state_manager["sheet.headers"] or ()
        rows: tuple[tuple[str, ...], ...] = self.state_manager["sheet.rows"] or ()
        data = (headers, *rows)
        CsvEditor.save_csv_data_to_disk(csv_path, data)
        self.state_manager["sheet.isdirty?"] = False
        self.state_manager.clear_snapshot_history()
        return "continue"

    @staticmethod
    def save_csv_data_to_disk(
        csv_path: plib.Path, data: Iterable[Iterable[str]]
    ) -> None:
        import csv

        with csv_path.open("wt", newline="") as fh:
            csv.writer(fh).writerows(data)
        messagebox.showinfo("Information", f"Data were saved to {csv_path}")
        return None

    @staticmethod
    def load_csv_data_from_disk(
        csv_path: plib.Path,
    ) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]]:
        assert (
            isinstance(csv_path, plib.Path)
            and csv_path.is_file()
            and csv_path.name.lower().endswith(".csv")
        )
        import csv

        if not csv_path.exists():
            csv_path.write_text("")

        with csv_path.open("rt", newline="") as fh:
            data = list(csv.reader(fh))

        if not data:
            return (), ()

        if messagebox.askyesno("Csv format", "Does the csv file include a heading ?"):
            heading = data[0]
            rows = data[1:]
            return tuple(heading), tuple(map(tuple, rows))

        heading = list(map(str, range(len(data[0]))))
        rows = data

        return tuple(heading), tuple(map(tuple, rows))


if __name__ == "__main__":
    CsvEditor().mainloop()