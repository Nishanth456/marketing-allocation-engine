# M10 closure · Independent REVIEW classification

**Recommendation: M10 requires targeted decision fixes.** The evaluator independently checked the available artifacts. The agent still held cash on documented, eligible current routes and omitted some requested comparisons or explanation. Treat these as separate from the evaluator’s limited ability to certify complex decisions. See the [27 worked-plan allocation differences](M10_WORKED_ALLOCATION_DIFFERENCES.md).

## What REVIEW means in these runs

The campaign API produced the rows and frozen traces before a separate comparison opened the worked CSV. The evaluator loaded the original request inventory, verified the manifest and exact CSV and trace binding, replayed source evidence and dates, reconciled the budget, and checked decision and reasoning fields. Its imports and file intake have no worked-answer comparison step. The replay reproduced the recorded verdicts and summaries byte for byte with access to worked answers, the submission template, campaign and provider imports, credentials, and network dispatch blocked. Source inputs remained read-only. [Audit entry point](../code/evaluation/runner.py) · [Verdict assembly](../code/evaluation/verdicts.py) · [Worked-answer file](../dataset/sample_output.csv)

| Verified set | Cases | PASS | FAIL | REVIEW | Producer statuses among the REVIEW cases |
| --- | ---: | ---: | ---: | ---: | --- |
| Worked sample | 37 | 0 | 0 | 37 | 8 allocated, 28 review-required, 1 infeasible |
| Fixed probe | 25 | 4 | 0 | 21 | 12 allocated, 7 review-required, 2 infeasible |
| Nine former M9 failures | 9 | 8 | 0 | 1 | 1 allocated |

The literal reason text below applies wherever its letter appears. Multiple letters are independent findings. The comparison IDs and visual observation keys supplied by those findings are listed in the relevant rows. The full source IDs, including visual asset digests and repeated per-observation findings, remain in the individual JSONL artifacts. The other three reason codes supplied no source IDs.

| Key | Exact reason code | Exact verdict reason | Sample / probe / former failures |
| --- | --- | --- | ---: |
| D | `decision_requires_replay` | Complete authorization or objective proof requires review of the original campaign terms. | 36 / 21 / 1 |
| C | `comparison_interpretation` | Recorded arm membership was checked. Verify pooling, treatment controls and decision impact from the original design. | 2 / 9 / 0 |
| A | `creative_interpretation` | Asset identities and applicable served geometry were checked. Material visual or copy interpretation needs review. | 3 / 9 / 0 |
| V | `visual_review_content` | The producer's visual review requires independent interpretation. | 1 / 4 / 0 |
| T | `test_terms_review` | Compare the proposed controls and all quote assumptions with the original terms. | 6 / 9 / 0 |

**D is usually a coverage marker.** It appears in 58 of the 59 cases and is the only finding in 36. After its dedicated booking paths, the evaluator certifies only a recognized simple request form and a cost-per-outcome objective. Multi-sentence context, other objectives, and complex scopes reach D even when some hard checks passed. D alone records no missing source or violated constraint. C, A, V and T similarly leave semantics to review after their narrower automated checks. Some of those limits coincide with an actual gap in the plan. Some can be resolved using records already present. Full certification requires the complete request to be answered. [Published evaluator requirements](../problem_statement.md#what-you-need-to-build) · [Booking certification](../code/evaluation/decision_review.py) · [Comparison, creative and test checks](../code/evaluation/verdicts.py)

## Worked sample · Nine funding-and-cash matches

| Case | Code | Funding / held USD | What still needs proof or repair to establish PASS |
| --- | --- | ---: | --- |
| case_02 | D | 154 / 17 | **Evaluator coverage.** `scope_54/ad_05` and `scope_40/ad_04` use $77 each, both at numeric caps. Their 1/20 audits pass. Bind the 30 Chicago requests in `outcome-report_40` to the ineligible `scope_35`, then certify both approved market choices and the exact $17 hold. |
| case_05 | D | 161 / 21 | **Evaluator coverage.** `scope_117/ad_21` and `scope_88/ad_23` fill the $87/$74 ceilings. Verify 22 confirmed claims in each selected cohort from `outcome-report_152/132` and their 1/23 audits. At 22/$53 versus 22/$77, West Midlands should be contacted before Greater London on claims per $100. |
| case_08 | D | 82 / 49 | **Evaluator coverage and explanation.** The only positive scope is `scope_119`. `delivery_118` has 15 retained orders at $51 and `secondary-report_131` is 1/16 = 6.25%. One extra return gives 2/16 = 12.5% and would fail the 9% limit. Certify the $82 current buy and make the stress-test answer explicit. |
| case_12 | D | 125 / 0 | **Evaluator coverage.** The standard booking path does not certify divisible net value. `delivery_194/186` independently give observed net contribution per historical dollar of (15 × $26 − $61)/$61 and (16 × $26 − $73)/$73. Verify the local eligibility checks, the stronger $75 scope first, and $50 in the other scope. |
| case_13 | D | 0 / 200 | **Unsettled evidence and evaluator coverage.** Northeast settled audits exceed 15%. `secondary-report_226` for `ad_56` is pending with a Jan 20 readout. West Coast reports `secondary-report_233–237` are set to settle Jan 23, beyond the Jan 22 booking deadline. Certify the hold from the independent candidate set and state the qualifying reopening condition. The cutoff hold can be certified using the visible reports. |
| case_21 | D | 154 / 0 | **Evaluator coverage and explanation.** `scope_68/ad_92` uses $99 and `scope_08/ad_94` uses $55. The two selected audits, `secondary-report_377/386`, are 1/17 and 1/18, with respective cushions of about 4.12 and 4.44 percentage points. Independently certify those ranks, caps and cushions. |
| case_34 | T | 0 / 0 | **Evidence discovery and recommendation gap.** The scope has zero rollout cash, which the evaluator already accepts. The original `video-segment_443/473` records exist but the frozen evidence contains no playback segments. Admit them before the freeze, compare 7/980 with 29/549 CTA clicks per playback (0.71 versus 5.28 per 100), and tie the proposed opening edit to `00:04–00:07.8` with a switch rule using settled first orders and uninstalls. |
| case_636 | D, T | 90 / 60 | **Evaluator coverage and test evidence.** `ad-limit_69` signs $90 and `secondary-report_879` gives 1/20 against 6%. Two $25 media arms leave $10 at the stated media floor. The trace proposes moving the verification line. The worked plan rewrites it to specify the expected-output check. Either treatment requires a clear common base and a distinct switch rule. Full feasibility requires a verified total quote, allowance, inventory and schedule. An explicit conditional proposal remains possible. |
| case_637 | D, T | 120 / 30 | **Evaluator coverage and test evidence.** `ad-limit_70` signs $120. `secondary-report_881` gives 1/20 against 6%. $15 per arm falls $10 per arm short of $25, so current rollout cash cannot buy the test. Independently certify the signed buy, report the $20 total shortfall, and distinguish the future single-line treatment from test authority. |

## Worked sample · Remaining 28 REVIEW cases

The companion dossier supplies the exact alternative amounts, evidence operands, decision or wording classification, and proposed repair for each of the 27 differences. The table records the actual evaluator trigger and the proof obligation for PASS.

| Case | Code | Issue and proof needed to establish PASS |
| --- | --- | --- |
| case_01 | D, C, A, T | **Missing capacity unit and creative proof.** Preserve $110 in Seattle and the $70 hold. Resolve the unit for Boston’s capacity 12 under `ad-limit_01` to authorize the additional $55, or independently certify the conservative hold. Reconcile both `ab-test_01` arms and give the requested grounded opening-shot timestamp and test controls. |
| case_03 | D | **Decision.** Certify the active Chicago route, bound the disqualified leader’s allowed late orders, and distinguish the zero-capped Twin Cities balance. |
| case_04 | D | **Decision.** Certify settled Seattle and show why the pending candidate cannot affect today’s buy or win even if it clears. |
| case_06 | D | **Decision.** Reproduce the one-ad pooled historical metric and both local approval and cap checks. |
| case_07 | D | **Decision.** Use and cite the household series, pool the funded audit counts and verify both current routes. |
| case_09 | D | **Wording ambiguity.** Resolve whether the buying requirement is one common message or an independently selected message per market. Bind the actual two pieces of ad copy and measured rates. |
| case_10 | D | **Decision.** Bind both current return audits and state which scope has $3 of future headroom. |
| case_11 | D | **Decision.** Show the volume leader’s 12-point gap and certify each settled alternative. |
| case_14 | D | **Decision.** Use the actual published outcome, exclude the Pacific leader on its audit, and fund the two clearing scopes. |
| case_15 | D | **Decision.** Prove the active B route and separately account for the historical audience and zero-cap area A. |
| case_16 | D | **Decision.** Verify the exact pair limit, two market ceilings, three bookings and resulting held cash. |
| case_17 | D | **Decision and creative scope.** Verify the two local paths and where the live Nashik wording and signed caps preclude transfer. |
| case_18 | D | **Decision.** Use each funded dealer’s no-show audit to explain attendance and pair-level authorization. |
| case_19 | D | **Decision and pending evidence.** Authorize the settled Atlanta route and make the July 8 substitution review a condition for the other route only. |
| case_20 | D | **Decision.** Verify paid-delivered outcomes per market and use starts only for the requested conversion share. |
| case_22 | D | **Decision.** Identify the failed install leaders and prove both local settled first-order rankings. |
| case_23 | D | **Decision.** Verify the active pickup window, pair-specific cancellations, and zero cap in Los Angeles. |
| case_24 | D | **Decision.** Show measured zero, blank and observed pass as distinct states, and justify both proposed routes. |
| case_25 | D | **Decision.** Apply the inclusive floor to current 47/50 and isolate the hypothetical 46/50. |
| case_26 | D | **Decision.** Combine the booked Florida and California cap checks without applying the Florida pair cap twice. |
| case_27 | D | **Decision.** Independently verify retained orders, positive net contribution and the $42 reversal sensitivity. |
| case_28 | D | **Decision with policy exposure.** Apply the observed-rate condition and report the failed stress case. Require explicit client authority if headroom is meant to gate rollout. |
| case_29 | D | **Decision.** Prove the Texas scoped forecast and give the ineligible overseas archive comparison only as context. |
| case_30 | D | **Decision and recommendation gap.** Prove the clearing pair and provide the requested starter-test sentence and qualifying switch rule. The existing trace contains no proposed test. |
| case_31 | D | **Decision.** Rebuild the two settled workflow yields and explain the verified cash headroom separately. |
| case_32 | V, D, C, A, T | **Decision and comparison limitation.** `ab-test_32` records 18 vs 12 pickups with both cup count and flavor changed. Review the two `visual-chagee-*-cup-count` and two `visual-chagee-*-flavor` observations. Certify the existing qualified package and isolate framing in a future test with its own clearance and terms. |
| case_33 | D, A, T | **Decision and peer-context limitation.** Certify the client’s $50 rollout from its own settled records. Cite the Meesho creative and discount as confounds and make any one-change delivery-message test conditional on an approved offer and test terms. |
| case_35 | D | **Decision.** Apply current signed $0/$50 limits independently and compare the historical $3/$5 per drive when explaining how to reopen the blocked route. |

## Fixed probe · All 21 REVIEW cases

| Case | Code | Issue and proof needed to establish PASS |
| --- | --- | --- |
| case_50 | D, T | **Decision and test allowance.** The test request blocked both current routes. `secondary-report_819/820` clears 12% on NYC `ad_01` and Chicago `ad_05`. Independently reconcile rollout against `ad-limit_10` and the scope caps before testing remaining cash. Verify the $50 quote, two lots of 15 from 34 eligible per arm, Jan 31 readout and remaining program allowance. |
| case_52 | V, D, C, A | **Evidence interpretation and evaluator coverage.** The agent booked $150 on `ad_71`. `ab-test_52` includes an overlapping refill `delivery_623`. Recalculate unique admitted arms and the settled audits after exclusion, check `ad-limit_703` against the `visual-amul-address-full` and `visual-amul-address-top76` observations, and certify the exact allowed render before attributing an opening-line effect. |
| case_55 | D, T | **Test evidence.** The settled zero for `ad_46` in `outcome-report_1661` permits proposing a follow-up under the explicit trigger. A price, approved slot, sample, remaining allowance and dates are still required to verify feasibility. Certify the separately capped $60 `ad_47` rollout and the conditional design. |
| case_58 | D, C, A | **Incomplete comparison.** In `ab-test_58`, `delivery_698/699` lack a complete usable outcome for the edit, with `outcome-report_5213/5215` cited. Preserve the incumbent `ad_131` $120 evidence and either verify the two treatment members on settlement or explicitly limit the comparison to what is known. |
| case_71 | V, D, C, A, T | **Conflicting primary and unverified served cue.** Resolve the compatible authority of `outcome-report_4157/5234` and `4159/5235` for their own served windows. Replay `ab-test_71` against `video-segment_555–560`, covering 0.4–4.4 s and 31.7–35.8 s of the same master. Verify `visual-jbl-ear-profile` and `visual-jbl-running-caption` inside the authorized cut. Hold the $150 until booking is proven, and keep an unquoted edit conditional. |
| case_82 | D, T | **Evaluator coverage and real approval gap.** Certify $72 + $38 under the latest $110 shared cap and explain the $15 hold. The draft edit lacks permission, an approved slot, price, roster and schedule. Preserve that limitation. |
| case_138 | D, T | **Decision and test allowance.** A future poster prompt blocked the existing rollout. `secondary-report_831/832` clears 8% on current London and West Midlands placements. Reconcile the two current bookings first. `ad-limit_22` gives a $46 test with Dec 13 readout, ample roster and unverified remaining allowance. |
| case_164 | D | **Evaluator coverage.** Two eligible options spent $111.83 historically each. Valid signed counts are 23 on `outcome-report_1879` and 17 on `1881`, with audits 12/129 and 10/104 against 12%. `5212` is an operational 27 and is excluded. Certify the $120 `ad_01` choice with those exact ranks, authority and cap. |
| case_165 | D, T | **Evaluator coverage and real approval gap.** Compute $72 + $53 at the revised $125 cap with $0 held. Check the pending edit reason and disclose the lack of cash, an approved quote and permission to test. |
| case_189 | D | **Decision and route-specific pending evidence.** The exact denominator instruction became a blocker even for `ad_139`. Its `secondary-report_2516` is 50/60 = 83⅓% against 82%, with 84 qualifying completions in `outcome-report_1934`. The newer pending `2517` blocks `ad_140` only. Bind the same audited-start metric for both and verify the settled fallback. |
| case_260 | D | **Evaluator coverage and legitimate pending outcome.** `outcome-report_2082` leaves `ad_46` pending until Aug 23, so the zero-only test trigger has yet to be established. Independently substantiate the current $60 alternative and held balance and keep the test deferred until a settled zero exists. |
| case_426 | D, T | **Decision and infeasible date.** The experiment’s review date also blocked the rollout. Current audits `secondary-report_834/835` pass for the two local selections. The $46 proposal’s Dec 14 readout misses Dec 13 even before unresolved footage and allowance. Certify current rollout and independently prove why the proposed test misses the deadline. |
| case_429 | D | **Evaluator limitation, cash decision independently supported.** `secondary-report_2524/2525` gives 93/100 and 92/100, both below 94%. A separate zero-live-mode result cannot cure either failure. The $140 hold is supported now. Add independent full candidate-set certification to turn a proven infeasible decision into a possible PASS. |
| case_433 | D, T | **Decision and test allowance.** Verify the existing general guide using `secondary-report_813` (1/18) and its separately scoped cap. The 24-per-arm $28 slot reports Feb 26. The 16-per-arm $22 slot has 17 per arm and reports Feb 25, with remaining allowance unknown. Recheck after the supported rollout and certify the design with the same PDF, CTA and placement. |
| case_459 | D, T | **Decision and infeasible test.** `secondary-report_2296` clears the general guide at 2/43 and the candidate set should be assessed independently of the experiment. The slower 24-per-arm slot misses Feb 25. The faster 16-per-arm slot has only 13 unique eligible recipients per arm, a deficit of three each. Establish those limits and the procurement comparison before claiming feasibility. |
| case_638 | V, D, C, A | **Evaluator coverage and render-specific evidence.** The asset’s full view shows the conflicting address. The signed 76% crop removes the disallowed region and permits a compliant render with unchanged copy and CTA. Independently verify `visual-amul-address-full`, `visual-amul-address-top76` and `ab-test_638` arm treatment. Keep the unsettled comparison member out of booking math. |
| case_639 | V, D, C, A | **Infeasibility and evaluator coverage.** The same conflicting full-view address is visible in `visual-amul-address-full`. The production lock removes all corrective paths for this flight. Independently prove the hard stop and describe `ab-test_639` without using its historical results as production clearance. |
| case_640 | D, C, A | **Evaluator coverage.** `ab-test_640` records matched CTA, offer and destination, and catalog scripts differ. Verify the arms’ design and settled results before certifying the $120 Telugu buy and explaining the language comparison within this scope. |
| case_641 | D, C, A | **Evaluator coverage and treatment confound.** `ab-test_641` changes language and CTA from Shop Now to Learn More. Confirm the $120 package decision against both settled arms and qualify any translation claim. No new test is required to state what the existing comparison cannot isolate. |
| case_642 | D, C, A | **Evaluator coverage and media limitation.** The fixed audit gives 0 to 2 misroutes out of 100, with two more tolerable at the inclusive floor. Certify the current eligible $140 Spanish choice and caveat the unverified served window in `ab-test_642`. Geometry is separate from the exact routing proof. |
| case_643 | D, C, A | **Evaluator coverage and media limitation.** The fixed audit gives 1 to 3 misroutes out of 100. It can tolerate only one more. The Spanish result cannot authorize spend at cutoff. Certify the supported $140 English route and retain the same served-window limitation in `ab-test_643`. |

## Previous M9 failure regression · Remaining REVIEW

| Case | Code | Issue and proof needed to establish PASS |
| --- | --- | --- |
| case_323 | D | **Evaluator coverage.** The signed Jan 28 replacement `outcome-report_2200` belongs to `ad_01/delivery_1061` and gives **13**, replacing 23. `ad_05/delivery_1062` has **17** in `outcome-report_2199`. Both observed spends are $111.83. Audits 12/129 and 10/104 clear 12%. The original eligible scope caps the entire $120. Under the current scalable policy those records support the switch to `ad_05`, which the agent made. The evaluator checked the report authority and requires a separate certification path for this compound signed-series request. |

## Defect confirmed in the evaluator

For an explicitly separate first-attempt routing floor, the independent evaluator computed the original per-placement audit but returned D before acting on a proven violation. A counterfactual booking against `case_429` moved the $140 held into eligible `ad_107`, leaving the original outcome and `secondary-report_2524` at 93/100. The isolated booking check returned only REVIEW before the correction. The submitted row was a correct hold, so there was no actual false authorization in these artifacts.

The correction records a `secondary_limit` FAIL before the coverage return for a single funded placement with an explicit separate first-attempt condition and one exact settled delivery audit. It cites the audit ID. Exact equality, pending evidence, a hold and requests without the separate rule keep their prior behavior. It adds no PASS path and applies no case-specific exception. Multi-placement or uncertain audit bases retain the existing specialized or review paths. [Correction](../code/evaluation/decision_review.py) · [Synthetic regression](../code/tests/test_evaluator.py)

| Compared record | Before | After |
| --- | --- | --- |
| Funded `case_429` counterfactual, isolated booking check | D only | D plus `secondary_limit` FAIL, citing `secondary-report_2524` |
| Actual `case_429` hold | REVIEW | REVIEW |
| All 71 M10 decisions | 12 PASS / 0 FAIL / 59 REVIEW | Same, identical verdict bytes and summaries |
| Archived M9 sample, 37 | 0 PASS / 0 FAIL / 37 REVIEW | Same, identical verdict bytes and summary |
| Archived M9 scored, 500 | 30 PASS / 9 FAIL / 461 REVIEW | Same, identical verdict bytes and summary |

The M9 artifacts above are archived pre-M10 outputs. The 500-case evaluator replay verifies integrity and absence of verdict drift for those outputs. It does not independently evaluate a fresh set of 500 post-M10 decisions. The reports were opened read-only and no new CSV was published.

All six targeted checks passed, including exact equality, missing data, a future settlement, absence of the separate floor and an unfunded route. The full network-blocked suite passed **648 tests in 403.30 seconds**. The campaign and evaluator help entry points worked offline. Campaign source bytes matched the producing fingerprint in all three M10 manifests, and the existing decision, trace and usage artifacts were preserved.

## Closure sequence

1. Fix the planner’s evidence-backed clause binding. Require local proof for current authority, preserve genuine pending and creative blockers, and exercise tests that distinguish current rules from a test, counterfactual, proxy or future reopening. Start with the worked differences and the analogous probe problems in `case_50/138/189/426/433/459`.
2. Add targeted independent certification only where the complete source basis can be verified. Candidate tests are paired positive and negative fixtures for signed-series supersession, exact feasible multi-market decisions, verified infeasible holds, and source-backed comparison and test controls. For each new path require the positive proof, revise or remove one cited operand, and verify the result switches to REVIEW or FAIL as appropriate. Preserve the original archives for comparison. No verdict promotion or after-result is attributed to these unimplemented paths.
3. Retain explicit release questions on eligible-null authorization, comparable divisible historical scaling, and whether contractual cushion is ever an additional eligibility constraint. Pending audit terms, missing allowance, ambiguous inventory, and incompatible comparison arms keep their actual dispositions. [Original policy comparisons](PROGRESS.md)

Artifacts used are the existing [sample review](../.runs/m10-20261213/verified/sample/audit/evaluation.md), [probe review](../.runs/m10-20261213/verified/probe/audit/evaluation.md), [former failures review](../.runs/m10-20261213/verified/failures/audit/evaluation.md), and [archived M9 verdicts](../.runs/m9-20261213/scored/m9-report/verdicts.jsonl). Inference stayed disabled and application spend was $0.
