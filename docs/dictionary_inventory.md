# Dictionary language inventory

Checked against the configured faster-whisper model's 100 transcription language
codes and every configured synthesis language on 2026-10-20. This inventory uses
the [LibreOffice dictionaries repository](https://github.com/LibreOffice/dictionaries/tree/31bc2a1104a1cd175f900902f994c76dea35c763)
at revision `31bc2a1104a1cd175f900902f994c76dea35c763`. Availability means a matching .aff/.dic
pair exists, not that OCR accuracy or every Hunspell directive has been validated.

## Configured and smoke-tested

Configuration includes `de`, `en`, `en-us`, `en-gb`, `fr`, `es`, `it`,
`ru`, `uk`, `pt`, `pt-br` and `hi`. This covers every currently configured
synthesis language, plus German and Portuguese from Portugal. English `en` uses
US spelling; regional codes have explicit entries with no implicit language fallback.
File manifests include upstream README/license material and pinned HTTPS URLs.
Dictionaries are downloaded only when needed and authorized through normal setup.

Actual lookup smoke checks returned 100% for these small samples:

| Code | Sample |
|---|---|
| de | Tischbeinkorrektur; Arbeitszimmer; Sonnenlicht; Tischen |
| en / en-us | The color is blue. |
| en-gb | The colour is blue. |
| fr | La maison est grande. |
| es | La casa es grande. |
| it | La casa è grande. |
| ru | Солнце светит. |
| uk | Сонце світить. |
| pt / pt-br | A casa grande. |
| hi | घर पानी |

These are compatibility checks, not a language quality benchmark. Scientific
terms, names, abbreviations and inflection gaps can still produce review flags.
Licenses differ between dictionaries; consult the downloaded upstream documents.

## Additional transcription languages

53 of the 100 configured transcription language codes have pairs in this snapshot.
Only the configured subset above is enabled. To enable another candidate, add a
`dictionary-review.dictionaries.<code>` entry following the existing manifest
structure, including its upstream README/license files, then validate configuration
and test common words, inflections, compounds and expected OCR errors.

| Transcription code | Upstream dictionary stem (both .aff and .dic) | Status |
|---|---|---|
| `af` | [`af_ZA/af_ZA`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/af_ZA/af_ZA.aff) | Candidate; not enabled or tested |
| `ar` | [`ar/ar`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/ar/ar.aff) | Candidate; not enabled or tested |
| `be` | [`be_BY/be-official`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/be_BY/be-official.aff) | Candidate; not enabled or tested |
| `bg` | [`bg_BG/bg_BG`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/bg_BG/bg_BG.aff) | Candidate; not enabled or tested |
| `bn` | [`bn_BD/bn_BD`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/bn_BD/bn_BD.aff) | Candidate; not enabled or tested |
| `bo` | [`bo/bo`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/bo/bo.aff) | Candidate; not enabled or tested |
| `br` | [`br_FR/br_FR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/br_FR/br_FR.aff) | Candidate; not enabled or tested |
| `bs` | [`bs_BA/bs_BA`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/bs_BA/bs_BA.aff) | Candidate; not enabled or tested |
| `ca` | [`ca/dictionaries/ca`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/ca/dictionaries/ca.aff) | Candidate; not enabled or tested |
| `cs` | [`cs_CZ/cs_CZ`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/cs_CZ/cs_CZ.aff) | Candidate; not enabled or tested |
| `da` | [`da_DK/da_DK`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/da_DK/da_DK.aff) | Candidate; not enabled or tested |
| `de` | [`de/de_DE_frami`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/de/de_DE_frami.aff) | Configured; smoke-tested |
| `el` | [`el_GR/el_GR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/el_GR/el_GR.aff) | Candidate; not enabled or tested |
| `en` | [`en/en_US`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/en/en_US.aff) | Configured; smoke-tested |
| `es` | [`es/es_ES`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/es/es_ES.aff) | Configured; smoke-tested |
| `et` | [`et_EE/et_EE`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/et_EE/et_EE.aff) | Candidate; not enabled or tested |
| `fa` | [`fa_IR/fa-IR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/fa_IR/fa-IR.aff) | Candidate; not enabled or tested |
| `fr` | [`fr_FR/fr`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/fr_FR/fr.aff) | Configured; smoke-tested |
| `gl` | [`gl/gl_ES`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/gl/gl_ES.aff) | Candidate; not enabled or tested |
| `gu` | [`gu_IN/gu_IN`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/gu_IN/gu_IN.aff) | Candidate; not enabled or tested |
| `he` | [`he_IL/he_IL`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/he_IL/he_IL.aff) | Candidate; not enabled or tested |
| `hi` | [`hi_IN/hi_IN`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/hi_IN/hi_IN.aff) | Configured; smoke-tested |
| `hr` | [`hr_HR/hr_HR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/hr_HR/hr_HR.aff) | Candidate; not enabled or tested |
| `hu` | [`hu_HU/hu_HU`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/hu_HU/hu_HU.aff) | Candidate; not enabled or tested |
| `id` | [`id/id_ID`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/id/id_ID.aff) | Candidate; not enabled or tested |
| `is` | [`is/is`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/is/is.aff) | Candidate; not enabled or tested |
| `it` | [`it_IT/it_IT`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/it_IT/it_IT.aff) | Configured; smoke-tested |
| `ko` | [`ko_KR/ko_KR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/ko_KR/ko_KR.aff) | Candidate; not enabled or tested |
| `lo` | [`lo_LA/lo_LA`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/lo_LA/lo_LA.aff) | Candidate; not enabled or tested |
| `lt` | [`lt_LT/lt`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/lt_LT/lt.aff) | Candidate; not enabled or tested |
| `lv` | [`lv_LV/lv_LV`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/lv_LV/lv_LV.aff) | Candidate; not enabled or tested |
| `mn` | [`mn_MN/mn_MN`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/mn_MN/mn_MN.aff) | Candidate; not enabled or tested |
| `ne` | [`ne_NP/ne_NP`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/ne_NP/ne_NP.aff) | Candidate; not enabled or tested |
| `nl` | [`nl_NL/nl_NL`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/nl_NL/nl_NL.aff) | Candidate; not enabled or tested |
| `nn` | [`no/nn_NO`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/no/nn_NO.aff) | Candidate; not enabled or tested |
| `no` | [`no/nb_NO`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/no/nb_NO.aff) | Candidate; not enabled or tested |
| `oc` | [`oc_FR/oc_FR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/oc_FR/oc_FR.aff) | Candidate; not enabled or tested |
| `pl` | [`pl_PL/pl_PL`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/pl_PL/pl_PL.aff) | Candidate; not enabled or tested |
| `pt` | [`pt_PT/pt_PT`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/pt_PT/pt_PT.aff) | Configured; smoke-tested |
| `ro` | [`ro/ro_RO`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/ro/ro_RO.aff) | Candidate; not enabled or tested |
| `ru` | [`ru_RU/ru_RU`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/ru_RU/ru_RU.aff) | Configured; smoke-tested |
| `si` | [`si_LK/si_LK`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/si_LK/si_LK.aff) | Candidate; not enabled or tested |
| `sk` | [`sk_SK/sk_SK`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/sk_SK/sk_SK.aff) | Candidate; not enabled or tested |
| `sl` | [`sl_SI/sl_SI`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/sl_SI/sl_SI.aff) | Candidate; not enabled or tested |
| `sq` | [`sq_AL/sq_AL`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/sq_AL/sq_AL.aff) | Candidate; not enabled or tested |
| `sr` | [`sr/sr`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/sr/sr.aff) | Candidate; not enabled or tested |
| `sv` | [`sv_SE/sv_SE`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/sv_SE/sv_SE.aff) | Candidate; not enabled or tested |
| `sw` | [`sw_TZ/sw_TZ`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/sw_TZ/sw_TZ.aff) | Candidate; not enabled or tested |
| `te` | [`te_IN/te_IN`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/te_IN/te_IN.aff) | Candidate; not enabled or tested |
| `th` | [`th_TH/th_TH`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/th_TH/th_TH.aff) | Candidate; not enabled or tested |
| `tr` | [`tr_TR/tr_TR`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/tr_TR/tr_TR.aff) | Candidate; not enabled or tested |
| `uk` | [`uk_UA/uk_UA`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/uk_UA/uk_UA.aff) | Configured; smoke-tested |
| `vi` | [`vi/vi_VN`](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/vi/vi_VN.aff) | Candidate; not enabled or tested |

For languages such as Tibetan, Lao and Thai, dictionary availability alone is
insufficient: the current whitespace/punctuation tokenizer needs language-specific assessment
before enabling coverage. Hungarian and other complex dictionaries also need
directive-compatibility checks against Spylls. Do not promise uniform accuracy
from a file-format match.

## No pair found in this snapshot

`am, as, az, ba, cy, eu, fi, fo, ha, haw, ht, hy, ja, jw, ka, kk, km, kn, la, lb,
ln, mg, mi, mk, ml, mr, ms, mt, my, pa, ps, sa, sd, sn, so, su, ta, tg, tk, tl, tt,
ur, uz, yi, yo, zh, yue`.

This is a bounded repository search, not a claim that dictionaries do not exist
elsewhere. These codes remain explicitly unassessed in the current application.

## Chinese

No Chinese Hunspell pair was found in that snapshot. Two relevant primary sources:

- [Jieba](https://github.com/fxsjy/jieba) provides Chinese segmentation and word-frequency
  dictionaries, including a larger dictionary intended to improve Traditional Chinese.
- [CC-CEDICT](https://cc-cedict.org/editor/editor.php?handler=Download) provides a
  Chinese-English lexicon under CC BY-SA 4.0; its maintained release download is
  linked from the project.

A Chinese adapter needs a tokenizer as well as a lexicon. Splitting on spaces
would treat a whole Chinese sentence as one unknown word. Conversely, counting
every familiar character as a recognized word would conceal OCR errors. A future
adapter should use consistent word segmentation, retain unknown spans and evaluate
coverage against representative OCR, including Simplified/Traditional text and
proper names. Jieba's optional unknown-word inference must not itself be treated
as proof of dictionary membership. No Chinese package or metric was enabled here.
