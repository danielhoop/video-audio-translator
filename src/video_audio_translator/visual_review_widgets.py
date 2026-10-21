"""Shared keyboard behavior for review tables."""


def nearest_visible_item(preferred, ordered_items, visible_items):
    """Keep the current row, or select its closest visible predecessor."""
    visible = set(visible_items)
    if not preferred:
        return next(iter(visible_items), None)
    if preferred in visible:
        return preferred
    previous = None
    for item in ordered_items:
        if item == preferred:
            return previous if previous is not None else next(iter(visible_items), None)
        if item in visible:
            previous = item
    return next(iter(visible_items), None)


def bind_table_boundaries(tree, on_move=None, get_anchor=None):
    """Home/End move to a boundary; Shift extends the selection to it."""
    def move(last, extend=False):
        rows = tree.get_children()
        if rows:
            row = rows[-1] if last else rows[0]
            anchor = row
            selection = row
            if extend:
                focused = tree.focus()
                anchor = get_anchor() if get_anchor is not None else None
                if anchor not in rows:
                    anchor = focused if focused in rows else row
                    selected = [item for item in tree.selection() if item in rows]
                    if get_anchor is None and focused in selected:
                        anchor = max(selected, key=lambda item: abs(rows.index(item) - rows.index(focused)))
                first, end = sorted((rows.index(anchor), rows.index(row)))
                selection = rows[first:end + 1]
            tree.focus(row)
            tree.selection_set(selection)
            tree.see(row)
            if on_move is not None:
                on_move(anchor)
        return "break"

    tree.bind("<Home>", lambda event: move(False))
    tree.bind("<End>", lambda event: move(True))
    tree.bind("<Shift-Home>", lambda event: move(False, extend=True))
    tree.bind("<Shift-End>", lambda event: move(True, extend=True))


def bind_table_range_selection(tree, on_move=None, get_anchor=None):
    """Bind anchored Shift-arrow selection alongside the Home/End shortcuts."""
    state = {"anchor": None}

    def anchor():
        return get_anchor() if get_anchor is not None else state["anchor"]

    def set_anchor(row):
        state["anchor"] = row
        if on_move is not None:
            on_move(row)

    def extend(direction):
        rows = tree.get_children()
        if not rows:
            return "break"
        focused = tree.focus()
        if focused not in rows:
            focused = rows[0]
        fixed = anchor()
        if fixed not in rows or fixed not in tree.selection():
            fixed = focused
        index = max(0, min(len(rows) - 1, rows.index(focused) + direction))
        first, last = sorted((rows.index(fixed), index))
        set_anchor(fixed)
        tree.focus(rows[index])
        tree.selection_set(rows[first:last + 1])
        tree.see(rows[index])
        return "break"

    def click(event):
        row = tree.identify_row(event.y)
        if row and not event.state & 0x0001:
            set_anchor(row)

    def plain_arrow(event):
        if not event.state & 0x0001:
            tree.after_idle(lambda: set_anchor(tree.focus()))

    bind_table_boundaries(tree, set_anchor, anchor)
    tree.bind("<Button-1>", click, add="+")
    tree.bind("<Up>", plain_arrow, add="+")
    tree.bind("<Down>", plain_arrow, add="+")
    tree.bind("<Shift-Up>", lambda event: extend(-1))
    tree.bind("<Shift-Down>", lambda event: extend(1))
