"""Per-document review workspace, separate from text decisions and undo."""

import copy

TEXT_VARIABLES = ("filter_var", "search", "search_match_case", "search_whole_word", "search_regex",
                  "confidence_mode", "confidence_threshold", "hide_similar")
FRAME_VARIABLES = ("filter", "search", "hide_similar")


def variables(window, names):
    return {name: getattr(window, name).get() for name in names}


def restore_variables(window, values, names):
    if not isinstance(values, dict):
        return
    for name in names:
        value = values.get(name)
        current = getattr(window, name).get()
        if type(value) is type(current):
            getattr(window, name).set(value)


def selection(tree):
    return {"selected": list(tree.selection()), "focused": tree.focus()}


def restore_selection(window, state, *, text=False):
    selected = state.get("selected", [])
    if not isinstance(selected, list):
        return
    selected = [row for row in selected if isinstance(row, str) and window.tree.exists(row)]
    window.tree.selection_set(selected)
    focused = state.get("focused")
    if focused not in selected:
        focused = next(iter(selected), None)
    if focused:
        window.tree.focus(focused)
        if text:
            window.identifier = focused
            window.show_current()
        else:
            window.show_frame()
        first = next(row for row in window.tree.get_children() if row in selected)
        window.tree.see(first)


def capture(owner):
    state = {"version": 1, "text": dict(variables(owner, TEXT_VARIABLES), **selection(owner.tree),
             family_filter=owner.family_filter,
             selected_frames=sorted(owner.selected_frames_filter) if owner.selected_frames_filter is not None else None,
             sort_column=owner.sort_column, sort_reverse=owner.sort_reverse), "frames": {"open": False}}
    browser = owner._frame_browser
    if browser is not None and browser.window.winfo_exists():
        browser.remember_view()
        state["frames"] = dict(variables(browser, FRAME_VARIABLES), **selection(browser.tree), open=True,
                               family_filter=browser.family_filter, element_filter=browser.element_filter,
                               element_filter_include_hidden=browser.element_filter_include_hidden,
                               navigation_frames=list(getattr(browser, "_navigation_frames", {})),
                               similar_names=sorted(browser.similar_names) if browser.similar_names is not None else None,
                               similar_source=browser.similar_source["name"] if browser.similar_source else None,
                               view=copy.deepcopy(getattr(owner, "_frame_review_view", None)))
    return state


def save(owner):
    if owner.session is None:
        return
    state = capture(owner)
    original = owner.session.document
    if original.get("processing", {}).get("visual_review", {}).get("workspace") == state:
        return
    owner.session.document = dict(original, processing=copy.deepcopy(original.get("processing", {})))
    owner.session.document["processing"].setdefault("visual_review", {})["workspace"] = state
    try:
        owner.session._commit()
    except BaseException:
        owner.session.document = original
        raise


def restore(owner, state):
    if not isinstance(state, dict) or state.get("version") != 1:
        return
    text = state.get("text", {})
    if not isinstance(text, dict):
        return
    owner._defer_refresh = True
    try:
        restore_variables(owner, text, TEXT_VARIABLES)
        family = text.get("family_filter")
        owner.family_filter = family if isinstance(family, str) else None
        owner._show_family_filter(owner.family_filter)
        names = text.get("selected_frames")
        owner.selected_frames_filter = (frozenset(n for n in names if isinstance(n, str))
                                        if isinstance(names, list) else None)
        if owner.selected_frames_filter is not None:
            owner.selected_frames_label.configure(text=f"Elements from selected frames ({len(owner.selected_frames_filter)})")
            owner.selected_frames_controls.pack(side="left", after=owner.hide_children_box, padx=(8, 0))
        column = text.get("sort_column")
        if column in dict(owner.table_headings()):
            owner.sort_column = column
        if type(text.get("sort_reverse")) is bool:
            owner.sort_reverse = text["sort_reverse"]
    finally:
        owner._defer_refresh = False
    owner.refresh_list(force=True, filters_changed=True)
    restore_selection(owner, text, text=True)
    frames = state.get("frames", {})
    if not isinstance(frames, dict) or frames.get("open") is not True:
        return
    from .visual_review import FrameReviewWindow
    from .visual_transfer import frames_for_transfer
    view = frames.get("view")
    if isinstance(view, dict) and isinstance(view.get("geometry"), str) and view.get("state") in ("normal", "zoomed"):
        owner._frame_review_view = dict(view, fullscreen=view.get("fullscreen") is True)
    browser = owner._frame_browser = FrameReviewWindow(owner)
    names = frames.get("navigation_frames", [])
    if isinstance(names, list):
        browser._navigation_frames = {f["name"]: f for f in frames_for_transfer(owner.session.document) if f["name"] in names}
        browser._navigation_frame = next(iter(browser._navigation_frames.values()), None)
    restore_variables(browser, frames, FRAME_VARIABLES)
    family = frames.get("family_filter")
    browser.family_filter = family if isinstance(family, str) else None
    browser._show_family_filter(browser.family_filter)
    element = frames.get("element_filter")
    if isinstance(element, str) and any(t["id"] == element for t in owner.session.document["tracks"]):
        browser.show_element_frames(element, include_hidden=frames.get("element_filter_include_hidden") is True)
        restore_variables(browser, frames, FRAME_VARIABLES)
    similar = frames.get("similar_names")
    if isinstance(similar, list):
        browser.similar_names = {name for name in similar if isinstance(name, str)}
        browser.similar_only.set(True)
        browser.similar_source = next((f for f in frames_for_transfer(owner.session.document)
                                      if f["name"] == frames.get("similar_source")), None)
        browser.similar_caption.configure(text=f"Restored similar frames · {len(browser.similar_names)} frames")
    browser.refresh()
    restore_selection(browser, frames)
    browser.schedule_thumbnails()
