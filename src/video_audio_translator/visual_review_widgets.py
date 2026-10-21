"""Shared keyboard behavior for review tables."""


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
