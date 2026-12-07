"""Dialogs for finding, previewing and explicitly applying frame OCR transfers."""

import copy
import queue
import threading
from pathlib import Path

from .visual_transfer import (MODES, frames_for_transfer, frame_regions, combined_similar_frames,
                              frame_similarity_settings, validate_similarity_settings, transfer_plan, transfer_changes,
                              region_matching_settings, validate_region_matching, frame_transfer_mode)
from .visual_review_widgets import bind_table_boundaries


def gear_icon(master):
    """Draw a cog independently of platform symbol/emoji fonts."""
    import math
    from PIL import Image, ImageDraw, ImageTk
    icon = Image.new("RGBA",(72,72))
    draw = ImageDraw.Draw(icon)
    points = []
    for step in range(64):
        angle = step*math.tau/64
        radius = 32 if step % 8 in (1,2,3,4) else 25
        points.append((36+radius*math.cos(angle),36+radius*math.sin(angle)))
    draw.polygon(points,fill="#333333")
    draw.ellipse((25,25,47,47),fill=(0,0,0,0))
    return ImageTk.PhotoImage(icon.resize((24,24),Image.Resampling.LANCZOS),master=master)


def tooltip(widget, text):
    import tkinter as tk
    from tkinter import ttk
    state = {"window":None}
    def hide(event=None):
        if state["window"] is not None:
            state["window"].destroy()
            state["window"] = None
    def show(event=None):
        hide()
        tip = tk.Toplevel(widget)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{widget.winfo_rootx()}+{widget.winfo_rooty()+widget.winfo_height()+6}")
        ttk.Label(tip, text=text, wraplength=460, padding=10, relief="solid").pack()
        state["window"] = tip
    widget.bind("<Enter>", show, add="+")
    widget.bind("<Leave>", hide, add="+")
    widget.bind("<FocusIn>", show, add="+")
    widget.bind("<FocusOut>", hide, add="+")
    widget.bind("<Destroy>", hide, add="+")


LAYOUT_NOTE = ("Match individual rectangles using the selected exact original OCR and/or position rules. "
               "And requires both enabled methods; Or accepts either. Position checks all four coordinates "
               "as percentages of image width/height, within the selected tolerance. "
               "Eligible regions are paired 1:1 by proximity, keeping destination rectangles in matching modes. "
               "Transfer everything shares the authoritative source elements across the selected display spans, "
               "preserves gaps, and hides the previous destination elements there as backups. "
               "The source positions may not align with the destination image; inspect the preview. "
               "Original OCR evidence and start/end metadata are retained. Hard copies change effective display spans "
               "only in selected windows; matching-mode edits can affect a continuous track's adjacent appearances. "
               "Old regions are retained rather than deleted. Source text, translation and review decisions are transferred.")


class TransferDialog:
    def __init__(self, browser, grid_review=None):
        import tkinter as tk
        from tkinter import ttk
        self.browser, self.session = browser, browser.session
        self.grid_review = grid_review
        self.apply_on_result = False
        self.frames = frames_for_transfer(self.session.document)
        selected = grid_review.source["name"] if grid_review else browser.tree.focus()
        self.source = next(frame for frame in self.frames if frame["name"] == selected)
        self.sources = frame_regions(self.session.document,self.source)
        self.window = tk.Toplevel(grid_review.window if grid_review else browser.window)
        self.window.title("Apply frame OCR to similar frames?")
        self.window.geometry("940x760")
        self.window.transient(grid_review.window if grid_review else browser.window)
        self.window.columnconfigure(0,weight=1)
        self.window.rowconfigure(4,weight=1)
        ttk.Label(self.window, text="Apply frame OCR to similar frames?", padding=10).grid(row=0,column=0,sticky="w")
        line = ttk.LabelFrame(self.window,text="Find similar frames",padding=10)
        line.grid(row=1,column=0,sticky="ew")
        self.initial_settings = dict(grid_review.settings) if grid_review else frame_similarity_settings(self.session.document)
        review_metadata = self.session.document.get("processing", {}).get("visual_review", {})
        saved_hide_children = review_metadata.get("frame_transfer_hide_children", True)
        if type(saved_hide_children) is not bool:
            saved_hide_children = True
        self.hide_children = tk.BooleanVar(value=saved_hide_children)
        self.rectangles_enabled = tk.BooleanVar(value=self.initial_settings["rectangles"])
        self.text_enabled = tk.BooleanVar(value=self.initial_settings["text"])
        self.operator = tk.StringVar(value=self.initial_settings["operator"])
        self.position_threshold = tk.StringVar(value=f"{self.initial_settings['position_percent']:g}")
        self.count_threshold = tk.StringVar(value=f"{self.initial_settings['count_percent']:g}")
        self.text_threshold = tk.StringVar(value=f"{self.initial_settings['text_percent']:g}")
        self.length_threshold = tk.StringVar(value=f"{self.initial_settings['length_percent']:g}")
        self.family_builder = tk.StringVar(value=self.initial_settings["family_builder"])
        self.text_source = tk.StringVar(value=self.initial_settings["text_source"])
        self.lookahead_seconds = tk.StringVar(value=f"{self.initial_settings['lookahead_seconds']:g}")
        self.metric_entries = {}
        for row,label,enabled,fields in (
                (0,"Rectangles",self.rectangles_enabled,((self.position_threshold,"% position"),(self.count_threshold,"% count tolerance"))),
                (2,"Text",self.text_enabled,((self.text_threshold,"% Levenshtein distance"),(self.length_threshold,"% length tolerance")))):
            ttk.Checkbutton(line,text=label,variable=enabled).grid(row=row,column=0,sticky="w",pady=4)
            entries = []
            for column,(variable,caption) in enumerate(fields):
                entry = ttk.Entry(line,textvariable=variable,width=8)
                entry.grid(row=row,column=1+column*2,padx=(12,4))
                ttk.Label(line,text=caption).grid(row=row,column=2+column*2,sticky="w")
                entries.append(entry)
            self.metric_entries[label] = (enabled,entries)
        self.operator_box = ttk.Combobox(line,textvariable=self.operator,values=("And","Or"),state="readonly",width=6)
        self.operator_box.grid(row=1,column=0,sticky="w",pady=4)
        ttk.Checkbutton(line,text="Hide children",variable=self.hide_children).grid(
            row=3,column=0,sticky="w",pady=(8,0))
        ttk.Label(line,text="Comparison text").grid(row=3,column=1,sticky="w")
        ttk.Combobox(line,textvariable=self.text_source,values=("original","corrected"),state="readonly",width=12).grid(row=3,column=2)
        ttk.Label(line,text="Family / copy algorithm").grid(row=4,column=0,sticky="w")
        ttk.Combobox(line,textvariable=self.family_builder,values=("static","dynamic"),state="readonly",width=12).grid(row=4,column=1)
        ttk.Entry(line,textvariable=self.lookahead_seconds,width=8).grid(row=4,column=2)
        ttk.Label(line,text="seconds maximum (dynamic)").grid(row=4,column=3,columnspan=2,sticky="w")
        ttk.Label(line,text="Dynamic: compare adjacent frames and copy through each child. Also applies to automatic parent edits.",
                  wraplength=850).grid(row=5,column=0,columnspan=5,sticky="w",pady=4)
        info = ttk.Label(line,text="ⓘ",font=("TkDefaultFont",14),cursor="hand2",takefocus=True)
        info.grid(row=0,column=5,rowspan=3,padx=12)
        tooltip(info, "Enable either or both metrics. And requires both enabled metrics to pass; Or accepts either. "
                     "Unchecked metrics are ignored.\n\nRectangles: coordinates are percentages of image width/height. "
                     "Each rectangle uses the average of eight corner-axis differences (four x and four y), below "
                     "the position threshold. Each destination rectangle is matched once. Count difference is relative "
                     "to source count, inclusive of tolerance. Required source matches = 100% minus count tolerance.\n\n"
                     "Text: Levenshtein distance ÷ mean character count × 100, inclusive of distance threshold. "
                     "Length difference is relative to source length and must be strictly below the length tolerance; "
                     "identical lengths always pass. Choose original OCR or current corrected source text.\n\n"+LAYOUT_NOTE)
        matching_controls = ttk.LabelFrame(self.window,text="Match individual rectangles for transfer",padding=10)
        matching_controls.grid(row=2,column=0,sticky="ew",padx=10,pady=6)
        self.initial_matching = dict(grid_review.matching) if grid_review else region_matching_settings(self.session.document)
        self.match_exact_text = tk.BooleanVar(value=self.initial_matching["exact_text"])
        self.match_position = tk.BooleanVar(value=self.initial_matching["position"])
        self.match_operator = tk.StringVar(value=self.initial_matching["operator"])
        self.match_position_threshold = tk.StringVar(value=f"{self.initial_matching['position_percent']:g}")
        ttk.Checkbutton(matching_controls,text="Exact string match",variable=self.match_exact_text).grid(row=0,column=0,sticky="w")
        self.match_operator_box = ttk.Combobox(matching_controls,textvariable=self.match_operator,values=("And","Or"),state="readonly",width=6)
        self.match_operator_box.grid(row=0,column=1,padx=12)
        ttk.Checkbutton(matching_controls,text="Rectangle position",variable=self.match_position).grid(row=0,column=2,sticky="w")
        self.match_position_entry = ttk.Entry(matching_controls,textvariable=self.match_position_threshold,width=8)
        self.match_position_entry.grid(row=0,column=3,padx=8)
        ttk.Label(matching_controls,text="% position tolerance").grid(row=0,column=4,sticky="w")
        self.mode = tk.StringVar(value=MODES[grid_review.mode] if grid_review else
                                 MODES[frame_transfer_mode(self.session.document)])
        ttk.Combobox(matching_controls,textvariable=self.mode,values=list(MODES.values()),state="readonly",width=75).grid(row=1,column=0,columnspan=5,sticky="ew",pady=(10,0))
        ttk.Label(matching_controls,text="Transfer everything extends source display spans, preserves gaps, and hides previous destination elements as backups.",
                  wraplength=850).grid(row=2,column=0,columnspan=5,sticky="w",pady=(6,0))
        tooltip(matching_controls,LAYOUT_NOTE)
        self.status = ttk.Label(self.window,text="Finding similar frames…",padding=10)
        self.status.grid(row=3,column=0,sticky="ew")
        self.tree = ttk.Treeview(self.window,columns=("frame","rectangles","text","metrics"),show="headings",height=7)
        bind_table_boundaries(self.tree)
        self.tree.heading("frame",text="Candidate frame")
        for column,title in (("rectangles","Position difference (%)"),("text","Text distance (%)"),("metrics","Matched metrics")):
            self.tree.heading(column,text=title)
            self.tree.column(column,width=155)
        self.tree.column("frame",width=230)
        self.tree.grid(row=4,column=0,sticky="nsew",padx=10)
        scroll = ttk.Scrollbar(self.window,orient="vertical",command=self.tree.yview)
        scroll.grid(row=4,column=1,sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        buttons = ttk.Frame(self.window,padding=10)
        buttons.grid(row=5,column=0,sticky="ew")
        self.review = ttk.Button(buttons,text="Apply to similar frames (review in the next step)",command=lambda:self.proceed(True))
        self.review.pack(side="left")
        self.immediate = ttk.Button(buttons,text="Yes, without review",command=lambda:self.proceed(False))
        if grid_review:
            self.review.configure(text="Apply settings and close",command=self.close_settings)
            ttk.Button(buttons,text="Close",command=self.close_settings).pack(side="right")
            self.window.protocol("WM_DELETE_WINDOW",self.close_settings)
        else:
            ttk.Button(buttons,text="Cancel",command=self.window.destroy).pack(side="right")
        self.generation, self.job, self.poll_job = 0,None,None
        self.results = queue.Queue()
        self.matches = None
        for variable in (self.rectangles_enabled,self.text_enabled,self.operator,self.position_threshold,
                         self.count_threshold,self.text_threshold,self.length_threshold,self.match_exact_text,
                         self.match_position,self.match_operator,self.match_position_threshold,
                         self.family_builder,self.text_source,self.lookahead_seconds):
            variable.trace_add("write",lambda *args:self.changed())
        self.hide_children.trace_add("write",self.hide_children_changed)
        self.window.bind("<Destroy>",self.destroyed,add="+")
        self.window.bind("<Escape>",lambda event:self.close_settings() if self.grid_review else self.window.destroy())
        self.changed()
        if grid_review:
            self.window.grab_set()

    def changed(self):
        self.generation += 1
        self.matches = None
        self.tree.delete(*self.tree.get_children())
        for enabled,entries in self.metric_entries.values():
            for entry in entries:
                entry.configure(state="normal" if enabled.get() else "disabled")
        self.operator_box.configure(state="readonly" if self.rectangles_enabled.get() and self.text_enabled.get() else "disabled")
        self.match_operator_box.configure(state="readonly" if self.match_exact_text.get() and self.match_position.get() else "disabled")
        self.match_position_entry.configure(state="normal" if self.match_position.get() else "disabled")
        self.review.configure(state="disabled")
        self.immediate.configure(state="disabled")
        if self.job is not None:
            self.window.after_cancel(self.job)
        self.job = self.window.after(250,self.find)

    def hide_children_changed(self,*_):
        self.changed()
        try:
            self.session.save_transfer_hide_children(self.hide_children.get())
        except Exception as error:
            from tkinter import messagebox
            messagebox.showerror("Could not save Hide children setting",str(error),parent=self.window)

    def find(self):
        import math
        if self.job is not None:
            self.window.after_cancel(self.job)
        self.job = None
        settings = dict(self.initial_settings, rectangles=self.rectangles_enabled.get(),
                        text=self.text_enabled.get(), operator=self.operator.get())
        try:
            settings.update(family_builder=self.family_builder.get(),text_source=self.text_source.get(),
                            lookahead_seconds=float(self.lookahead_seconds.get().replace(",",".")))
            for enabled,fields in (
                    (settings["rectangles"],(("position_percent",self.position_threshold),("count_percent",self.count_threshold))),
                    (settings["text"],(("text_percent",self.text_threshold),("length_percent",self.length_threshold)))):
                for key,variable in fields:
                    try:
                        value = float(variable.get().replace(",","."))
                        if not math.isfinite(value) or not 0 <= value <= 100:
                            raise ValueError()
                        settings[key] = value
                    except ValueError:
                        if enabled:
                            raise ValueError("Enter decimal percentages from 0 to 100.") from None
            settings = validate_similarity_settings(settings)
            matching = dict(self.initial_matching,exact_text=self.match_exact_text.get(),
                            position=self.match_position.get(),operator=self.match_operator.get())
            try:
                value = float(self.match_position_threshold.get().replace(",","."))
                if not math.isfinite(value) or not 0 <= value <= 100:
                    raise ValueError()
                matching["position_percent"] = value
            except ValueError:
                if matching["position"]:
                    raise ValueError("Rectangle matching tolerance must be from 0 to 100 percent.") from None
            matching = validate_region_matching(matching)
        except ValueError as error:
            self.status.configure(text=str(error))
            return
        generation = self.generation
        frames = self.frames
        if self.hide_children.get():
            from .visual_frame_similarity import frame_parent_map
            children, _ = frame_parent_map(self.session.document)
            frames = [frame for frame in self.frames
                      if frame["name"] not in children or frame["name"] == self.source["name"]]
        self.status.configure(text="Finding similar frames…")
        def worker():
            try:
                matches = combined_similar_frames(self.source,frames,settings)
                self.results.put((generation,settings,matching,matches,None))
            except Exception as error:
                self.results.put((generation,settings,matching,None,error))
        threading.Thread(target=worker,daemon=True).start()
        if self.poll_job is None:
            self.poll_job = self.window.after(50,self.poll)

    def poll(self):
        self.poll_job = None
        try:
            while True:
                generation,settings,matching,matches,error = self.results.get_nowait()
                if generation != self.generation:
                    continue
                if error is not None:
                    self.status.configure(text=str(error))
                    return
                self.matches, self.selected_settings, self.selected_matching = matches,settings,matching
                self.tree.delete(*self.tree.get_children())
                for frame in matches:
                    def percentage(key):
                        value = frame.get(key)
                        return "—" if value is None else f"{value:.3f}"
                    self.tree.insert("","end",values=(frame["name"],percentage("rectangle_distance_percent"),
                                     percentage("text_distance_percent")," + ".join(frame["matched_metrics"])))
                self.status.configure(text=f"{len(matches)} similar frames. Source: {self.source['name']}")
                self.review.configure(state="normal")
                self.immediate.configure(state="normal")
                if self.apply_on_result:
                    self.commit_settings()
                return
        except queue.Empty:
            self.poll_job = self.window.after(50,self.poll)

    def destroyed(self,event):
        if event.widget is self.window:
            self.generation += 1
            for job in (self.job,self.poll_job):
                if job is not None:
                    self.window.after_cancel(job)

    def close_settings(self):
        """Validate current controls and apply the latest search before closing."""
        if self.matches is not None:
            self.commit_settings()
        else:
            self.apply_on_result = True
            self.find()

    def commit_settings(self):
        from tkinter import messagebox
        try:
            mode = next(key for key,value in MODES.items() if value == self.mode.get())
            self.session.save_transfer_search(self.selected_settings,self.selected_matching,
                                              hide_children=self.hide_children.get(), mode=mode)
            self.grid_review.apply_settings(self.matches,self.selected_settings,self.selected_matching,mode)
        except Exception as error:
            self.apply_on_result = False
            messagebox.showerror("Could not apply settings",str(error),parent=self.window)
            return
        self.window.destroy()

    def proceed(self,review):
        from tkinter import messagebox
        if self.matches is None or not self.browser.owner.discard_allowed():
            return
        mode = next(key for key,value in MODES.items() if value == self.mode.get())
        try:
            self.session.save_transfer_search(self.selected_settings,self.selected_matching,
                                              hide_children=self.hide_children.get(), mode=mode)
            if review and self.matches:
                self.browser.candidate_review = GridCandidateReview(self.browser,self.source,self.sources,self.matches,mode,matching=self.selected_matching,settings=self.selected_settings)
            elif self.matches:
                count = self.session.transfer_frames(self.sources,self.matches,mode,matching=self.selected_matching)
                self.browser.owner.refresh_list(force=True)
                note = " Undo last save reverses this batch." if count else " No changes were needed, or no raw-text regions matched."
                messagebox.showinfo("Frame OCR transferred",f"Updated {count} text tracks across {len(self.matches)} similar frames."+note,parent=self.browser.window)
            self.window.destroy()
        except Exception as error:
            messagebox.showerror("Could not transfer frame OCR",str(error),parent=self.window)


def frame_image(session,frame):
    from PIL import Image
    from .visual_review_frames import review_frame_path
    original = getattr(session, "original_frames", {}).get(frame.get("name"))
    if original is not None:
        return original.copy()
    path = review_frame_path(session, frame)
    if path is not None:
        try:
            with Image.open(path) as source:
                return source.convert("RGB")
        except (OSError, ValueError):
            pass
    # parent/none use source video by default; all uses it when the saved
    # picture is missing or unreadable. Never write a new crop during review.
    return original_frame_image(session.document, frame)


def original_frame_image(document, frame):
    """Decode a clean video frame, bypassing saved review images."""
    media = Path(document["source"]["path"]).expanduser()
    if not media.is_file():
        raise FileNotFoundError(f"The video file {media} could not be found.")
    try:
        import av
    except ImportError as error:
        raise OSError("PyAV is needed to load a frame from the original video.") from error
    with av.open(str(media)) as container:
        stream = container.streams.video[document["source"].get("video_stream",0)]
        stamp = frame["timestamp"]+document["source"].get("time_origin",0)
        if frame.get("pts") is not None and frame.get("time_base"):
            from fractions import Fraction
            stamp = float(frame["pts"] * Fraction(frame["time_base"]))
        container.seek(max(0,int(stamp/stream.time_base)),stream=stream,backward=True)
        for picture in container.decode(stream):
            if picture.pts is not None and float(picture.pts*picture.time_base)+1e-6 >= stamp:
                return picture.to_image().convert("RGB")
    raise FileNotFoundError("Frame image unavailable. Text and proposed changes remain available below.")


class CandidateReview:
    """Legacy single-candidate review, retained as a code fallback."""
    def __init__(self,browser,source,sources,candidates,mode,matching=None):
        import tkinter as tk
        from tkinter import ttk
        self.browser,self.source,self.sources,self.candidates,self.mode = browser,source,copy.deepcopy(sources),candidates,mode
        self.matching = (region_matching_settings(browser.session.document) if matching is None
                         else validate_region_matching(matching))
        self.position,self.states = 0,{}
        self.accepted_transactions = {}
        self.applied_counts = {}
        self.accepting = False
        self.window = tk.Toplevel(browser.window)
        self.window.title("Review similar frames")
        self.window.geometry("1200x850")
        self.window.minsize(900,650)
        browser.candidate_review = self
        self.window.columnconfigure(0,weight=1)
        self.window.columnconfigure(1,weight=3)
        self.window.rowconfigure(1,weight=1)
        self.window.rowconfigure(2,weight=1)
        self.caption = ttk.Label(self.window,padding=10,wraplength=1100)
        self.caption.grid(row=0,column=0,columnspan=3,sticky="ew")
        candidate_panel = ttk.Frame(self.window,padding=(8,0))
        candidate_panel.grid(row=1,column=0,rowspan=2,sticky="nsew")
        candidate_panel.columnconfigure(0,weight=1)
        candidate_panel.rowconfigure(1,weight=1)
        ttk.Label(candidate_panel,text="Candidate frames — select a row to review").grid(row=0,column=0,sticky="w")
        self.candidate_tree = ttk.Treeview(candidate_panel,columns=("frame","distance","state"),show="headings")
        bind_table_boundaries(self.candidate_tree)
        for column,title,width in (("frame","Frame",140),("distance","Distance %",75),("state","Status",110)):
            self.candidate_tree.heading(column,text=title)
            self.candidate_tree.column(column,width=width,stretch=column == "frame")
        self.candidate_tree.grid(row=1,column=0,sticky="nsew")
        candidate_scroll = ttk.Scrollbar(candidate_panel,orient="vertical",command=self.candidate_tree.yview)
        candidate_scroll.grid(row=1,column=1,sticky="ns")
        self.candidate_tree.configure(yscrollcommand=candidate_scroll.set)
        self.candidate_tree.bind("<<TreeviewSelect>>",self.select_candidate)
        for position,frame in enumerate(candidates):
            self.candidate_tree.insert("","end",iid=str(position),values=(frame["name"],f"{frame['distance_percent']:.3f}","Pending"))
        images = ttk.Frame(self.window)
        images.grid(row=1,column=1,sticky="nsew")
        images.columnconfigure((0,1),weight=1)
        images.rowconfigure(1,weight=1)
        ttk.Label(images,text="Source frame").grid(row=0,column=0)
        ttk.Label(images,text="Destination frame / proposed rectangles").grid(row=0,column=1)
        self.images = [ttk.Label(images,anchor="center") for _ in range(2)]
        for i,label in enumerate(self.images):
            label.grid(row=1,column=i,sticky="nsew")
        self.tree = ttk.Treeview(self.window,columns=("action","before","after"),show="headings")
        bind_table_boundaries(self.tree)
        for column,title in (("action","Action"),("before","Destination text"),("after","Transferred text")):
            self.tree.heading(column,text=title)
        self.tree.grid(row=2,column=1,sticky="nsew",padx=10)
        scroll = ttk.Scrollbar(self.window,orient="vertical",command=self.tree.yview)
        scroll.grid(row=2,column=2,sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        buttons = ttk.Frame(self.window,padding=10)
        buttons.grid(row=3,column=0,columnspan=3,sticky="ew")
        buttons.columnconfigure((0,2),weight=1)
        self.previous_button = ttk.Button(buttons,text="Previous",command=lambda:self.navigate(-1))
        self.previous_button.grid(row=0,column=0,sticky="w")
        center = ttk.Frame(buttons)
        center.grid(row=0,column=1)
        self.accept_button = ttk.Button(center,text="Accept",command=self.accept)
        self.accept_button.pack(side="left")
        self.accept_remaining_button = ttk.Button(center,text="Accept for all remaining",command=self.accept_remaining)
        self.accept_remaining_button.pack(side="left",padx=6)
        self.exclude_button = ttk.Button(center,text="Exclude from batch",command=self.exclude)
        self.exclude_button.pack(side="left",padx=6)
        info = ttk.Label(center,text="ⓘ",font=("TkDefaultFont",14),cursor="hand2",takefocus=True)
        info.pack(side="left",padx=8)
        tooltip(info,LAYOUT_NOTE)
        self.next_button = ttk.Button(buttons,text="Next",command=lambda:self.navigate(1))
        self.next_button.grid(row=0,column=2,sticky="e")
        self.show()

    def select_candidate(self,event=None):
        selected = self.candidate_tree.selection()
        if selected and int(selected[0]) != self.position:
            self.position = int(selected[0])
            self.show()

    def navigate(self,step):
        self.position = max(0,min(len(self.candidates)-1,self.position+step))
        self.show()

    def refresh_states(self):
        changed = False
        for name, transaction in list(self.accepted_transactions.items()):
            if hasattr(transaction, "applied"):
                if transaction.applied and name not in self.states:
                    self.states[name] = "Accepted"
                    changed = True
                elif not transaction.applied and self.states.get(name) == "Accepted":
                    self.states.pop(name)
                    changed = True
            elif not any(entry is transaction for entry in self.browser.session.undo_stack):
                self.states.pop(name,None)
                self.applied_counts.pop(name,None)
                del self.accepted_transactions[name]
                changed = True
        if changed:
            self.show()

    def show(self):
        from PIL import ImageDraw,ImageTk
        frame = self.candidates[self.position]
        from .visual_frame_similarity import frame_parent_map
        preserve_style = frame["name"] in frame_parent_map(self.browser.session.document)[0]
        destinations = frame_regions(self.browser.session.document,frame)
        self.plan = transfer_plan(self.sources,destinations,self.mode,self.matching,
                                  (self.browser.session.document["source"]["width"],self.browser.session.document["source"]["height"]))
        if self.mode == "replace_layout":
            targets_by_id = {target["id"]: index for index, target in enumerate(destinations)}
            source_ids = {source["id"] for source in self.sources}
            self.plan = {"pairs": [(index, targets_by_id[source["id"]])
                                   for index, source in enumerate(self.sources) if source["id"] in targets_by_id],
                         "add": [index for index, source in enumerate(self.sources) if source["id"] not in targets_by_id],
                         "disable": [index for index, target in enumerate(destinations) if target["id"] not in source_ids],
                         "ambiguous": False}
        state = self.states.get(frame["name"],"Pending; no changes saved")
        accepted = sum(value == "Accepted" for value in self.states.values())
        excluded = sum(value.startswith("Excluded") for value in self.states.values())
        pending = len(self.candidates)-accepted-excluded
        end = " · Review complete" if pending == 0 else " · End of list; select a pending frame" if self.position == len(self.candidates)-1 else ""
        detail = (f" · {self.applied_counts[frame['name']]} tracks changed"
                  if state == "Accepted" and frame["name"] in self.applied_counts else "")
        ambiguity = " · Ambiguous duplicate labels: inspect positions before accepting" if self.plan["ambiguous"] else ""
        self.caption.configure(text=f"{self.position+1}/{len(self.candidates)} · {frame['name']} · {frame['distance_percent']:.3f}% · {state}{detail}\n{MODES[self.mode]}{ambiguity}\n{accepted} accepted · {excluded} excluded · {pending} pending{end}")
        for position,candidate in enumerate(self.candidates):
            label = self.states.get(candidate["name"],"Pending").split(";")[0]
            if label == "Accepted" and self.applied_counts.get(candidate["name"]) == 0:
                label = "Accepted (no changes)"
            self.candidate_tree.set(str(position),"state",label)
        self.candidate_tree.selection_set(str(self.position))
        self.candidate_tree.focus(str(self.position))
        self.candidate_tree.see(str(self.position))
        self.tree.delete(*self.tree.get_children())
        boxes = []
        def reading(track):
            return track["text"] + (" | Translation: "+track["translated_text"] if track.get("translated_text") else "")
        for i,j in self.plan["pairs"]:
            source,target = self.sources[i],destinations[j]
            decision = "rejected" if not source["enabled"] else "accepted" if source["reviewed"] else "pending"
            shared = target["id"] in {item["id"] for item in self.sources}
            action = ("Use authoritative element" if self.mode == "replace_layout" else
                      "Already shared (unchanged)" if shared else "Already matches (unchanged)"
                      if not transfer_changes(source,target,self.mode,preserve_style=preserve_style) else f"Update ({decision})")
            self.tree.insert("","end",values=(action,reading(target),reading(source)))
            boxes.append(source["bbox"] if self.mode == "replace_layout" else target["bbox"])
        for i in self.plan["add"]:
            self.tree.insert("","end",values=("Extend source display" if self.mode == "replace_layout" else "Add","",reading(self.sources[i])))
            boxes.append(self.sources[i]["bbox"])
        for j in self.plan["disable"]:
            self.tree.insert("","end",values=("Hide here (retain backup)" if self.mode == "replace_layout" else "Disable",destinations[j]["text"],""))
        paired = {j for _,j in self.plan["pairs"]} | set(self.plan["disable"])
        for j,target in enumerate(destinations):
            if j not in paired:
                self.tree.insert("","end",values=("Keep (no region match)",reading(target),"Unchanged"))
        used = {i for i,_ in self.plan["pairs"]} | set(self.plan["add"])
        for i,source in enumerate(self.sources):
            if i not in used:
                self.tree.insert("","end",values=("Not transferred (no region match)","",reading(source)))
        for index,item in enumerate((self.source,frame)):
            try:
                image = frame_image(self.browser.session,item)
                if index == 1:
                    draw = ImageDraw.Draw(image)
                    width,height = self.browser.session.document["source"]["width"],self.browser.session.document["source"]["height"]
                    for box in boxes:
                        draw.rectangle((box[0]*image.width/width,box[1]*image.height/height,
                                        box[2]*image.width/width,box[3]*image.height/height),outline="#00bfff",width=3)
                image.thumbnail((420,280))
                photo = ImageTk.PhotoImage(image,master=self.window)
                self.images[index].configure(image=photo,text="")
                self.images[index].image = photo
            except Exception as error:
                self.images[index].configure(image="",text=str(error))
                self.images[index].image = None
        self.accept_button.configure(state="disabled" if self.accepting or state == "Accepted" else "normal")
        self.accept_remaining_button.configure(state="disabled" if self.accepting else "normal")
        self.exclude_button.configure(state="disabled" if self.accepting or state in ("Accepted", "Applying") or state.startswith("Excluded") else "normal")
        self.previous_button.configure(state="disabled" if self.position == 0 else "normal")
        self.next_button.configure(state="disabled" if self.position == len(self.candidates)-1 else "normal")

    def accept(self):
        from tkinter import messagebox
        frame = self.candidates[self.position]
        if self.accepting or self.states.get(frame["name"]) == "Accepted" or not self.browser.owner.discard_allowed():
            return
        if self.browser.owner.async_saves:
            self.accepting = True
            self.states[frame["name"]] = "Applying"
            self.accept_button.configure(state="disabled")
            self.accept_remaining_button.configure(state="disabled")
            self.exclude_button.configure(state="disabled")
            self.candidate_tree.set(str(self.position), "state", "Applying")
            position = self.position
            def completed(count, error):
                self.accepting = False
                if error is not None:
                    self.states.pop(frame["name"], None)
                    messagebox.showerror("Could not transfer frame OCR", str(error), parent=self.browser.owner.root)
                else:
                    self.states[frame["name"]] = "Accepted"
                    self.applied_counts[frame["name"]] = count
                    if count:
                        self.accepted_transactions[frame["name"]] = self.browser.session.undo_stack[-1]
                    else:
                        self.accepted_transactions.pop(frame["name"], None)
                if self.window.winfo_exists():
                    if error is None and self.finish_if_complete():
                        return
                    if error is None and self.position == position:
                        self.navigate(1)
                    else:
                        self.show()
            self.browser.owner.transfer_frames_async(self.sources, [frame], self.mode, completed, allow_ambiguous=True,matching=self.matching)
            return
        try:
            count = self.browser.session.transfer_frames(self.sources,[frame],self.mode,allow_ambiguous=True,matching=self.matching)
            self.states[frame["name"]] = "Accepted"
            self.applied_counts[frame["name"]] = count
            if count:
                self.accepted_transactions[frame["name"]] = self.browser.session.undo_stack[-1]
            else:
                self.accepted_transactions.pop(frame["name"], None)
            self.browser.owner.refresh_list(force=True)
            if not self.finish_if_complete():
                self.navigate(1)
        except Exception as error:
            messagebox.showerror("Could not transfer frame OCR",str(error),parent=self.window)

    def accept_remaining(self, frames=None, close_on_success=False):
        """Transfer every undecided candidate in one batch, preserving exclusions."""
        from tkinter import messagebox
        if self.accepting or not self.browser.owner.discard_allowed():
            return
        frames = [frame for frame in (self.candidates if frames is None else frames)
                  if not self.states.get(frame["name"], "").startswith(("Accepted", "Excluded"))]
        if not frames:
            self.finish_if_complete()
            return
        previous = {frame["name"]: self.states.get(frame["name"]) for frame in frames}
        self.accepting = True
        for frame in frames:
            self.states[frame["name"]] = "Applying"
        self.show()

        def completed(count, error):
            self.accepting = False
            if error is not None:
                for name, state in previous.items():
                    if state is None:
                        self.states.pop(name, None)
                    else:
                        self.states[name] = state
                messagebox.showerror("Could not transfer frame OCR", str(error), parent=self.browser.owner.root)
                if self.window.winfo_exists():
                    self.show()
                return
            for frame in frames:
                name = frame["name"]
                self.states[name] = "Accepted"
                if count:
                    self.accepted_transactions[name] = self.browser.session.undo_stack[-1]
                    self.applied_counts.pop(name, None)
                else:
                    self.accepted_transactions.pop(name, None)
                    self.applied_counts[name] = 0
            self.browser.owner.refresh_list(force=True)
            if self.window.winfo_exists():
                if close_on_success:
                    self.window.destroy()
                else:
                    self.finish_if_complete()

        if self.browser.owner.async_saves:
            self.browser.owner.transfer_frames_async(self.sources, frames, self.mode, completed, allow_ambiguous=True,matching=self.matching)
        else:
            try:
                count = self.browser.session.transfer_frames(self.sources, frames, self.mode, allow_ambiguous=True,matching=self.matching)
            except Exception as error:
                completed(None, error)
            else:
                completed(count, None)

    def exclude(self):
        if self.accepting:
            return
        frame = self.candidates[self.position]
        if self.states.get(frame["name"]) not in ("Accepted", "Applying"):
            self.states[frame["name"]] = "Excluded; no changes saved"
            if not self.finish_if_complete():
                self.navigate(1)

    def finish_if_complete(self):
        if all(self.states.get(frame["name"], "").startswith(("Accepted", "Excluded"))
               for frame in self.candidates):
            self.window.destroy()
            return True
        return False


class GridCandidateReview(CandidateReview):
    """Paged contact sheet; selection alone never edits the document."""

    def __init__(self, browser, source, sources, candidates, mode, matching=None, settings=None):
        import tkinter as tk
        from tkinter import ttk
        self.browser,self.source,self.sources,self.candidates,self.mode = browser,source,copy.deepcopy(sources),candidates,mode
        self.matching = (region_matching_settings(browser.session.document) if matching is None
                         else validate_region_matching(matching))
        self.settings = (frame_similarity_settings(browser.session.document) if settings is None
                         else validate_similarity_settings(settings))
        self.position,self.states = 0,{}
        self.accepted_transactions,self.applied_counts = {},{}
        self.accepting = False
        self.selected = set()
        self.generation = 0
        self.click_job = self.resize_job = None
        self.results = queue.Queue()
        self.thumbnail_cache = {}
        self.window = tk.Toplevel(browser.window)
        self.window.title("Review similar frames")
        self.window.minsize(700,500)
        owner = browser.owner
        saved = getattr(owner,"_similar_review_view",None)
        if saved:
            self.window.geometry(saved[0])
            self.window.state(saved[1])
            self.window.attributes("-fullscreen",saved[2])
        else:
            try:
                self.window.state("zoomed")
            except tk.TclError:
                self.window.attributes("-fullscreen",True)
        self.window.columnconfigure(0,weight=1)
        self.window.rowconfigure(2,weight=1)
        controls = ttk.Frame(self.window,padding=8)
        controls.grid(row=0,column=0,sticky="ew")
        self.rows,self.columns = tk.StringVar(value="4"),tk.StringVar(value="4")
        for label,value in (("Rows",self.rows),("Columns",self.columns)):
            ttk.Label(controls,text=label).pack(side="left",padx=5)
            ttk.Spinbox(controls,from_=1,to=10,textvariable=value,width=4).pack(side="left")
        ttk.Button(controls,text="Apply grid",command=self.resize_grid).pack(side="left",padx=8)
        ttk.Button(controls,text="Full screen",command=self.toggle_fullscreen).pack(side="right")
        ttk.Button(controls,text="Close",command=self.window.destroy).pack(side="right",padx=8)
        self.caption = ttk.Label(self.window,padding=8)
        self.caption.grid(row=1,column=0,sticky="ew")
        self.sheet = ttk.Frame(self.window)
        self.sheet.grid(row=2,column=0,sticky="nsew")
        transfer_controls = ttk.Frame(self.window,padding=(8,4))
        transfer_controls.grid(row=3,column=0,sticky="ew")
        self.mode_value = tk.StringVar(value=MODES[self.mode])
        self.mode_box = ttk.Combobox(transfer_controls,textvariable=self.mode_value,
                                     values=list(MODES.values()),state="readonly",width=75)
        self.mode_box.pack(side="left")
        self.mode_box.bind("<<ComboboxSelected>>",self.mode_changed)
        self.gear_image = gear_icon(self.window)
        self.settings_button = ttk.Button(transfer_controls,image=self.gear_image,command=self.open_settings)
        self.settings_button.pack(side="left",padx=8)
        tooltip(self.settings_button,"Find similar frames and match individual rectangles")
        buttons = ttk.Frame(self.window,padding=8)
        buttons.grid(row=4,column=0,sticky="ew")
        buttons.columnconfigure((0,2),weight=1,uniform="navigation")
        left_buttons = ttk.Frame(buttons)
        left_buttons.grid(row=0,column=0,sticky="w")
        action_buttons = ttk.Frame(buttons)
        action_buttons.grid(row=0,column=1)
        right_buttons = ttk.Frame(buttons)
        right_buttons.grid(row=0,column=2,sticky="e")
        self.previous_button = ttk.Button(left_buttons,text="Previous",command=lambda:self.navigate(-1))
        self.previous_button.pack(side="left")
        self.exclude_button = ttk.Button(action_buttons,text="Exclude selected from batch",command=self.exclude)
        self.exclude_button.pack(side="left",padx=8)
        self.accept_button = ttk.Button(action_buttons,text="Accept selected and close",command=self.accept)
        self.accept_button.pack(side="left",padx=8)
        self.accept_remaining_button = ttk.Button(action_buttons,text="Accept for all remaining",command=self.accept_remaining)
        self.accept_remaining_button.pack(side="left",padx=8)
        info = ttk.Label(left_buttons,text="ⓘ",cursor="hand2")
        info.pack(side="left",padx=8)
        tooltip(info,LAYOUT_NOTE)
        self.accept_shown_button = ttk.Button(right_buttons,text="Accept all shown",command=self.accept_all_shown)
        self.accept_shown_button.pack(side="left",padx=8)
        self.next_button = ttk.Button(right_buttons,text="Next",command=lambda:self.navigate(1))
        self.next_button.pack(side="left")
        self.grid_rows,self.grid_columns = 4,4
        self.window.bind("<Destroy>",self.destroyed,add="+")
        self.window.bind("<Configure>",self.remember_view,add="+")
        self.window.bind("<Escape>",lambda event:self.window.attributes("-fullscreen",False))
        self.sheet.bind("<Configure>",self.resized)
        self.poll_job = self.window.after(40,self.poll_images)
        self.show()

    def mode_changed(self,event=None):
        from tkinter import messagebox
        previous = self.mode
        try:
            mode = next(key for key,value in MODES.items() if value == self.mode_value.get())
            self.browser.session.save_transfer_mode(mode)
        except Exception as error:
            self.mode_value.set(MODES[previous])
            messagebox.showerror("Could not save copy mode", str(error), parent=self.window)
            return
        self.mode = mode
        self.update_caption()

    def open_settings(self):
        if self.accepting:
            return
        current = getattr(self,"settings_dialog",None)
        if current is not None and current.window.winfo_exists():
            current.window.lift()
            return
        self.settings_dialog = TransferDialog(self.browser,grid_review=self)

    def apply_settings(self,candidates,settings,matching,mode):
        changed = [frame["name"] for frame in candidates] != [frame["name"] for frame in self.candidates]
        self.settings,self.matching,self.mode = dict(settings),dict(matching),mode
        self.mode_value.set(MODES[mode])
        self.candidates = candidates
        if changed:
            if self.click_job is not None:
                self.window.after_cancel(self.click_job)
                self.click_job = None
            self.selected.intersection_update(frame["name"] for frame in candidates)
            self.position = 0
            self.show()
        else:
            self.update_caption()

    def toggle_fullscreen(self):
        self.window.attributes("-fullscreen",not self.window.attributes("-fullscreen"))

    def destroyed(self,event):
        if event.widget is not self.window:
            return
        self.generation += 1
        for job in (self.click_job,self.resize_job,self.poll_job):
            if job is not None:
                self.window.after_cancel(job)

    def remember_view(self,event):
        if event.widget is self.window:
            self.browser.owner._similar_review_view = (self.window.geometry(),self.window.state(),
                                                       bool(self.window.attributes("-fullscreen")))

    def resize_grid(self):
        from tkinter import messagebox
        try:
            rows,columns = int(self.rows.get()),int(self.columns.get())
            if not 1 <= rows <= 10 or not 1 <= columns <= 10:
                raise ValueError()
        except ValueError:
            messagebox.showerror("Invalid grid","Rows and columns must be integers from 1 to 10.",parent=self.window)
            return
        first = self.position*self.grid_rows*self.grid_columns
        self.grid_rows,self.grid_columns = rows,columns
        self.position = first//(rows*columns)
        self.show()

    def resized(self,event):
        if self.resize_job is not None:
            self.window.after_cancel(self.resize_job)
        self.resize_job = self.window.after(180,self.show)

    def navigate(self,step):
        pages = (len(self.candidates)-1)//(self.grid_rows*self.grid_columns)+1
        self.position = max(0,min(pages-1,self.position+step))
        self.show()

    def toggle(self,frame):
        self.click_job = None
        name = frame["name"]
        if self.accepting or self.states.get(name,"").startswith(("Accepted","Excluded","Applying")):
            return
        if name in self.selected:
            self.selected.remove(name)
        else:
            self.selected.add(name)
        self.variables[name].set(name in self.selected)
        self.update_buttons()

    def clicked(self,frame):
        if self.click_job is not None:
            self.window.after_cancel(self.click_job)
        self.click_job = self.window.after(240,lambda:self.toggle(frame))

    def enlarge(self,frame):
        import tkinter as tk
        from tkinter import ttk
        if self.click_job is not None:
            self.window.after_cancel(self.click_job)
            self.click_job = None
        popup = tk.Toplevel(self.window)
        popup.title(frame["name"])
        popup.geometry("1100x750")
        popup.minsize(300,200)
        label = ttk.Label(popup,text="Loading image…",anchor="center")
        label.pack(fill="both",expand=True)
        original = []
        def redraw(event=None):
            if original and label.winfo_exists():
                from PIL import ImageTk
                image = original[0].copy()
                image.thumbnail((max(1,label.winfo_width()-12),max(1,label.winfo_height()-12)))
                label.image = ImageTk.PhotoImage(image,master=popup)
                label.configure(image=label.image,text="")
        def loaded(image,error):
            if not label.winfo_exists():
                return
            if error:
                label.configure(text=str(error))
            else:
                original.append(image)
                redraw()
        label.bind("<Configure>",redraw)
        popup.bind("<Escape>",lambda event:popup.destroy())
        threading.Thread(target=self.load_images,args=([(frame,None,loaded)],),daemon=True).start()

    def load_images(self,requests,generation=None):
        for frame,size,callback in requests:
            if generation is not None and generation != self.generation:
                return
            try:
                key = (frame["name"],size)
                image = self.thumbnail_cache.get(key) if size else None
                if image is None:
                    image = frame_image(self.browser.session,frame)
                    if size:
                        image.thumbnail(size)
                        if len(self.thumbnail_cache) >= 100:
                            self.thumbnail_cache.pop(next(iter(self.thumbnail_cache)))
                        self.thumbnail_cache[key] = image
                self.results.put((callback,image,None))
            except Exception as error:
                self.results.put((callback,None,error))

    def poll_images(self):
        try:
            while True:
                callback,image,error = self.results.get_nowait()
                callback(image,error)
        except queue.Empty:
            pass
        self.poll_job = self.window.after(40,self.poll_images)

    def update_buttons(self):
        self.mode_box.configure(state="disabled" if self.accepting else "readonly")
        self.settings_button.configure(state="disabled" if self.accepting else "normal")
        self.accept_button.configure(state="normal" if self.selected and not self.accepting else "disabled")
        self.exclude_button.configure(state="normal" if self.selected and not self.accepting else "disabled")
        self.accept_remaining_button.configure(state="disabled" if self.accepting else "normal")
        pending_shown = any(not self.states.get(name,"").startswith(("Accepted","Excluded","Applying"))
                            for name in self.variables)
        self.accept_shown_button.configure(state="normal" if pending_shown and not self.accepting else "disabled")

    def accept_all_shown(self):
        """Check pending frames on this page without transferring or saving."""
        if self.accepting:
            return
        if self.click_job is not None:
            self.window.after_cancel(self.click_job)
            self.click_job = None
        for name,variable in self.variables.items():
            if not self.states.get(name,"").startswith(("Accepted","Excluded","Applying")):
                self.selected.add(name)
                variable.set(True)
        self.update_buttons()

    def update_caption(self):
        size = self.grid_rows*self.grid_columns
        pages = max(1,(len(self.candidates)-1)//size+1)
        names = {frame["name"] for frame in self.candidates}
        accepted = sum(self.states.get(name) == "Accepted" for name in names)
        excluded = sum(self.states.get(name,"").startswith("Excluded") for name in names)
        self.caption.configure(text=f"Source: {self.source['name']} · Page {self.position+1}/{pages} · "
                               f"{accepted} accepted · {excluded} excluded · {len(self.candidates)-accepted-excluded} pending\n"
                               f"{MODES[self.mode]} · Click to select; double-click to enlarge")

    def show(self):
        import tkinter as tk
        from tkinter import ttk
        from PIL import ImageTk
        if self.resize_job is not None:
            self.window.after_cancel(self.resize_job)
        self.resize_job = None
        self.generation += 1
        generation = self.generation
        self.selected = {name for name in self.selected if not self.states.get(name,"").startswith(("Accepted","Excluded","Applying"))}
        for child in self.sheet.winfo_children():
            child.destroy()
        # Clear weights from the previous grid before changing its dimensions.
        for i in range(10):
            self.sheet.rowconfigure(i,weight=1 if i < self.grid_rows else 0,uniform="rows")
            self.sheet.columnconfigure(i,weight=1 if i < self.grid_columns else 0,uniform="columns")
        size = self.grid_rows*self.grid_columns
        pages = max(1,(len(self.candidates)-1)//size+1)
        self.update_caption()
        self.variables = {}
        requests = []
        width = max(80,self.sheet.winfo_width()//self.grid_columns-16)
        height = max(45,self.sheet.winfo_height()//self.grid_rows-54)
        for index,frame in enumerate(self.candidates[self.position*size:(self.position+1)*size]):
            cell = ttk.Frame(self.sheet,padding=4)
            cell.grid_propagate(False)
            cell.grid(row=index//self.grid_columns,column=index%self.grid_columns,sticky="nsew")
            cell.rowconfigure(0,weight=1)
            cell.columnconfigure(0,weight=1)
            image_label = ttk.Label(cell,text="Loading…",anchor="center")
            image_label.grid(row=0,column=0,sticky="nsew")
            image_label.bind("<Button-1>",lambda event,f=frame:self.clicked(f))
            image_label.bind("<Double-Button-1>",lambda event,f=frame:self.enlarge(f))
            name = frame["name"]
            variable = self.variables[name] = tk.BooleanVar(value=name in self.selected)
            state = self.states.get(name,"Pending")
            check = ttk.Checkbutton(cell,text=f"{name} · {state}",variable=variable,command=lambda f=frame:self.toggle(f))
            check.grid(row=1,column=0,sticky="w")
            if state.startswith(("Accepted","Excluded","Applying")) or self.accepting:
                check.configure(state="disabled")
            def loaded(image,error,label=image_label,g=generation):
                if g != self.generation or not label.winfo_exists():
                    return
                if error:
                    label.configure(text=str(error))
                else:
                    label.image = ImageTk.PhotoImage(image,master=self.window)
                    label.configure(image=label.image,text="")
            requests.append((frame,(width,height),loaded))
        self.previous_button.configure(state="disabled" if self.position == 0 else "normal")
        self.next_button.configure(state="disabled" if self.position == pages-1 else "normal")
        self.update_buttons()
        threading.Thread(target=self.load_images,args=(requests,generation),daemon=True).start()

    def accept(self):
        frames = [frame for frame in self.candidates if frame["name"] in self.selected]
        if frames:
            super().accept_remaining(frames,close_on_success=True)

    def exclude(self):
        if self.accepting:
            return
        for name in self.selected:
            self.states[name] = "Excluded; no changes saved"
        self.selected.clear()
        if not self.finish_if_complete():
            self.show()
