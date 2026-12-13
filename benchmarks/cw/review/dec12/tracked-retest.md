# Rejecting doubtful gaps in the retuned reads

The two frozen methods and their two replays produced byte-identical results on [2,718 independent controls](tracked-methods.json). Their [first test](tracked-check.json) failed the acceptance criteria. The matched [original versions](tracked-untracked.json) and retuned versions were scored only after all four attempts were sealed. In this table an attempt counts when the measured key and its individual pulses match the emitted ground truth, including low-confidence observations. Both columns require that match in both readers on the same transmission.

| Condition | Sent | Both before tuning | Both after tuning | Verified / retained after veto |
| --- | ---: | ---: | ---: | ---: |
| All | 138,813 | 8,337 | 28,225 | 11,519 / 11,544 |
| −8 dB | 19,798 | 23 | 121 | 0 / 0 |
| −5 dB | 19,833 | 139 | 533 | 0 / 0 |
| −2 dB | 19,909 | 385 | 1,435 | 64 / 66 |
| +1 dB | 19,846 | 1,023 | 2,888 | 302 / 307 |
| 5 WPM | 2,088 | 125 | 468 | 200 / 201 |
| 9 WPM | 3,742 | 348 | 1,192 | 537 / 541 |
| 55 to 80 WPM | 85,607 | 3,616 | 12,901 | 5,604 / 5,615 |
| Erratic | 19,862 | 512 | 1,594 | 26 / 27 |
| Bug | 19,944 | 731 | 2,313 | 272 / 272 |

The retained groups had six wrong spaces among 10,061 gaps. A 16 WPM signal at +1 dB contained a missing key between two supported groups of marks. Both copies mistook the nine-unit pause for a word boundary. At or below 1 dB, only 366 of the 373 retained keys were verified (98.12%). The failure is preserved. No field label is eligible from this rule.

Check a stricter, fixed rule on **four new cycles** of the same control design, starting at 1345907. Keep both methods and the two fitted veto models unchanged. Require the strictest thresholds in the original development sweep, 0.992 for mark evidence and 0.990 for internal spaces. As in [the earlier gap experiment](quiet-retest.md), interrupt the proposed run at any word space or silence reaching 4.6 local dots. Never fill the intervening symbol. Keep [the original precision, gap, weak, negative and practical benefit criteria](tracked-study.md). Require at least one retained weak key. Freeze all 5,436 independent copies per method before consulting any truth. The resulting check is specific to this revised rule. Preserve every attempt, probability, count and negative. If unsuccessful, keep it out of the field survey.
