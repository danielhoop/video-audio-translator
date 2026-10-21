"""Stage similar texts to receive their reference's accept/reject decision."""

import copy
import queue
import threading

from .visual_review_widgets import bind_table_boundaries
from .visual_transfer import SIMILARITY_DEFAULTS,validate_similarity_settings
from .visual_text_similarity import accepted_track,similar_text_tracks,track_signature,reference_action,comparison_text


class TextSimilarityReview:
    def __init__(self,owner,source_ids):
        import tkinter as tk
        from tkinter import ttk
        self.owner,self.session = owner,owner.session
        self.source_ids = list(dict.fromkeys(source_ids if isinstance(source_ids, (list, tuple)) else [source_ids]))
        self.source_id = self.source_ids[0]
        self.window = tk.Toplevel(owner.root)
        self.window.title("Review similar texts")
        self.window.geometry("1300x850")
        self.window.minsize(900,650)
        self.window.columnconfigure(0,weight=1)
        self.window.rowconfigure(2,weight=1)
        self.generation,self.search_job,self.poll_job = 0,None,None
        self.results = queue.Queue()
        self.overrides,self.signatures = {},{}
        self.matches,self.tracks = None,{}
        self.searching = False
        sources = [self.session.track(identifier) for identifier in self.source_ids]
        source = sources[0]
        self.action = reference_action(source)
        self.action_verb = "Reject" if self.action == "rejected" else "Accept"
        self.reference_signatures = {track["id"]: track_signature(track) for track in sources}
        ttk.Label(self.window,text=(f"References: {len(sources)} selected texts\n"
                                    f"Action for selected similar texts: {self.action_verb}"),
                  padding=8,wraplength=1200).grid(row=0,column=0,sticky="ew")
        metrics = ttk.LabelFrame(self.window,text="Find similar individual texts",padding=10)
        metrics.grid(row=1,column=0,sticky="ew",padx=8)
        settings = getattr(owner,"_text_similarity_settings",dict(SIMILARITY_DEFAULTS,rectangles=False,text=True))
        self.rectangles = tk.BooleanVar(value=settings["rectangles"])
        self.text = tk.BooleanVar(value=settings["text"])
        self.operator = tk.StringVar(value=settings["operator"])
        self.position = tk.StringVar(value=f"{settings['position_percent']:g}")
        self.distance = tk.StringVar(value=f"{settings['text_percent']:g}")
        self.length = tk.StringVar(value=f"{settings['length_percent']:g}")
        self.field = tk.StringVar(value="Source text")
        self.include_accepted = tk.BooleanVar(value=getattr(owner,"_text_similarity_include_accepted",True))
        saved_hide_children = self.session.document.get("processing", {}).get("visual_review", {}).get(
            "frame_transfer_hide_children", True)
        if type(saved_hide_children) is not bool:
            saved_hide_children = True
        self.hide_children = tk.BooleanVar(value=saved_hide_children)
        ttk.Checkbutton(metrics,text="Rectangle position",variable=self.rectangles).grid(row=0,column=0,sticky="w")
        self.position_entry = ttk.Entry(metrics,textvariable=self.position,width=7)
        self.position_entry.grid(row=0,column=1,padx=6)
        ttk.Label(metrics,text="% position difference").grid(row=0,column=2,sticky="w")
        ttk.Checkbutton(metrics,text="Include already accepted",variable=self.include_accepted).grid(row=0,column=4,columnspan=2,sticky="w",padx=6)
        self.operator_box = ttk.Combobox(metrics,textvariable=self.operator,values=("And","Or"),state="readonly",width=7)
        self.operator_box.grid(row=1,column=0,sticky="w",pady=4)
        ttk.Checkbutton(metrics,text="Text",variable=self.text).grid(row=2,column=0,sticky="w")
        self.distance_entry = ttk.Entry(metrics,textvariable=self.distance,width=7)
        self.distance_entry.grid(row=2,column=1,padx=6)
        ttk.Label(metrics,text="% Levenshtein distance").grid(row=2,column=2,sticky="w")
        self.length_entry = ttk.Entry(metrics,textvariable=self.length,width=7)
        self.length_entry.grid(row=2,column=3,padx=6)
        ttk.Label(metrics,text="% length tolerance").grid(row=2,column=4,sticky="w")
        fields = ["Source text"]
        if any(track.get("translated_text") for track in sources):
            fields.append("Translation")
        fields.append("Final text")
        self.field_box = ttk.Combobox(metrics,textvariable=self.field,values=fields,state="readonly",width=16)
        self.field_box.grid(row=2,column=5,padx=12)
        ttk.Label(metrics,text="Source text compares original OCR; Final text compares corrected source text with OCR fallback.\n"
                  "Position: mean difference of four corners, normalized by image width/height. Each item is one rectangle.",
                  wraplength=1100).grid(row=3,column=0,columnspan=6,sticky="w",pady=(6,0))
        ttk.Checkbutton(metrics,text="Hide children",variable=self.hide_children).grid(
            row=4,column=0,sticky="w",pady=(6,0))
        lists = ttk.Panedwindow(self.window,orient="horizontal")
        lists.grid(row=2,column=0,sticky="nsew",padx=8,pady=8)
        self.tables,self.titles = [],[]
        for index,title in enumerate(("Available for review","Copy targets")):
            panel = ttk.Frame(lists,padding=5)
            lists.add(panel,weight=1)
            panel.columnconfigure(0,weight=1)
            panel.rowconfigure(1,weight=1)
            label = ttk.Label(panel,text=title)
            label.grid(row=0,column=0,sticky="w")
            self.titles.append(label)
            table = ttk.Treeview(panel,columns=("id","text","status","position","distance"),show="headings",selectmode="extended")
            for name,caption,width in (("id","Track / time",130),("text","Text",290),
                                       ("status","Saved status",95),("position","Position %",80),("distance","Text %",70)):
                table.heading(name,text=caption)
                table.column(name,width=width,stretch=name == "text")
            table.grid(row=1,column=0,sticky="nsew")
            scroll = ttk.Scrollbar(panel,orient="vertical",command=table.yview)
            scroll.grid(row=1,column=1,sticky="ns")
            table.configure(yscrollcommand=scroll.set)
            horizontal = ttk.Scrollbar(panel,orient="horizontal",command=table.xview)
            horizontal.grid(row=2,column=0,sticky="ew")
            table.configure(xscrollcommand=horizontal.set)
            list_buttons = ttk.Frame(panel)
            list_buttons.grid(row=3,column=0,sticky="w",pady=(6,0))
            ttk.Button(list_buttons,text="Select all",command=lambda side=index:self.select_all(side)).pack(side="left")
            ttk.Button(list_buttons,text="Move all →" if index == 0 else "← Move all",
                       command=lambda side=index:self.move_all(side)).pack(side="left",padx=(8,0))
            bind_table_boundaries(table)
            table.bind("<Return>",lambda event,side=index:self.move(side))
            table.bind("<ButtonRelease-1>",lambda event,side=index:self.click(event,side))
            table.bind("<<TreeviewSelect>>",lambda event,side=index:self.show_details(side))
            table.bind("<Control-a>",lambda event,side=index:self.select_all(side))
            table.bind("<Command-a>",lambda event,side=index:self.select_all(side))
            menu = tk.Menu(table,tearoff=False)
            menu.add_command(label=self.action_verb if index == 0 else "Remove",command=lambda side=index:self.move(side))
            table.bind("<Button-3>",lambda event,side=index,popup=menu:self.context_menu(event,side,popup))
            table.bind("<Control-Button-1>",lambda event,side=index,popup=menu:self.mac_menu(event,side,popup))
            self.tables.append(table)
        self.details = tk.Text(self.window,height=5,wrap="word",state="disabled")
        self.details.grid(row=3,column=0,sticky="ew",padx=8)
        footer = ttk.Frame(self.window,padding=8)
        footer.grid(row=4,column=0,sticky="ew")
        footer.columnconfigure(0,weight=1)
        self.status = ttk.Label(footer,text="Finding similar texts…",wraplength=850)
        self.status.grid(row=0,column=0,sticky="w")
        self.spinner = ttk.Progressbar(footer,mode="indeterminate",length=100)
        self.spinner.grid(row=1,column=0,sticky="w")
        ttk.Button(footer,text="Cancel",command=self.window.destroy).grid(row=0,column=1,padx=8)
        self.apply_button = ttk.Button(footer,text="Copy reference text to selected and save",command=self.apply)
        self.apply_button.grid(row=0,column=2)
        for variable in (self.rectangles,self.text,self.operator,self.position,self.distance,self.length,self.field,self.include_accepted):
            variable.trace_add("write",lambda *args:self.changed())
        self.hide_children.trace_add("write",self.hide_children_changed)
        self.window.bind("<Destroy>",self.destroyed,add="+")
        self.window.bind("<Escape>",lambda event:self.window.destroy())
        self.changed()

    def changed(self):
        self.owner._text_similarity_include_accepted = self.include_accepted.get()
        self.generation += 1
        self.searching = True
        if not self.include_accepted.get():
            for identifier in list(self.overrides):
                if accepted_track(self.tracks[identifier]):
                    self.overrides.pop(identifier,None)
                    self.signatures.pop(identifier,None)
        if self.matches is not None:
            self.render()
        self.apply_button.configure(state="disabled")
        self.position_entry.configure(state="normal" if self.rectangles.get() else "disabled")
        for entry in (self.distance_entry,self.length_entry):
            entry.configure(state="normal" if self.text.get() else "disabled")
        self.operator_box.configure(state="readonly" if self.rectangles.get() and self.text.get() else "disabled")
        if self.search_job is not None:
            self.window.after_cancel(self.search_job)
        self.search_job = self.window.after(250,self.find)

    def hide_children_changed(self,*_):
        self.changed()
        try:
            self.session.save_transfer_hide_children(self.hide_children.get())
        except Exception as error:
            from tkinter import messagebox
            messagebox.showerror("Could not save Hide children setting",str(error),parent=self.window)

    def find(self):
        import math
        if self.search_job is not None:
            self.window.after_cancel(self.search_job)
        self.search_job = None
        if self.owner.session is not self.session:
            self.status.configure(text="The open file changed. Close this dialog and reopen similar texts.")
            return
        settings = dict(SIMILARITY_DEFAULTS,rectangles=self.rectangles.get(),text=self.text.get(),operator=self.operator.get())
        try:
            for key,variable,enabled in (("position_percent",self.position,self.rectangles.get()),
                                         ("text_percent",self.distance,self.text.get()),("length_percent",self.length,self.text.get())):
                try:
                    value = float(variable.get().replace(",","."))
                    if not math.isfinite(value) or not 0 <= value <= 100:
                        raise ValueError()
                    settings[key] = value
                except ValueError:
                    if enabled:
                        raise ValueError("Enter decimal percentages from 0 to 100.") from None
            settings = validate_similarity_settings(settings)
        except ValueError as error:
            self.status.configure(text=str(error))
            self.spinner.stop()
            self.spinner.grid_remove()
            return
        field = {"Source text": "raw_text", "Translation": "translated_text", "Final text": "final_text"}[self.field.get()]
        tracks = copy.deepcopy(self.session.document["tracks"])
        source = self.session.document["source"]
        size = [source["width"],source["height"]]
        generation = self.generation
        include_accepted = self.include_accepted.get()
        if self.hide_children.get():
            from .visual_frame_similarity import frame_parent_map
            from .visual_review import frame_references
            child_frames, parent_frames = frame_parent_map(self.session.document)
            grouped_frames = set(child_frames) | set(parent_frames)
            hidden_children = set()
            for track in tracks:
                references = set(frame_references(track))
                if (references.intersection(child_frames) and
                        not any(name in parent_frames or name not in grouped_frames for name in references)):
                    hidden_children.add(track["id"])
            tracks = [track for track in tracks
                      if track["id"] not in hidden_children or track["id"] in self.source_ids]
        self.spinner.grid()
        self.spinner.start(70)
        self.status.configure(text="Finding similar texts across all tracks, including items hidden by the main filters…")
        def worker():
            try:
                matches_by_id = {}
                for source_id in self.source_ids:
                    for match in similar_text_tracks(source_id,tracks,size,settings,field,include_accepted):
                        identifier = match["name"]
                        if identifier not in self.source_ids and identifier not in matches_by_id:
                            matches_by_id[identifier] = match
                matches = list(matches_by_id.values())
                self.results.put((generation,tracks,matches,settings,field,None))
            except Exception as error:
                self.results.put((generation,tracks,None,settings,field,error))
        threading.Thread(target=worker,daemon=True,name="similar-text-search").start()
        if self.poll_job is None:
            self.poll_job = self.window.after(40,self.poll)

    def poll(self):
        self.poll_job = None
        try:
            while True:
                generation,tracks,matches,settings,field,error = self.results.get_nowait()
                if generation != self.generation:
                    continue
                self.spinner.stop()
                self.spinner.grid_remove()
                if error:
                    self.status.configure(text=str(error))
                    return
                self.matches,self.tracks = matches,{track["id"]:track for track in tracks}
                self.active_field = field
                self.owner._text_similarity_settings = settings
                self.searching = False
                self.render()
                return
        except queue.Empty:
            self.poll_job = self.window.after(40,self.poll)

    def render(self):
        for table in self.tables:
            table.delete(*table.get_children())
        by_id = {item["name"]:item for item in self.matches}
        identifiers = list(by_id)+[identifier for identifier in self.overrides if identifier not in by_id]
        for identifier in identifiers:
            track = self.tracks[identifier]
            if accepted_track(track) and not self.include_accepted.get():
                continue
            accepted = identifier in self.overrides
            match = by_id.get(identifier,{})
            def percentage(key):
                value = match.get(key)
                return "—" if value is None else f"{value:.3f}"
            label = identifier
            self.tables[int(accepted)].insert("","end",iid=identifier,values=(f"{label} · {track['start']:.2f}s",
                " ".join(comparison_text(track,self.active_field).splitlines()),"Accepted" if accepted_track(track) else "Excluded" if not track.get("enabled",True) else "Not accepted",
                percentage("rectangle_distance_percent"),percentage("text_distance_percent")))
        for title,table,text in zip(self.titles,self.tables,("Available for review","Copy targets")):
            title.configure(text=f"{text} · {len(table.get_children())}")
        self.status.configure(text=f"{len(self.matches)} similar texts across {len(self.source_ids)} references · "
                              f"{len(self.overrides)} selected to {self.action_verb.lower()}. "
                              "The reference text and review decision are copied to selected texts. Remove only cancels a staged choice.")
        self.apply_button.configure(state="normal" if self.overrides and not self.searching else "disabled")
        self.field_box.configure(state="disabled" if self.overrides else "readonly")

    def move(self,side):
        if self.searching:
            return "break"
        selected = self.tables[side].selection()
        for identifier in selected:
            if side == 1:
                self.overrides.pop(identifier,None)
                self.signatures.pop(identifier,None)
            else:
                self.overrides[identifier] = True
                self.signatures[identifier] = track_signature(self.tracks[identifier])
        self.render()
        target = self.tables[1-side]
        visible = [identifier for identifier in selected if target.exists(identifier)]
        if visible:
            target.selection_set(visible)
            target.focus(visible[0])
            target.see(visible[0])
            target.focus_set()
            self.show_details(1-side)
        return "break"

    def click(self,event,side):
        table = self.tables[side]
        identifier = table.identify_row(event.y)
        if identifier:
            if identifier not in table.selection():
                table.selection_set(identifier)
            return self.move(side)
        return "break"

    def select_all(self,side):
        self.tables[side].selection_set(self.tables[side].get_children())
        self.tables[side].focus_set()
        return "break"

    def move_all(self,side):
        if self.searching:
            return "break"
        self.select_all(side)
        return self.move(side)

    def context_menu(self,event,side,menu):
        table = self.tables[side]
        identifier = table.identify_row(event.y)
        if identifier:
            if identifier not in table.selection():
                table.selection_set(identifier)
            table.focus(identifier)
            try:
                menu.tk_popup(event.x_root,event.y_root)
            finally:
                menu.grab_release()
        return "break"

    def mac_menu(self,event,side,menu):
        if self.window.tk.call("tk", "windowingsystem") == "aqua":
            return self.context_menu(event,side,menu)

    def show_details(self,side):
        selected = self.tables[side].selection()
        if not selected:
            return
        track = self.tracks[selected[0]]
        text = f"{track['id']} · {track['start']:.2f}–{track['end']:.2f}s · Included: {track.get('enabled',True)}\n"
        text += f"Source: {track['text']}\nTranslation: {track.get('translated_text','')}"
        self.details.configure(state="normal")
        self.details.delete("1.0","end")
        self.details.insert("1.0",text)
        self.details.configure(state="disabled")

    def apply(self):
        from tkinter import messagebox
        if self.searching or not self.overrides or not self.owner.discard_allowed():
            return
        try:
            if self.owner.session is not self.session:
                raise ValueError("The open file changed. Reopen similar texts before applying.")
            for identifier, signature in self.reference_signatures.items():
                if track_signature(self.session.track(identifier)) != signature:
                    raise ValueError("A reference text or its decision changed. Reopen similar texts before applying.")
            for identifier,signature in self.signatures.items():
                if track_signature(self.session.track(identifier)) != signature:
                    raise ValueError("Some selected texts changed while this dialog was open. Reopen it to review the current texts.")
            if self.action == "rejected":
                identifiers = [key for key in self.overrides if self.session.track(key).get("enabled",True)
                               or not self.session.track(key).get("reviewed",False)
                               or self.session.track(key).get("review_status") != "rejected"]
            else:
                identifiers = [key for key in self.overrides if not accepted_track(self.session.track(key))
                               or (self.active_field == "translated_text" and self.session.track(key).get("translation_outdated"))]
            decision_field = "translated_text" if self.active_field == "translated_text" else "text"
            edits = None
            auto_translate = False
            if self.action == "accepted":
                reference = self.session.track(self.source_id)
                if decision_field == "translated_text":
                    reference_text = reference.get("translated_text", "")
                    if not reference_text.strip():
                        raise ValueError("The reference has no translation text to copy.")
                    edits = {identifier: (reference_text, None) for identifier in identifiers}
                else:
                    reference_text = reference["text"]
                    edits = {identifier: (reference_text, reference.get("language")) for identifier in identifiers}
                    auto_translate = self.session.document.get("stage") == "translated"
                    if auto_translate:
                        self.owner.ensure_save_worker()
            self.session.decide_many(identifiers,self.action,field=decision_field,edits=edits,
                                     auto_translate=auto_translate)
            self.owner.refresh_list(force=True)
            self.window.destroy()
        except Exception as error:
            messagebox.showerror("Could not apply text decisions",str(error),parent=self.window)

    def destroyed(self,event):
        if event.widget is self.window:
            self.generation += 1
            for job in (self.search_job,self.poll_job):
                if job is not None:
                    self.window.after_cancel(job)
