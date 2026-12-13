# Evidence retrieval, revision selection and provenance

Use the [schema inventory](DATASET_ANALYSIS.md#sqlite-inventory-and-schema) for every declared column, key and null. These SQL examples are read-only design probes against the supplied tables. Aliases such as `scope_cap` are result labels. Each attached database has one uniquely named table. No other tables are assumed.

## Isolation contract

Use one private in-memory SQLite connection per worker. Attach the eight fixed input paths via read-only URI, enable `query_only`, keep temp tables in memory, check release fingerprint and schema on startup. Use immutable mode only for a verified static pack. No writes, indexes or untrusted SQL. Bind parameters from the verified row, validate canonical date strings and use lexical ISO comparison. The caller supplies IDs only within the reader's authorized set. Batch via bound IN lists, skip empty lists, chunk below runtime variable limit. Order by keys for reproducible replay. Keep the small shared brief index by embedded campaign ID and content hash.

`as_of` is inclusive. The decision deadline controls actions, never the historical read. Filter inside SQL, check again on result materialization, and reject future information before logging, caching, summarizing or routing. No count or identifier of later reports belongs in the case view. A later `settles_on` written on an already visible row is valid evidence of expected timing only. An undated catalog row is admitted through a visible delivery, explicit request or authorized reference. A future-effective term published by cutoff is knowable but cannot increase today's authority. Record it separately if relevant to a future booking. Use any explicit prospective authorization only for that exact stated flight.

## Access paths

| Relation and identity | Intended use and filter | Conflicts and integrity |
|---|---|---|
| `case_scopes.scope_id` | Fetch all rows for case_id. Preserve country, region, audience, platform, channel, device, os, language, age_band, eligible and max_spend_usd | No row from another case. Keep zero, null, ineligible and no-delivery separate. Do not fill missing language |
| `delivery_report.delivery_id` | scope_id → delivery_date through cutoff, ad_id, spend_usd, impressions, clicks, interactions, video_starts | Count spend once per delivery. Distinct flights can share a pair. Preserve absent optional counters |
| `ads.ad_id` | Join served ad, verify campaign_id and ad_source. Retrieve brand, ad_copy, cta and media_path | A peer can share campaign ID. Never infer assignment from brand or reuse approval by path |
| `outcome_reports.report_id` | delivery_id, reported_on, stage, event, count, settles_on and measurement_definition | Separate funnel and outcome, match exact qualifying definition, resolve cumulative versions within cohort |
| `secondary_reports.report_id` | delivery_id, reported_on, metric, numerator, denominator, window_days and settles_on | Check requested audit and other named limits. Keep windows and denominators distinct. Latest compatible pending revision can replace a pass |
| `ad_limits.limit_id` | Both scope_id and ad_id, reported_on, effective_on, max_spend_usd, remaining_capacity and reason | Separate supersession from simultaneous clauses. Distinguish rollout cap, signed block, clearance, per-unit contribution and test quote |
| `ab_tests.(comparison_id,arm_id,delivery_id)` | Find by visible delivery then expand by comparison_id through cutoff. Read assignment_method, changed_element and held_fixed | Keep all assigned deliveries, including ineligible analysis-only ones. Check disjointness, eligibility and realized changes before pooling |
| `video_segment_metrics.segment_report_id` | Filter reported_on and delivery_id. Sort segment_start_ms, segment_end_ms. Keep playbacks_at_start, playbacks_at_end and cta_clicks | Report discontinuities, conflicting counts or overlaps. Resolve clearly revised intervals once. Never impute an unreported cut |

### A. Anchor and verify case ownership

```sql
SELECT s.*, d.delivery_id, d.delivery_date, d.ad_id, d.spend_usd,
       d.impressions, d.clicks, d.interactions, d.video_starts,
       a.campaign_id, a.ad_source, a.brand, a.ad_copy, a.cta, a.media_path
FROM case_scopes s
LEFT JOIN delivery_report d ON d.scope_id = s.scope_id
                          AND d.delivery_date <= :as_of
LEFT JOIN ads a ON a.ad_id = d.ad_id
WHERE s.case_id = :case_id
ORDER BY s.scope_id, d.delivery_id
```

Place the date restriction in the join so an empty scope survives. Distinct scope objects are keyed separately. No delivery means no inferred performance. A delivered ad without catalog entry or with wrong campaign is an integrity issue. Verify `campaign_id = request.campaign_id` and `ad_source = 'campaign'` before creating client candidates. A named outside reference uses the separate path below.

### B. Retrieve independent child series

Each `:delivery_id` is already authorized by A or by E. Replace the equality with bound lists in a batch. Do not create a product of events, secondary reviews, assignments and segments. Group only after selecting a valid revision.

```sql
SELECT report_id, delivery_id, event, stage, count, reported_on,
       settles_on, measurement_definition
FROM outcome_reports
WHERE delivery_id = :delivery_id AND reported_on <= :as_of
ORDER BY delivery_id, stage, event, reported_on, report_id
```

```sql
SELECT report_id, delivery_id, metric, numerator, denominator,
       window_days, reported_on, settles_on
FROM secondary_reports
WHERE delivery_id = :delivery_id AND reported_on <= :as_of
ORDER BY delivery_id, metric, window_days, reported_on, report_id
```

Keep the funnel separately for explaining attribution. No generic `MAX(count)`, latest non-null selector, or date-only window ranking. Count is never a proxy for report authority.

### C. Recover every published pair term

```sql
SELECT l.*, CASE WHEN l.effective_on <= :as_of THEN 1 ELSE 0 END AS active_by_date
FROM ad_limits l JOIN case_scopes s ON s.scope_id = l.scope_id
JOIN ads a ON a.ad_id = l.ad_id
WHERE s.case_id = :case_id AND a.campaign_id = :campaign_id
  AND a.ad_source = 'campaign' AND l.reported_on <= :as_of
  AND EXISTS (SELECT 1 FROM delivery_report d
              WHERE d.scope_id = l.scope_id AND d.ad_id = l.ad_id
                AND d.delivery_date <= :as_of)
ORDER BY l.scope_id, l.ad_id, l.effective_on, l.reported_on, l.limit_id
```

The current release has no orphan limit pairs. An explicitly offered new pair without history would require an additional authorized pair lookup and a verified forecast. No invented historical performance. `active_by_date` is necessary for current use and insufficient to settle precedence. Include dated group terms in the question. A local note applying to both trial variants must be checked against its named coverage.

### D. Expand comparisons and played segments

```sql
SELECT b.*, d.scope_id, d.ad_id, d.delivery_date
FROM ab_tests b
JOIN delivery_report d ON d.delivery_id = b.delivery_id
JOIN case_scopes s ON s.scope_id = d.scope_id
JOIN ads a ON a.ad_id = d.ad_id
WHERE b.comparison_id = :comparison_id AND b.reported_on <= :as_of
  AND s.case_id = :case_id AND a.campaign_id = :campaign_id
  AND d.delivery_date <= :as_of
ORDER BY b.arm_id, b.delivery_id
```

Discover IDs with `SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id = :delivery_id AND reported_on <= :as_of` for A. Expand each discovered ID once. Verify client source for members, collect all counterpart rows, including refills outside the funded scope. Incomplete visible arms remain incomplete. Reenter B for new members. Test claims must match both the design text and the delivered payload.

```sql
SELECT segment_report_id, delivery_id, segment_start_ms, segment_end_ms,
       playbacks_at_start, playbacks_at_end, cta_clicks, reported_on
FROM video_segment_metrics
WHERE delivery_id = :delivery_id AND reported_on <= :as_of
ORDER BY segment_start_ms, segment_end_ms, reported_on, segment_report_id
```

### E. Authorize a reference without widening the client scope

```sql
SELECT d.*, a.brand, a.ad_source, a.ad_copy, a.cta, a.media_path,
       s.audience, s.country, s.region, s.channel, s.platform,
       s.device, s.os, s.language, s.age_band
FROM delivery_report d JOIN ads a ON a.ad_id = d.ad_id
JOIN case_scopes s ON s.scope_id = d.scope_id
WHERE d.delivery_id = :reference_id AND d.delivery_date <= :as_of
  AND a.campaign_id = :campaign_id
  AND ((a.ad_source = 'peer' AND s.case_id IS NULL)
    OR (a.ad_source = 'campaign' AND s.case_id = :case_id))
```

Allow an explicit ID in the question, or narrow a requested peer brand within the same campaign and date with the same guards. Ambiguous matches support inspiration only if clearly identified. No substitution from another review. Of 57 explicit scored delivery references, 40 are ineligible own-case and 17 peer. For `case_68`, `delivery_1977` is New Balance. `outcome-report_4155` measures in-store footwear sales. Do not transfer that target to retained Nike orders. Check goal, audience, attribution window and denominator before any numerical benchmark.

## Authority algorithm

The task defines cutoff and client objective. The following resolution procedure implements explicit case language and flags unsupported ambiguity. There is no universal source priority column.

```text
Bind case, exact success definition and named audit definitions.
Read case anchors, visible children and requested references separately.
For each record verify ownership and publication, then index by native key.
If a repeated native key has different payloads, fail the reader.
For each intended fact define delivery, stage, event or metric, cohort and window.
  Separate incompatible facts and annotate the reason for rejection.
  Apply explicit source, sign-off, correction and replacement instructions.
  Partition revisions of the same fact from independent populations.
  Within an authorized series use its latest visible applicable revision.
  If equally authoritative facts conflict without precedence, mark unresolved.
  Preserve empty and pending replacements and any known settlement dates.
For each constraint select the relevant flight and governing signed terms.
  Retain all simultaneous restrictions. Apply replacements within a series only.
Resolve assigned arms and authorized follow-ups, then freeze the fact index.
Return selected records, visible exclusions with reasons and unresolved needs.
```

- `case_164` requires the signed seven-day **IKEA household** reconciliation. `outcome-report_1879` gives 23. The newer 14-day operational `outcome-report_5212` gives 27 under another definition. Keep the latter only to explain the discrepancy.
- `case_189` expressly requires the latest audit. `secondary-report_2517` is pending and supersedes `secondary-report_2518` with 85/98. Hold that ad. A generic verification-failure metric cannot stand in for practice-organization share.
- In `case_62`, `ad-limit_138` closes the relevant option. The already published `ad-limit_139` becomes effective October 11, later than the October 10 deadline. In `case_63` the signed quote replaces a provisional price. Preserve each reason and date.
- In `case_37` use the delivered ad mapping, even when a deck suggests different attribution. In `case_52` the treatment refill `delivery_623` overlaps shoppers with no cross-list deduplication key. Report its 57 receipts separately from `delivery_622`'s 24. In `case_58` neither treatment batch is settled by browser-session completions. Do not award a verified conversion.
- `case_55` and `case_260` have identical wording. A confirmed zero and a pending count lead to different test permissions. Use `(release digest, CaseKey, request digest, policy revision, query, arguments)` for derived cache entries. Restrict cross-case reuse to static brief or asset facts with verified hashes.

## Provenance and test gates

A claim retains its source native keys, case role, visible dates, selected version and reason, exact document span or played interval, operands and transformation, then links to an output field. Cite the actual delivery and report IDs for metrics, the comparison and member IDs for findings, ad plus timestamps or card for visual details, and case ID or limit ID for economic terms. Do not invent IDs for an inferred rule. Trace both accepted and rejected visible evidence. Model input is a separate allowlist of minimal facts and source spans, logged by digest and IDs.

Reorder source rows, hide a revision, inject future-only rows into synthetic fixtures, change an effective date by one day and replay identical questions under distinct keys. Assert identical admissible results when only future data changes, ignoring release hashes. Independently detect omissions with [evaluator reconstruction](EVALUATOR_DESIGN.md). Query examples can be smoke-tested with `case_71`, `campaign_25`, its own cutoff, `delivery_1978` and `ab-test_71`. Use `case_68` for E.

## Readiness checks on ambiguous identities

The latest read-only review found ten scored requests with two visible deliveries for one `(scope_id, ad_id)`. These are cases 58, 107, 161, 355, 412, 449, 457, 565, 638 and 639. Preserve delivery identity through assignment and report selection. For example, `case_107` places `delivery_574` and `delivery_575` in the same treatment. The roster explicitly supports disjoint assignment. Verify compatible outcomes and windows before summing. In `case_58` the treatment's verification is open. Pair identity cannot establish that a cohort settled.

For brand-only sample `case_33` the catalog contains `ad_88` and `ad_91`. Six Meesho deliveries are visible by the request cutoff. Use the same campaign, peer and date guards as E with a bound brand selector, return all matching identities, then distinguish the first-order discount and free delivery in `ad_91` from the return-shopper message in `ad_88`. Never take the first brand match or sum unmatched reference flights. No visible case in the supplied splits has more than one comparison ID. Still key arms by comparison and delivery, independently of that observation.

Keep `case_id` ownership distinct from eligibility. Do not group the current candidate index until the controller has resolved assignment audit and compatible metric bases. Query A and C are illustrative joined probes. Implement either a keyed fetch or a de-duplicated view of those results for each reader operation. Do not issue both paths to populate the same input.
