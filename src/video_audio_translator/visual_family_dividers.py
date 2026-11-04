"""Viewport-aligned family dividers without synthetic selectable table rows."""


class FamilyDividers:
    def __init__(self, tree):
        self.tree = tree
        self.boundaries = set()
        self.lines = []
        self.pending = None
        tree.bind("<Configure>", self.schedule, add="+")
        tree.bind("<Destroy>", self.destroyed, add="+")

    def set_families(self, parents):
        previous = None
        boundaries = set()
        for index, name in enumerate(self.tree.get_children()):
            family = parents.get(name, name)
            if index and family != previous:
                boundaries.add(name)
            previous = family
        self.boundaries = boundaries
        self.schedule()

    def schedule(self, event=None):
        if self.pending is None:
            self.pending = self.tree.after_idle(self.draw)

    def destroyed(self, event):
        if event.widget is self.tree and self.pending is not None:
            self.tree.after_cancel(self.pending)
            self.pending = None

    def draw(self):
        import tkinter as tk
        self.pending = None
        height = self.tree.winfo_height()
        first = next((name for y in range(height)
                      if (name := self.tree.identify_row(y)) and self.tree.bbox(name)), "")
        positions = []
        name = first
        while name:
            box = self.tree.bbox(name)
            if not box:
                break
            y = box[1] + 1
            if name in self.boundaries and y >= 0 and self.tree.identify_row(y) == name:
                positions.append(y)
            name = self.tree.next(name)
        while len(self.lines) < len(positions):
            line = tk.Frame(self.tree, background="#555555", height=3, borderwidth=0, takefocus=False)
            # Decorations must not eat normal row selection or context clicks.
            for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>", "<B1-Motion>", "<Button-3>", "<MouseWheel>"):
                line.bind(sequence, lambda event, sequence=sequence, line=line: self.forward(event, sequence, line))
            self.lines.append(line)
        for index, line in enumerate(self.lines):
            if index < len(positions):
                line.place(x=0, y=positions[index], relwidth=1, height=3)
                line.lift()
            else:
                line.place_forget()

    def forward(self, event, sequence, line):
        options = dict(x=event.x + line.winfo_x(), y=event.y + line.winfo_y(), state=event.state)
        if sequence == "<MouseWheel>":
            options["delta"] = event.delta
        self.tree.event_generate(sequence, **options)
        self.schedule()
        return "break"
