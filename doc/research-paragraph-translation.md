# Paragraph translation and interval mapping experiment

Date: 2026-10-25. Production translation behavior is unchanged.

Follow-up: [Rare sentence separators](research-sentence-separators.md) tests
replacing non-question sentence endings with uncommon and indexed markers.

## Finding

Paragraph-first translation can improve a contextual word choice, but the current
local Marian checkpoints frequently merge sentences or omit content. Mapping the
output to the original timed sentences using punctuation alone is unreliable.
A conservative fallback is practical; the experiment's candidate checks are not
enough to certify semantic alignment and must not be presented as such.

The clearest benefit was German **Bank**: sentence-oriented translation produced
“There's an old bank on the river.” Paragraph translation used the following
“Sie ist aus Holz” to produce **bench**. However, it merged all three input
sentences into one output sentence. A strict one-to-one interval mapper would
discard this genuine improvement and fall back.

The clearest failure was dialogue: German input
“Ist das ein Stern? Nein, ein Planet! Bist du sicher? Ja.” produced only
“Is that a star?” as a paragraph. English→Russian likewise returned only the first
question. These were short inputs, below the token limits, and successful model
calls ending normally. The existing EOS/output-limit check cannot detect such
omissions. Separate baseline calls retained all four utterances, although wording
quality was not perfect.

## Method and scope

- Real local inference on the installed `opus-mt-de-en`, `opus-mt-en-ru` and
  `opus-mt-en-uk` models, through the existing registered Marian adapter.
- CPU, four Torch threads, Torch 2.8.0+cu128, Transformers 4.57.6, normal adapter
  defaults: four beams, input limit 448 tokens, generation limit 256 tokens.
  No downloads, package installation or media/translation changes.
- Twelve synthetic adversarial paragraphs per language pair. German inputs are
  used for de-en and independently authored English inputs for en-ru/en-uk.
  These are not a chained de-en-ru/uk experiment.
- Two conditions: all 3–4 sentences per case, and the first two source units only.
  Total: **72 paragraph/baseline comparisons**, each using actual model inference.
- Baseline uses the actual `translation_units` and `translate_batch` path, batching
  at most four independent units. Paragraph condition concatenates the same units
  and translates them as one model input. Fixture intervals are synthetic; original
  source-segment links, speaker and start/end values survive tentative projection.
- Cases cover pronouns, ambiguous nouns, abbreviations/titles, decimals/grouping,
  quoted questions and attribution, ellipses, initials, short responses, dates,
  URLs/email/version strings, dialogue, and negation/repetition.
- No reference translations, bilingual human evaluation, BLEU/COMET scores or
  real-audio sync measurements were used. Results describe alignment risks and
  examples, **not overall model quality or documentary-wide failure rates**.

## Mapping results

“Candidate” means only that the prototype's rejection checks did not fire. It
does **not** mean correct translation, complete coverage or verified alignment.

| Pair | 3–4 sentences: candidate / fallback | 2 sentences: candidate / fallback |
| --- | --- | --- |
| de-en | 8 / 4 | 8 / 4 |
| en-ru | 4 / 8 | 1 / 11 |
| en-uk | 1 / 11 | 4 / 8 |

The size comparison is deliberately descriptive: the two-sentence condition uses
subsets of the original examples; small counts and different content prevent a
general conclusion that one paragraph size is better. It does establish that
restricting paragraphs to two sentences does not eliminate the observed failures.

The prototype uses a small, language-aware splitter for German/English/Russian/
Ukrainian. It protects common titles/abbreviations, initials, decimals, versions,
URLs and email addresses, and handles some quotation attribution. Simple splitting
after `.?!` failed the abbreviation, initial and ellipsis fixtures. The prototype
is also incomplete: Russian attribution with dashes and Ukrainian output with
spaces inside URLs/version numbers can trigger conservative false rejections.
The table therefore includes both model-output changes and splitter limitations.

Rejection checks cover source-unit/sentence-boundary disagreement, target/source
sentence-count mismatch, moved/changed numeric digit anchors and uncertain
ellipses. Numeric anchors tolerate punctuation/space grouping changes and preserve
signs. They are **not numeric equivalence validation**: decimal interpretation,
numbers written as words, unit conversions and spelled-out ordinals need more
care. Nor can these checks detect every omission, changed negation or reordered
meaning when the sentence counts happen to match. A deliberately constructed
equal-count example with negations assigned to the wrong stars passes them.

Rejected paragraphs project the complete baseline output back onto its original
intervals. Non-rejected paragraphs project by sentence order, explicitly marked
`unverified_candidate` in the research artifact. Production never consumes either
projection. The experiment translates the baseline first to allow direct A/B
comparison; a future implementation could translate it only after rejection.

## Recommendation

Treat paragraph translation as an optional experiment per backend/model rather
than the new default for these checkpoints. If implemented:

1. Build bounded paragraphs from adjacent same-speaker, same-language units,
   respecting pauses and input/output token budgets. Preserve all source links.
2. Determine source sentence spans before inference. Use source word timings
   where available; otherwise explicitly mark intra-segment timing approximate.
   ASR segments and linguistic sentences are not necessarily the same units.
3. Use language-aware sentence boundary detection on both sides. Do not split
   decimals, titles, initials, quoted attribution or abbreviations at every dot.
4. Accept a one-to-one mapping only with sufficiently conservative coverage and
   monotonic-alignment evidence. Matching counts alone is insufficient. Record
   which paragraphs are accepted and why each fallback occurred for review.
5. On doubt, discard the entire tentative paragraph and run the **existing**
   translation-unit path for that paragraph. Preserve complete text and timing;
   do not distribute arbitrary translated fragments proportionally by length.
6. Account for the extra inference cost and checkpoint/cache identity when the
   translation strategy changes. Never reuse sentence-mode results as if they
   were paragraph-mode output.

There is a simpler alternative if coarse narration timing is acceptable: retain a
merged translated paragraph as **one timed passage** spanning the source paragraph.
This keeps a correct merged translation such as the bench example without claiming
sentence-level alignment. It loses internal timing precision and still needs
coverage checks because a plausible paragraph may omit entire source sentences.

Before promoting paragraph mode, evaluate actual documentary samples with a
bilingual reviewer or a context-trained model. Context can help; concatenating
sentences alone does not ensure that a particular checkpoint uses it reliably.

## Reproduction and artifacts

From the repository root, with the existing translation dependencies and models:

```powershell
.venv/Scripts/python.exe -m experiments.paragraph_translation --output doc/paragraph-translation-results.json
.venv/Scripts/python.exe -m experiments.paragraph_translation --max-units 2 --output doc/paragraph-translation-two-sentence-results.json
.venv/Scripts/python.exe -m unittest discover -s tests -p test_paragraph_experiment.py -v
```

- [Experiment and fixtures](../experiments/paragraph_translation.py)
- [Full 3–4 sentence outputs, baselines, timings and projections](paragraph-translation-results.json)
- [Full two-sentence outputs, baselines, timings and projections](paragraph-translation-two-sentence-results.json)
- [Ten deterministic tests](../tests/test_paragraph_experiment.py), including 24
  source-fixture subcases, false sentence boundaries, merges/splits, numeric
  anchors, undetectable equal-count meaning changes, fallback and timing retention.

## Related primary sources

- [MarianMT documentation](https://huggingface.co/docs/transformers/model_doc/marian)
  describes the adapter model family and positional/input length limits; these
  architectural capabilities do not establish paragraph alignment quality.
- [Beyond Sentence-Level End-to-End Speech Translation: Context Helps](https://aclanthology.org/2021.acl-long.200/)
  finds benefits to pronouns, homophones and segmentation robustness using a
  context-aware trained system. This is supporting motivation, not validation of
  the current OPUS checkpoints or this punctuation mapper.
- [Context-Aware Machine Translation with Source Coreference Explanation](https://direct.mit.edu/tacl/article/doi/10.1162/tacl_a_00677/123652/Context-Aware-Machine-Translation-with-Source)
  discusses contextual translation windows and explicit context-aware models.
- [Discourse-Centric Evaluation of Document-level Machine Translation](https://aclweb.org/anthology/2023.acl-long.435.pdf)
  illustrates why document-level quality and source/target alignment require
  separate evaluation rather than equating sentence counts with correctness.
