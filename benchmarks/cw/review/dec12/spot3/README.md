# Third review of disputed marks and spaces

This is a targeted audit of disagreements with earlier CWformer **training** evidence. The earlier annotations stayed sealed through the two new independent reads. No decoder predictions, dictionaries, station lookups, language correction or held-out copies were used. The 111 questions come from 76 clips across the two HDSDR extensions. They are a deliberately selected set and cannot estimate a random error rate.

The [source-clock comparison](https://github.com/parsimo2010/CWformer/blob/master/benchmarks/field5/copy_recall.py) paired keys within 18 Hz and 70 ms at both ends. A disputed gap required adjacent matched keys with the same patterns in one continuous clip. The [cut script](https://github.com/parsimo2010/CWformer/blob/master/benchmarks/field5/gap_review.py) centered up to four seconds on each side of each midpoint. It verified the input hash before taking samples. The key, parent exclusions and candidate catalogs were locked before the reads. Each fresh-context reviewer received only anonymous mono WAVs, a request to measure the midpoint and surrounding key groups, and the blind review instructions. K and L recorded the literal adjacent patterns or the single pattern crossing the center, a confidence decision and timing evidence. Their ledgers were frozen before revealing [the correspondence](key.json).

| Observation | Questions | Decision |
| --- | ---: | --- |
| Both support the new spacing and both adjacent patterns | 57 | Keep this boundary |
| One or both uncertain | 52 | Withhold the full clip |
| Both support a different boundary | 1 | Withhold the full clip |
| Both confirm the new pulse pattern | 1 | Keep this key |

The one clear opposing gap measures 341–342 ms. Although only about five 67 ms dits, both reviewers distinguished it from 140–238 ms shorter gaps and placed it in the repeated longer group. The one pulse discrepancy is at 753.54 s near −22,995 Hz. The two dashes are followed by a 12–15 ms pulse on the element clock, supported by larger gaps either side of the complete group. Both report `--.` (G). A previous annotation ended after `--` (M). No historical reference was rewritten.

Run `python -m benchmarks.cw.review.dec12.boundary_spot` at the MorseDecode root to verify the two ledgers, literal neighbors, source catalog and evidence digests, then regenerate [the decisions](audit.json) and [the cumulative exclusions](withhold.json). The 53 disputed or uncertain gaps affect 44 distinct clips. Each clip is withheld if even one audited boundary in it fails. The first 18 exclusions are retained for a total of 62. All 76 clips overlap earlier CWformer training material on the source clock and were already skipped in the independent training extension. The full unfiltered catalog remains available for research.
