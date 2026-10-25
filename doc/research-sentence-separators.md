# Rare sentence separators in local Marian paragraph translation

Date: 2026-10-25. Follow-up to the [paragraph experiment](research-paragraph-translation.md).
**Production behavior is unchanged.** The experiment is not imported by the CLI.

## Result

Replacing final periods/exclamation marks with uncommon markers substantially
improved structural interval mapping for the installed German→English model.
The same approach was less reliable for English→Russian and none of the tested
markers survived exactly across complete paragraphs in English→Ukrainian.
No single marker is dependable across these checkpoints.

Numbered markers identify boundaries more strongly than repeated symbols: we can
reject missing, duplicate or reordered IDs. Repeated symbols verify only counts.
Neither method proves that the text between markers is complete or correct.

## Method

- Same local models, CPU, four threads and default Marian settings as the earlier
  experiment: four beams, 448 input tokens and 256 generation tokens. Offline
  model loading; no downloads or package installation.
- Seven marker forms, twelve existing adversarial paragraphs, three language
  pairs: **252 combinations**. Of these, **180 actual model calls** were made.
  The other 72 combinations were rejected at tokenization because `|||` and `␞`
  contained unknown source tokens in all three installed tokenizers. They were
  not counted as inference failures.
- Replaced only final `.` or `!`, including before closing quotes. Internal dots
  in decimals, titles, initials, URLs, versions and ellipses were retained.
- Any source unit containing `?` was left entirely unchanged, including a quoted
  question followed by attribution. Question marks were never substituted.
- Included the terminal marker on the final eligible sentence as well, allowing
  missing final content/boundaries to be detected. Markers use original 1-based
  sentence positions, so question units leave gaps in numbered marker sequences.
- Checked source marker collisions, tokenization round trips, exact output marker
  count and order, nonempty mapped text, unchanged-question boundary splitting,
  unexpected trailing content, and numeric digit anchors after removing markers.
- These are synthetic edge cases, not a representative documentary corpus or a
  human-scored translation-quality evaluation. The results are descriptive for
  the exact local models/settings, not claims of universal retention probabilities.

These markers are ordinary literal model input, not newly registered tokenizer
special tokens. No weights, vocabularies or model configurations were changed.

## Main results: paragraphs without questions

Ten cases per pair contain no question marks. Each cell gives the number of
paragraphs in which **every expected marker survived exactly and in order**.
For this subset, those same paragraphs also passed the structural mapping checks.
These checks do not verify meaning, omissions or translation quality.

| Marker form | German→English | English→Russian | English→Ukrainian |
| --- | ---: | ---: | ---: |
| `¶` | 10/10 | 3/10 | 0/10 |
| `§` | 10/10 | 9/10 | 0/10 |
| `[[SENT_001]]`, `[[SENT_002]]`, … | 10/10 | 4/10 | 0/10 |
| `ZXQSEP001ZXQ`, `ZXQSEP002ZXQ`, … | 10/10 | 7/10 | 0/10 |
| `§001§`, `§002§`, … | 10/10 | 6/10 | 0/10 |
| `|||` | tokenizer rejected | tokenizer rejected | tokenizer rejected |
| `␞` | tokenizer rejected | tokenizer rejected | tokenizer rejected |

In the earlier unmarked paragraph experiment, only **7/10**, **4/10** and **1/10**
of these same non-question cases respectively passed the conservative punctuation
mapping checks. The checks differ: explicit markers avoid several ambiguities
that the punctuation mapper conservatively rejects, including internal ellipses.
This comparison shows structural benefits; it is not a translation-quality score.

## Mixed question cases

Two additional paragraphs per pair contain questions: quoted attribution and
short dialogue. Questions were preserved verbatim in the input, and markers were
added only to the other units. Here are totals including these two cases:

| Marker | de-en exact / structural | en-ru exact / structural | en-uk exact / structural |
| --- | ---: | ---: | ---: |
| `¶` | 12 / 12 | 3 / 3 | 0 / 0 |
| `§` | 12 / 12 | 9 / 9 | 0 / 0 |
| Bracketed IDs | 11 / 11 | 5 / 4 | 0 / 0 |
| ASCII IDs | 12 / 12 | 7 / 7 | 0 / 0 |
| Numbered sections | 12 / 12 | 7 / 6 | 0 / 0 |

Denominator: 12 paragraphs in every cell. “Exact” checks marker survival;
“structural” additionally requires one nonempty mapped result per source unit and
the other checks above. In Russian quoted attribution, markers can survive while
the unmarked question/attribution boundaries remain ambiguous. Such output is
rejected rather than silently assigning words to the wrong intervals.

## Observed failures and trade-offs

1. **Ukrainian rewrites separators.** `¶` and sometimes `§` became musical-note
   symbols such as `♪`, or disappeared. A source-tokenizer round trip succeeding
   did not ensure that the translation model would copy the marker.
2. **Indexed markers can be corrupted.** Russian output sometimes changed
   `[[SENT_001]]` into `[[SENT_001]`; Ukrainian inserted spaces or translated the
   `SENT` letters into Cyrillic. This experiment deliberately requires exact
   identity rather than accepting increasingly ambiguous fuzzy matches.
3. **Extra markers and omissions still occur.** For Russian short responses,
   `Yes§ No§ Perhaps§ We do not know yet§` produced extra section signs and lost
   “No.” The strict count check rejected it. Mixed dialogue also sometimes
   collapsed to only the first question, as in the previous experiment.
4. **Preserved boundaries do not guarantee better wording.** The unmarked German
   paragraph with “Bank” and “Sie ist aus Holz” previously produced the correct
   English “bench,” albeit merged into one sentence. Marker variants such as `§`
   preserved three boundaries but returned the incorrect “bank.” So this approach
   can lose a contextual improvement while making the output easier to map.
5. **Plausible nonempty text can still be wrong.** A deterministic test shows that
   retained markers with negation assigned to the wrong stars pass structural
   checks. No result is labeled semantically verified.

## Recommendation

This is a promising optional experiment for German→English. Prefer an indexed
form to validate identity and order, collision-check the source, and reject any
missing/altered/duplicated marker or empty interval. Restore original final `.`/`!`
only after stripping verified markers; retain question handling separately.
Keep the current translation-unit fallback for any rejected paragraph.

For Russian, plain `§` was the strongest retention candidate here, but 9/10 is
not a guarantee, it cannot detect reordered sentences, and numbered variants were
less reliable. For Ukrainian, none of these exact marker schemes is supported by
the results. Do not select one universal separator or enable this in production
on the strength of this small suite. Translation quality still needs review.

## Reproduction and artifacts

```powershell
.venv/Scripts/python.exe -m experiments.separator_translation --markers pilcrow section pipes record_symbol bracket_ids ascii_ids --output doc/separator-translation-results.json
.venv/Scripts/python.exe -m experiments.separator_translation --markers section_ids --output doc/separator-translation-numbered-section-results.json
.venv/Scripts/python.exe -m unittest discover -s tests -p test_separator_experiment.py -v
```

- [Experiment implementation](../experiments/separator_translation.py)
- [Full primary results, input/output strings, tokenizer probes and summaries](separator-translation-results.json)
- [Full numbered-section results](separator-translation-numbered-section-results.json)
- [Thirteen deterministic tests](../tests/test_separator_experiment.py)

The model runner writes only the explicitly selected research JSON. It never
edits movie JSON/SRT, pronunciation maps, model files or application configuration.
