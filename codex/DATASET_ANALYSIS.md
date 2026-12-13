# Dataset analysis

**Snapshot at 44cc3a7.** Read-only inspection of [dataset/](../dataset/) found 131 files, 26,284,591 bytes. Inventory totals describe the release as a whole. Only records visible to a given request may support its decision. No data was exported or changed.

## Requests and worked plans

[marketing_requests.csv](../dataset/marketing_requests.csv) and [sample_marketing_requests.csv](../dataset/sample_marketing_requests.csv) have these columns in order.

| Columns | Role |
|---|---|
| `case_id`, `campaign_id`, `question` | Unique review, shared brief key, full instructions including signed terms and conditional asks. |
| `as_of`, `decision_deadline` | Inclusive evidence date and booking deadline. Parse calendar dates. A test readout can have a separate deadline in prose. |
| `budget_usd`, `objective`, `success_event` | Remaining rollout budget, target and exact event. Match the event *and* its definition. |
| `outcome_value_usd`, `incentive_cost_usd` | Optional economics. Respect stated units and terms already net of deductions. |
| `secondary_metric`, `secondary_operator`, `secondary_limit_pct` | Named review, inclusive comparison, limit in percentage points. Other checks can appear in the question. |

| Profile | Scored | Sample |
|---|---:|---:|
| Distinct IDs / distinct question strings | 500 / 329 | 37 / 37 |
| Campaigns / success events / secondary metric names | 30 / 30 / 33 | 30 / 30 / 30 |
| `cost_per_outcome` / `net_value` / `max_confirmed_outcomes` | 418 / 52 / 30 | 34 / 2 / 1 |
| `<=` / `>=` | 490 / 10 | 33 / 4 |
| Limits in percent | 2–95 | 4–94 |
| Remaining USD | 120–215 | 0–200 |
| Cutoff range in 2026 | Jan 13 – Dec 20 | Jan 17 – Dec 17 |
| Blank outcome value / incentive | 464 / 490 | 35 / 37 |
| Case-linked scopes / deliveries | 1,066 / 1,584 | 128 / 526 |
| Cases with visible A/B rows / segment rows | 96 / 26 | 2 / 17 |
| Cases with applicable dated ad limits | 248 | 7 |

The two ID sets are disjoint. Sample IDs are `case_01` through `case_35` plus `case_636` and `case_637`. The scored list has gaps and ends at `case_643`. Never generate IDs from positions. Scored decisions have one to four scopes and deadlines 2, 3 or 4 days after cutoff (98, 290, 112 cases). The simulation date belongs to the request, independent of the machine clock.

Of 329 scored question texts, 158 occur once and 171 twice. Identical questions can have different results. In `case_55` and `case_260` the same August 19 NVIDIA question permits a creative test only after a settled zero. `outcome-report_1661` confirms zero in the first. `outcome-report_2082` is pending in the second. Never cache a plan by question or campaign.

Text counts are overlapping inspection aids, not evaluator categories. There are 40 requests with a minimum confirmed count, 20 with a settled-zero condition, 18 mentioning “The shared cap”, 10 with “No partial blocks”, 10 with “full-budget alternatives”, 10 with “The audited rate”, and two with “worst-case”. None of those phrases occur in sample questions. Of 52 net-value requests, 36 have a structured unit value, six supply signed product terms in the question and ten supply an incentive with booking terms in limits.

[sample_output.csv](../dataset/sample_output.csv) matches the 37 sample IDs exactly. All 37 rollout sums plus balances reconcile. Its five JSON columns contain 59 allocations, 270 metric entries, seven creative recommendations, nine comparisons (two analyzed, seven proposed) and 752 references. All 270 primary entries are confirmed. Secondary entries include 64 pending. These plans are useful for field names and reasoning tests but leave important pending-primary, forecasting and mixed-constraint behavior untested. [output.csv](../dataset/output.csv) is only the eight-column header with CRLF. [output_json.md](../dataset/output_json.md) supplies nested field guidance.

## Brief index

All 30 [briefs](../dataset/campaign_briefs/) were examined. Match the embedded Campaign ID rather than inferring it from filenames or brands. Each gives campaign purpose and audience, primary metric, qualifying event, total budget, testing allowance and decision deadline. IDs below abbreviate `campaign_` and `case_`. Counts refer to scored requests.

| Campaign | Brief | Count | Sample IDs | Outcome distinction |
|---|---|---:|---|---|
| 01 | ikea.md | 16 | 02 | Unique eligible kit request confirmed by fulfillment |
| 02 | target.md | 20 | 03 | Net featured Apple units, count order lines |
| 03 | starbucks.md | 16 | 01, 04, 34 | First fulfilled paid app order, 24h install then 48h order |
| 04 | cadbury.md | 16 | 05 | Confirmed free gift, promotion closes Dec 20 at 23:59 UK |
| 05 | postman.md | 16 | 06 | First successful intended PDF delivery within 48h |
| 06 | att.md | 16 | 07 | Household with four active lines and completed ports within seven days |
| 07 | dailyobjects.md | 16 | 08 | Compatible case retained after cancellations and returns |
| 08 | apple.md | 16 | 09 | First supported device and condition estimate |
| 09 | samsung.md | 16 | 10 | Retained Fold8 switcher household |
| 10 | nvidia.md | 16 | 11 | First confirmed assigned guide delivery |
| 11 | barnes-and-noble.md | 20 | 12 | Net contribution on retained playsets |
| 12 | ramp.md | 16 | 13 | Attended qualified demo per company |
| 13 | fanout.md | 16 | 14 | First publication to both channels per workspace |
| 14 | draftkings.md | 16 | 15 | Eligible first app open |
| 15 | red-bull.md | 18 | 16 | Paid and fulfilled featured multipack |
| 16 | amul.md | 18 | 17 | Verified paid purchase per campaign code |
| 17 | renault.md | 16 | 18, 35 | Attended featured-trim drive per business |
| 18 | amazon.md | 16 | 19 | First fulfilled grocery basket |
| 19 | flipkart.md | 18 | 20, 33 | Delivered paid eligible first order |
| 20 | nike.md | 16 | 21 | Retained Air Monarch IV order |
| 21 | puma.md | 16 | 22 | Fulfilled first order after new install |
| 22 | chagee.md | 16 | 23, 32 | Fulfilled featured drink deduplicated by order |
| 23 | stripe.md | 18 | 24 | First completed assigned test-mode checkout |
| 24 | lovable.md | 16 | 25 | Verified first working project |
| 25 | jbl.md | 16 | 26 | Retained Soundgear Clips |
| 26 | bose.md | 20 | 27 | Net contribution on retained Coastal Collection SKUs |
| 27 | hersheys.md | 16 | 28 | Retained featured bar after substitutions |
| 28 | linkedin.md | 16 | 29 | First verified sandbox campaign |
| 29 | cursor.md | 16 | 30 | Submitted review of a passing change |
| 30 | github.md | 16 | 31, 636, 637 | First verified assigned workflow after install |

## SQLite inventory and schema

Each `<table>.sqlite` contains the one same-named table below. All eight returned `ok` on SQLite `quick_check`. The following compact schema lists **every column in declared order**. Text is the default type here, `I` denotes INTEGER, `R` REAL, `?` nullable and `PK` primary key. Dates are ISO text. The DDL has no cross-file foreign keys.

| Table | Rows | Columns |
|---|---:|---|
| `case_scopes` | 1,239 | `scope_id PK, case_id?, country, region?, audience, platform, channel, device?, os?, language?, age_band?, eligible I?, max_spend_usd R?` |
| `ads` | 221 | `ad_id PK, campaign_id, ad_copy?, cta?, media_path, ad_source, brand` |
| `delivery_report` | 2,155 | `delivery_id PK, scope_id, delivery_date, impressions I, clicks I, interactions I?, video_starts I?, spend_usd R, ad_id` |
| `outcome_reports` | 4,571 | `report_id PK, delivery_id, event, stage, count I?, reported_on, settles_on?, measurement_definition?` |
| `secondary_reports` | 2,193 | `report_id PK, delivery_id, metric, numerator I?, denominator I?, window_days I, reported_on, settles_on?` |
| `ad_limits` | 792 | `limit_id PK, scope_id, ad_id, max_spend_usd R?, remaining_capacity I?, effective_on, reported_on, reason` |
| `ab_tests` | 210 | `comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on`. Composite PK on first three. |
| `video_segment_metrics` | 594 | `segment_report_id PK, delivery_id, segment_start_ms I, segment_end_ms I, playbacks_at_start I, playbacks_at_end I, cta_clicks I?, reported_on` |

### Record inspection and data quality

- **Scopes.** `scope_110` is Boston Facebook feed, mobile iOS, new eligible iPhone customers, $70 cap. Across the pack 726 scopes are eligible, 468 ineligible, 45 have null case, eligibility and cap for peers. Of 593 null caps, 80 are eligible scored scopes, e.g. `scope_329` in `case_38`. Treat as no *specified scope* ceiling subject to all other rules. This is a proposed interpretation examined below. There are 29 explicit eligible zero caps. Two null language settings belong to sample `case_01`. Three ineligible scopes have no deliveries (`scope_210`, `scope_243`, `scope_1457`).
- **Catalog.** `ad_12` and `ad_13` share Starbucks copy and “Install Now”. Only the latter has video. `ad_source` separates 207 campaign ads and 14 peers. Even peers use a related client campaign ID. `(campaign_id, ad_id)` is unique. Three copies and 18 CTAs are null. Eight media paths are empty strings. Do not invent missing elements.
- **Delivery.** `delivery_01` links `scope_110` to `ad_13` on 2026-05-26 with 6,400 impressions, 168 clicks, 245 interactions, 1,040 video starts and $72 spend. Range 2025-02-18 to 2026-12-09. All spend is positive, 1,252 video starts are null. Of 2,155 deliveries, 1,387 are eligible client, 723 ineligible client and 45 peer.
- **Outcome.** `outcome-report_01` is 25 installs at the funnel stage. `outcome-report_02` is 12 qualifying orders for the same delivery. There are 2,289 funnel and 2,282 outcome rows. `(delivery_id,event,reported_on)` is unique, but 167 delivery/event groups have revisions. There are 62 null counts, 20 measured outcome zeros, 4,509 null settlement dates and 4,049 null definitions. Published 2025-02-19 through 2026-12-22. Read definitions where present.
- **Secondary.** `secondary-report_04` on June 5 gives a seven-day window, denominator 28, pending numerator and June 8 settlement. Of 61 metric names, match the exact requested name and additional checks. `(delivery_id,metric,reported_on)` is unique, 76 groups repeat across dates. There are 77 null numerators, 95 zeros, 2,116 null settlement dates and no zero or null denominators observed. Windows range from two to eight days. Publications span 2025-02-21 to 2026-12-25.
- **Limits.** `ad-limit_01` carries both $55 and capacity 12. At least one limit is required by the DDL. All rows have spend values, 774 capacities are null and 17 zero. There are 194 repeated scope/ad pairs. Published 2026-01-08 through 2026-12-17, effective 2026-01-08 through 2026-12-21. Read `reason` for clearances, per-unit terms, setup fees, rosters and timing.
- **Experiments.** `ab-test_01` maps Boston video `arm_01` to `delivery_01` and text `arm_02` to `delivery_02`. There are 98 comparisons with two arms each, 14 arms with multiple deliveries, no missing fields. Publications span 2025-07-28 to 2026-12-17. Verify the assignment narrative and actual treatment before pooling.
- **Segments.** `video-segment_02` is 3,000–4,000 ms on `delivery_03`, 690 at start, 580 at end and 36 CTA clicks. There are 270 distinct deliveries, 24 with first segment starting after zero. No missing fields. Published 2026-02-05 through 2026-12-12. All link to MP4 ads. Start and end are offsets from the original file. Do not assume the whole master ran.

No orphan delivery-to-scope or delivery-to-ad links, report/test/segment-to-delivery links, or limit-to-delivered-pair links were found. All case-linked deliveries matched the request campaign. These structural checks cannot establish relevance or availability.

## What a null spending cap can mean

**Official evidence.** [The problem](../problem_statement.md#files-provided) associates eligibility and spend limits with client scopes. The DDL of `case_scopes.sqlite` allows nullable `max_spend_usd REAL CHECK (max_spend_usd >= 0)` and requires a non-null eligibility flag on case-linked scopes. A peer row has null case, eligibility and cap. Eligibility does not require a numeric cap. The [JSON guide](../dataset/output_json.md) describes null versus zero in output metrics. It does not define how to treat a missing input ceiling.

**Recheck of all reviews.** Group case-linked scopes with `eligible=1` by request file and by whether `max_spend_usd IS NULL`. Count distinct ad IDs in the same scope with both limit dates through that request's cutoff, before supersession. Count candidate pairs by distinct `(scope_id, ad_id)` with an eligible scope and historical delivery through cutoff.

- All 68 eligible sample scopes have numeric caps. The 59 funded worked-plan pairs provide no direct null-cap precedent. In sample `case_15`, eligible `scope_73` has a literal zero and the worked plan funds only `scope_99`.
- Among 658 eligible scored scopes, 80 have null caps across **73 distinct requests**. In 47 requests every eligible scope has a null cap. Of those 80 scopes, 18 have no dated ad limit at cutoff, 56 have one ad covered and six have two. These are distinct ad counts, not numbers of limit rows.
- Scored cases have **one to four** distinct eligible delivered pairs before other constraints. Counts are 1, 409, 72 and 18 cases respectively. Samples reach ten pairs. This supports small exact searches for competing bookings. It does not bound the number of hypothetical budget splits.
- The only supplied indexes on `case_scopes`, `delivery_report`, `ad_limits` and `video_segment_metrics` are on their primary IDs. The report tables also have unique indexes starting with `delivery_id`. The eight files are small enough for batched ID queries. Never add an index to an input file.

| Cutoff example | Evidence | Implication |
|---|---|---|
| `case_38`, 2026-12-20 | Only Greater London `scope_329` is eligible, with null cap and no dated limit. `delivery_814` and `delivery_815` each spent $1,007.36 historically. `outcome-report_1628` and `outcome-report_1630` record 384 and 304 fulfilled featured multipack orders. `secondary-report_883` and `secondary-report_884` give 82/1,025 and 48/800. | Both meet the 8% ceiling, one exactly. The request asks which creative earns $145. A zero default would eliminate the sole approved scope despite visible results. Historical spend is not today's allowance. |
| `case_63`, 2026-03-13 | Only `scope_345` is eligible. Its null cap coexists with signed indivisible $131 and $62 quotes (`ad-limit_707` and `ad-limit_709`). The $137 `ad-limit_708` is provisional. | A missing placement ceiling cannot justify a partial block or both quotes. Apply the one-block rule and $145 remaining. |
| `case_60`, 2026-05-23 | Eligible null-cap `scope_342` has 44 invalid codes in 400 (`secondary-report_903`). | The 11% result still fails the 10% ceiling. Eligibility alone cannot authorize spend. |
| `case_115`, 2026-12-17 | Both eligible caps are null. `ad-limit_155` is local to `scope_704`. `ad-limit_157` permits $62 in `scope_705`. `ad-limit_156` becomes effective on Dec 21. | Keep local limits independent. A future release cannot enlarge the Dec 20 booking. |

**Recommended assumption, pending design approval.** For eligible client scopes omit only the absent scope inequality. Keep a finite request bound, all narrower contractual constraints, current ad limits, capacity, creative permission and evidence tests. Preserve the original null, record the inference in the trace and cite the scope. Explicit zero is binding. Missing scope rows, unknown eligibility or unresolved approval terms never gain permission from this rule. Test sensitivity by treating null as blocked in a separate diagnostic run and report affected plans without changing any submitted row.

## Evidence retrieval order

1. Read the request and brief. Extract all signed terms in prose. Start with all `case_scopes.case_id` matches. Keep exclusion reasons, since a misleading winner or an experiment refill can be outside the funded audience.
2. From each `scope_id` retrieve deliveries through `as_of` and join `ads` on `ad_id`. Check campaign and source. Resolve named reference deliveries separately. Of 57 scored questions with an explicit delivery ID, 40 point to an ineligible own-case delivery and 17 to a peer without a case. For example `case_68` names `delivery_1977`. Its `outcome-report_4155` measures in-store footwear sales, unlike retained Nike Air Monarch orders.
3. Fetch each report family independently by `delivery_id` with `reported_on <= as_of` **before** ranking versions. Do not multiply spend through a many-to-many join. Select compatible stage, event, cohort, window and authority, then the controlling visible revision. In `case_164` use `outcome-report_1879` (23 signed seven-day households), excluding the newer operational 14-day count of 27 in `outcome-report_5212`. A visible pending replacement can supersede an older count.
4. Resolve limits by `(scope_id, ad_id)` using publication and effective dates, signed precedence and applicable flight. Of 782 scored limit records, 116 were unpublished at their cutoff and 68 more were visible but effective later. The remaining 598 include superseded terms. For `case_62` the October 6 closure `ad-limit_138` applies on October 7. `ad-limit_139` is already published but becomes effective October 11, after the October 10 deadline.
5. Audit cutoff coverage separately. For scored case-linked deliveries, 54 outcome rows in 53 cases and 11 secondary rows in 11 cases are post-cutoff. Among eligible deliveries, 114 have multiple visible matching event rows and five have multiple matching metric rows. A simple latest-by-date screen finds 32 null event counts and 12 null metric numerators. These are diagnostics before semantic checks. Do not pass future rows to the planner.
6. Reconstruct visible tests by comparison and arm, cross-check actual creative and retrieve relevant segment windows. Return cited facts, review status and exclusions. Preserve the full denominator for any explicit bounded authorization.

## Creative inspection

[media/](../dataset/media/) contains 60 JPGs and 28 MP4s totalling 23,412,768 bytes. There are 115 single-image ads, 92 video ads, eight empty media fields and six newline-delimited galleries (`ad_33`, `ad_36`, `ad_103`, `ad_104`, `ad_106`, `ad_153`). Splitting paths by lines yields 240 references, 88 distinct files and zero missing paths. Resolve relative to `dataset/` and preserve card order.

Representative images and decoded video frames were reviewed in memory. These are observations of assets. Pair them with delivery-specific windows and signed permissions before using them.

| Creative | Visible evidence and decision relevance |
|---|---|
| Amul `ad_71` and `ad_167`, `media/amul/nashik-scooping-parlour-1931441694681199.jpg` | Nashik copy, but the lower address names Waluj Mahanagar, Sambhajinagar. Inspect the allowed top 76% crop versus the locked full image in `case_638` and `case_639`. |
| Postman `ad_210` / `ad_211` | Both say “A faster way to tame API sprawl.” Zoom into the cover. Only the former says “Financial Services”. |
| CHAGEE `ad_101` / `ad_102` | Two matcha cups versus one Da Hong Pao oolong. Composition and flavor both change in sample `ab-test_32`. |
| New Balance `ad_95` | “Up to 40% off select styles” with shopping bags. An offer cue for discussion, with no evidence that Nike may promise it. |
| Starbucks `ad_192` / `ad_193`, `media/starbucks/scheduled-pickup-1094349916323568.mp4` | Same master. At about 3.22s the phone shot says “Order ahead in the app”. At 5.10s there is a pickup selector. `case_249` has windows 0–3,900 ms (`video-segment_507` through `video-segment_509`) and 0–10,005 ms (`video-segment_510` through `video-segment_512`). `ad-limit_771` and `ad-limit_772` specify a four-second maximum. CTAs also differ, “Learn More” versus “Install Now”. |
| Cadbury `ad_18`, `media/cadbury/secret-santa-jeff-6s-1654608049659933.mp4` | Near 1.5s and 3.2s a booth attendant holds “Send a free gift secretly”. Check legibility within the served interval for sound-off placements. |

Proposed handling uses indexed local assets, detail crops, frame sampling inside actual played intervals and closer inspection around cuts. Cache reusable observations by asset, card and time. Keep the approval decision specific to the case. No exhaustive video, audio or OCR review was performed.

## Detailed planning checks

The [seven SQL probes](EVIDENCE_RETRIEVAL_DESIGN.md) were executed on read-only connections. With `case_71` as the anchor and `delivery_1978` for its child reports they returned three case delivery rows, three outcome/funnel rows, one secondary row, four dated terms, two comparison members and three segments. The separate `case_68` reference query returned exactly `delivery_1977`. This checks the examples against real fields and relationships. It does not validate a future implementation.

The [media design](MULTIMODAL_DESIGN.md) records duration and stream metadata for all 28 MP4s, the ten container/video-end differences and six representative JBL frame seeks from the two `case_71` playback intervals. All 18 scored questions containing “The shared cap” have two eligible delivered pairs before other checks. In the worked plans no funded pair matched a pending secondary entry. Exceptions in the scored set still require explicit analysis.
