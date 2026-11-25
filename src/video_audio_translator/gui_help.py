"""Use-case explanations for the launcher's command information buttons."""


COMMAND_TITLES = {
    "dictionary": "Manage translation dictionaries and prevent speech synthesis problems with names and numbers.",
    "assess-translation": "Assess translation meaning and terminology with an LLM",
    "review-translation": "Review translated speech and model suggestions",
    "mirror-config": "Mirror settings between JSON files",
    "run": "Create a translated video or audio file",
    "transcribe": "Transcribe spoken audio to text and subtitles",
    "diarize": "Identify speakers within a recording",
    "review-transcript": "Review a transcript for suspicious passages",
    "sync-srt-to-json": "Synchronize curated subtitles/texts from SRT to JSON file",
    "translate": "Translate a transcript into another language",
    "prepare-speech": "Prepare curated pronunciations for speech synthesis",
    "synthesize": "Generate spoken narration from a transcript",
    "translate-video-text": "Recognize and translate text shown in a video",
    "group-similar-frames": "Regroup similar video frames",
    "review-video-text": "Review and correct text shown in video frames",
    "mux": "Assemble a video with translated narration",
    "validate-config": "Validate application configuration",
    "list-audio-tracks": "List the audio tracks in a media file",
    "check-gpu": "Check GPU availability and CUDA setup",
}


COMMAND_HELP = {
    'correct-visual-text': (
        'Assess and correct source OCR in an existing visual JSON using a correction backend. '
        'Choose documentary context in backend options, or explicitly set context=none. '
        'Corrections appear in the editable source text; original OCR and timing are retained. '
        'Likely junk is rejected without requesting review; corrected text is flagged for review. Existing translations are retained '
        'with an outdated notice after source changes. Output can update Input after overwrite '
        'approval or write a separate JSON. This runs correction only; it does not rerun OCR or translation.'
    ),
    "dictionary": ("Manage translation dictionaries and cleanup rules, and prevent speech synthesis problems. Find Latin names and numbers in translated Russian/Ukrainian speech text, review pronunciation "
                              "and transliteration, and prepare the movie language config before synthesis. Its sentence "
                              "editor supports contextual checking; use review-translation for LLM quality findings and term approvals."),
    "assess-translation": ("Compare source and translated speech or visual JSON. Source JSON is optional when source text/history "
                           "is embedded. Batches are sent to the selected LLM adapter. Save corrected full-phrase suggestions and "
                           "movie terminology; automatic terms remain usable until reviewed. Omit good hides good annotations, "
                           "preserving the actual transcript. Use review-translation afterward for speech."),
    "review-translation": ("Open translated speech JSON and filter model findings by quality or review status. "
                           "Edit each timed phrase, use a full correction, or keep the original. Approve/edit/reject term "
                           "suggestions independently. Save publishes JSON, optional SRT and approved movie terminology, "
                           "with backups and protection against external edits. No inference is needed."),
    "mirror-config": ("Copy matching configuration settings from Input into an existing Output JSON. "
                      "Use config.json as Output to make the settings defaults for later commands, or another "
                      "visual JSON to share review and merging settings. Text, translations and frame contents are preserved."),
    "run": (
        "Use this to create a translated version of an original video/audio file in one workflow. "
        "The wizard guides you through transcription, translation, pronunciation preparation, speech synthesis, "
        "optional video-text translation and final video assembly.\n\n"
        "Skip completed steps to reuse saved files. Audio-only inputs and speech previews omit video assembly. "
        "The replacement narration contains speech only; it does not recreate the original music or ambience."
    ),
    "transcribe": (
        "Use this first to turn spoken audio into source-language text. Input: a video/audio file. "
        "Outputs: a timed JSON transcript and matching SRT subtitles. This step does not translate speech.\n\n"
        "Load the SRT alongside the original video in VLC to check recognition. Use review-transcript to find "
        "suspicious passages. If you correct the normal SRT, import those edits with sync-srt-to-json before translating."
    ),
    "diarize": (
        "Use this for interviews or other recordings with several speakers when an existing source transcript "
        "needs speaker numbers. It analyzes the original media referenced by the JSON, or your selected media file.\n\n"
        "Speaker numbers let synthesis assign different voices. They distinguish people within this recording, "
        "not real-world personal identities. Ordinary single-narrator material usually does not need this step. "
        "Speaker detection can also be enabled during transcription."
    ),
    "review-transcript": (
        "Use this after transcription and before translation/synthesis to find passages worth checking against "
        "the recording: repeated or very similar text, and words or segments with zero-duration timings.\n\n"
        "Input: a saved transcript JSON. Output: an annotated SRT-style report in the CLI output window, or a "
        "report file if Output is selected. Entries show timestamps, reasons and available evidence. They can "
        "include removals saved during transcription and new suggestions found during this check.\n\n"
        "This command never changes the input JSON or applies proposed removals. A flag means listen and verify; "
        "it does not prove the text is wrong. This is a report, not an editing window. "
        "To correct mistakes, edit the normal generated SRT and use sync-srt-to-json. Do not import this annotated "
        "review report. Older compact transcripts may lack word details needed for some checks."
    ),
    "sync-srt-to-json": (
        "Use this after correcting the normal generated SRT in a text/subtitle editor. Translation and synthesis "
        "read JSON, so subtitle edits must be imported before those steps can use your corrections.\n\n"
        "Select the edited SRT and its original transcript JSON; by default the JSON is the SRT's .json sibling. "
        "Text/timing changes, including inserted/deleted cues, are imported. By default the JSON is updated in "
        "place; choose Output to save a separate JSON. The input SRT is also normalized for numbering and timestamp formatting.\n\n"
        "Untouched complete segments retain their metadata. Changed passages lose obsolete word timings and "
        "recognition scores. Check speaker/language assignments around edits. This does not rerun recognition, "
        "translation or audio generation; rerun later stages to refresh their outputs. "
        "Use ordinary subtitles, not the annotated report from review-transcript."
    ),
    "translate": (
        "Use this after checking the source transcript to translate its text into your explicitly chosen target "
        "language. Input: source transcript JSON. Outputs: target-language JSON and SRT. The original transcription "
        "is retained inside the translated JSON for reference.\n\n"
        "This produces text, not spoken audio. Check the translation, optionally prepare pronunciations with "
        "prepare-speech, then use synthesize."
    ),
    "prepare-speech": (
        "Use this when names, places, abbreviations or phrases need special pronunciations while subtitles "
        "should keep their normal spelling. This step is optional.\n\n"
        "Select a timed transcript/translation JSON and an approved pronunciation-map JSON for its synthesis "
        "language. Whole-word/phrase replacements are saved as synthesis_text inside that same transcript JSON, "
        "together with preparation metadata. The original displayed text, timings and SRT stay unchanged.\n\n"
        "This generates no audio, loads no speech model and downloads nothing. The map must contain your "
        "accepted pronunciations; the command does not invent them. Run synthesize on the same JSON afterwards; "
        "it reads the saved synthesis_text. In the complete pipeline, selecting a pronunciation map enables "
        "this step between translation and synthesis automatically. Without pronunciation corrections, omit it."
    ),
    "synthesize": (
        "Use this to turn checked transcript/translation JSON into spoken narration. Choose a supported speech "
        "model and voices. Saved synthesis_text from prepare-speech is used when present.\n\n"
        "Outputs: M4A narration, a JSON timing report and reusable passage clips. Aligned timing follows source "
        "pauses and shifts speech to avoid overlap; sequential timing joins speech without source positioning. "
        "Set a segment limit to preview a short part first. The audio contains narration only. "
        "Use mux afterwards to place completed narration into the video."
    ),
    "translate-video-text": (
        "Use this for written text inside a video: signs, captions or title cards. It is separate from translating "
        "spoken narration. It samples frames, recognizes text with OCR, translates it and can render translated overlays.\n\n"
        "Intermediate visual JSON and crop images support review. Stop after extraction or translation, inspect "
        "the result with review-video-text, then resume rendering. Select saved visual JSON as Input to skip OCR "
        "automatically; rendering uses its recorded video path. Input suggestions include videos and visual JSON files. "
        "Stage/skip settings determine which operations run."
    ),
    "group-similar-frames": (
        '"translate-video-text" groups consecutive frames to parent-child families/groups based on specific settings. '
        'If you aren\'t happy with the result, you can run "group-similar-frames" to regroup according to the new parameters. '
        'This starts from JSON and avoids the computationally expensive OCR process.\n\n'
        "Adjust grouping, lookahead or geometry thresholds without rerunning OCR, translation or rendering. "
        "Output defaults to updating the input JSON after overwrite approval. Open review-video-text afterwards "
        "to work with the regrouped frames."
    ),
    "harmonize-video-text": (
        "Stabilize repeated text across sampled video frames without running OCR again. "
        "Position and text thresholds match regions across bounded gaps; changed numbers and reviewed elements are protected. "
        "Writes a separate visual JSON with stable boxes, spanning elements and explicit suppression lists, then rebuilds frame families. "
        "The review GUI's Recalculate harmonization button rebuilds automatic groups with adjustable thresholds in the background, "
        "preserves manual/reviewed groups, and offers a JSON proposal before an undoable Apply."
    ),
    "review-video-text": (
        "Use this after extracting/translating written video text to visually check OCR and translated wording. "
        "It opens the existing video-text review GUI with frame/context images and editing controls.\n\n"
        "Choose visual-text JSON, then accept, edit, reject or exclude text and review related frames there. "
        "This edits text inside the picture; review-transcript instead reports issues in recognized narration. "
        "After saving, rerun the appropriate rendering stage to put the corrections into the video."
    ),
    "mux": (
        '"mux" is short for multiplexing: combining video and audio tracks in one media file.\n\n'
        "Use this when translated narration is ready and you want to assemble the final video. Select the original "
        "video and synthesized M4A. It replaces the selected audio track and preserves other original audio tracks.\n\n"
        "You can also select prepared translated visual JSON to render its text during assembly. "
        "This does not transcribe, translate or generate speech. If you started from an audio file "
        '(rather than video), the M4A created in the "synthesize" step is already the final result '
        "and mux is unnecessary."
    ),
    "validate-config": (
        "Use this after changing configuration or when investigating a setup/routing error. It checks backend "
        "registrations, model declarations, language support, voices, argument defaults and other settings.\n\n"
        "Results appear in the CLI output window. It downloads nothing, installs no packages and runs no inference. "
        "A valid configuration does not prove that model files are downloaded, CUDA works or output quality is correct."
    ),
    "list-audio-tracks": (
        "Use this before processing media with several audio tracks, such as different languages or commentary. "
        "It lists track numbers, language tags and codecs to help choose the desired audio stream.\n\n"
        "Stream numbers are zero-based. Supply the chosen number in transcription/pipeline or assembly settings. "
        "Listing tracks does not modify the media or run recognition."
    ),
    "check-gpu": (
        "Use this to diagnose transcription CUDA setup before loading model weights. It checks devices, "
        "supported compute types and native runtime-library loading for the selected GPU index.\n\n"
        "It does not transcribe media or test translation/speech quality. Without a compatible NVIDIA CUDA GPU, "
        "select CPU explicitly in processing commands."
    ),
}
