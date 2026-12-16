"""Fit a ttk.Treeview to its width instead of scrolling sideways.

Each column is one of:
    fixed : as wide as its longest value (codes, prices, counts, status), never cut.
    flex  : shares the space that is left (titles, names), cut with "…" when narrow.
An optional column is hidden only when even the minimum widths do not fit.
The full text of a cut cell, or a column's tip text, shows in a tooltip on hover.
"""

import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk
from typing import Dict, List, Optional, Sequence, Tuple

ELLIPSIS = "…"
CELL_PAD = 20          # ttk cell padding on both sides, plus a little air
TREE_FONT = ("Segoe UI", 10)
HEADING_FONT = ("Segoe UI", 10, "bold")


@dataclass(frozen=True)
class Column:
    key: str
    heading: str
    align: str = "w"
    weight: int = 0        # 0 = fixed width; > 0 = flexible, shares spare space by weight
    min_width: int = 60    # flexible columns only
    optional: bool = False


def elide(text: str, width: int, measure) -> str:
    """Longest prefix of text that fits in width pixels, ending with "…" when cut."""
    if measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:                                  # binary search on the prefix length
        mid = (lo + hi + 1) // 2
        if measure(text[:mid].rstrip() + ELLIPSIS) <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ELLIPSIS if lo else ELLIPSIS


def plan_widths(columns: Sequence[Column], natural: Dict[str, int],
                available: int) -> Tuple[List[str], Dict[str, int]]:
    """Return (visible column keys, width of each) for the available pixels.

    natural[key] is the width a column needs to show every value in full.
    """
    visible = list(columns)

    def minimum(cols):
        return sum(natural[c.key] if not c.weight else min(c.min_width, natural[c.key]) for c in cols)

    optional = [c for c in visible if c.optional]
    while optional and minimum(visible) > available:
        visible.remove(optional.pop())             # drop the last optional column first

    widths = {c.key: natural[c.key] for c in visible if not c.weight}
    flex = [c for c in visible if c.weight]
    spare = available - sum(widths.values())
    # Columns that fit in full take their natural width; the rest share what is left.
    while flex:
        total_weight = sum(c.weight for c in flex)
        fits = [c for c in flex if natural[c.key] <= spare * c.weight / total_weight]
        if not fits:
            break
        for c in fits:
            widths[c.key] = natural[c.key]
            spare -= natural[c.key]
            flex.remove(c)
    total_weight = sum(c.weight for c in flex)
    for c in flex:
        widths[c.key] = max(min(c.min_width, natural[c.key]), int(spare * c.weight / total_weight))
    # Hand any leftover pixels to the heaviest flexible column (or the last column when
    # all are fixed) so the table has no empty strip on the right.
    leftover = available - sum(widths.values())
    stretchy = [c for c in visible if c.weight]
    if leftover > 0 and visible:
        widths[max(stretchy, key=lambda c: c.weight).key if stretchy else visible[-1].key] += leftover
    return [c.key for c in visible], widths


class FitTable:
    """Owns the columns, rows and tooltip of one Treeview."""

    def __init__(self, tree: ttk.Treeview, xscrollbar: Optional[ttk.Scrollbar] = None):
        self.tree = tree
        self.xscrollbar = xscrollbar      # shown only when the columns overflow
        self.columns: List[Column] = []
        self.full: Dict[str, Tuple[str, ...]] = {}
        self.tips: Dict[Tuple[str, str], str] = {}
        self.font = tkfont.Font(tree, font=TREE_FONT)
        self.heading_font = tkfont.Font(tree, font=HEADING_FONT)
        self._width = 0
        self._pending = False
        self._tip: Optional[tk.Toplevel] = None
        tree.bind("<Configure>", self._on_resize, add="+")
        tree.bind("<Motion>", self._on_motion, add="+")
        tree.bind("<Leave>", lambda _e: self._hide_tip(), add="+")
        # Widths are computed, so dragging a column border would only push columns off-screen.
        tree.bind("<Button-1>", self._block_resize, add="+")
        tree.bind("<Motion>", self._block_resize_cursor, add="+")

    def _block_resize(self, event):
        if self.tree.identify_region(event.x, event.y) == "separator":
            return "break"
        return None

    def _block_resize_cursor(self, event) -> None:
        """Keep the normal arrow over column borders so they don't look draggable."""
        cursor = "arrow" if self.tree.identify_region(event.x, event.y) == "separator" else ""
        if str(self.tree.cget("cursor")) != cursor:
            self.tree.configure(cursor=cursor)

    # ------------------------------------------------------------- columns
    def set_columns(self, columns: Sequence[Column]) -> None:
        self.columns = list(columns)
        self.clear()
        self.tree.configure(columns=[c.key for c in self.columns], displaycolumns="#all")
        for c in self.columns:
            self.tree.heading(c.key, text=c.heading, anchor=c.align)
            self.tree.column(c.key, anchor=c.align, stretch=False, minwidth=20)
        self.refit()

    # ---------------------------------------------------------------- rows
    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.full.clear()
        self.tips.clear()

    def insert(self, iid: str, values: Sequence, tags=(), tips: Optional[Dict[str, str]] = None) -> None:
        text = tuple("" if v is None else str(v) for v in values)
        self.full[iid] = text
        for key, tip in (tips or {}).items():
            self.tips[(iid, key)] = tip
        self.tree.insert("", "end", iid=iid, tags=tags, values=text)

    def full_text(self, iid: str, key: str) -> str:
        keys = [c.key for c in self.columns]
        return self.full.get(iid, ("",) * len(keys))[keys.index(key)]

    # -------------------------------------------------------------- layout
    def natural_widths(self) -> Dict[str, int]:
        widths = {}
        for i, c in enumerate(self.columns):
            longest = max((self.font.measure(row[i]) for row in self.full.values()), default=0)
            widths[c.key] = max(longest, self.heading_font.measure(c.heading)) + CELL_PAD
        return widths

    def refit(self) -> None:
        """Size the columns to the current width and re-cut the cell text."""
        self._pending = False
        available = self.tree.winfo_width()
        if available <= 1 or not self.columns:
            return                                  # not drawn yet; <Configure> will call again
        self._width = available
        visible, widths = plan_widths(self.columns, self.natural_widths(), available)
        self.tree.configure(displaycolumns=visible)
        for key, width in widths.items():
            self.tree.column(key, width=width)
        if self.xscrollbar is not None:
            if sum(widths.values()) > available:
                self.xscrollbar.grid()
            else:
                self.xscrollbar.grid_remove()
        keys = [c.key for c in self.columns]
        for iid, row in self.full.items():
            shown = tuple(
                elide(row[i], widths[k] - CELL_PAD, self.font.measure) if k in widths else row[i]
                for i, k in enumerate(keys))
            if tuple(str(v) for v in self.tree.item(iid, "values")) != shown:
                self.tree.item(iid, values=shown)

    def _on_resize(self, event) -> None:
        if event.width != self._width and not self._pending:
            self._pending = True
            self.tree.after_idle(self.refit)

    # ------------------------------------------------------------- tooltip
    def tip_for(self, iid: str, key: str) -> str:
        """Text to show on hover: the column's tip, or the full text if the cell is cut."""
        if (iid, key) in self.tips:
            return self.tips[(iid, key)]
        full = self.full_text(iid, key)
        keys = [c.key for c in self.columns]
        shown = str(self.tree.item(iid, "values")[keys.index(key)])
        return full if shown != full else ""

    def _on_motion(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        column_id = self.tree.identify_column(event.x)     # "#1" = first visible column
        text = ""
        if iid and column_id.startswith("#") and column_id != "#0":
            visible = self.tree.cget("displaycolumns")
            visible = [c.key for c in self.columns] if visible in ("#all", ("#all",)) else list(visible)
            index = int(column_id[1:]) - 1
            if 0 <= index < len(visible):
                text = self.tip_for(iid, visible[index])
        if not text:
            self._hide_tip()
            return
        if self._tip is None:
            self._tip = tk.Toplevel(self.tree)
            self._tip.wm_overrideredirect(True)
            self._tip.attributes("-topmost", True)
            tk.Label(self._tip, bg="#111827", fg="#F9FAFB", font=TREE_FONT, padx=8, pady=4,
                     relief="solid", borderwidth=1).pack()
        label = self._tip.winfo_children()[0]
        if label.cget("text") != text:
            label.configure(text=text)
        self._tip.geometry(f"+{event.x_root + 14}+{event.y_root + 18}")

    def _hide_tip(self) -> None:
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
