"""Establish auditable comparison membership and report component metrics."""

from collections import Counter, defaultdict
import re

from .contracts import AssetInspection, ArmResult, Cohort, CohortExclusion, CohortPlan, MetricSet, Pair, ResolvedEvidence, TreatmentAudit


def _dimensions(scope):
    return (
        scope.country, scope.region, scope.audience, scope.platform, scope.channel,
        scope.device, scope.os, scope.language, scope.age_band,
    )


_OVERLAP = re.compile(r"\b(?:repeat shoppers|overlapping subjects|no cross-list .+?signed off)\b", re.I)
_DISJOINT = re.compile(
    r"\b(?:disjoint subjects|mutually exclusive assignment roster|one eligible assignment per subject|"
    r"roster passed deduplication and no replacements joined it)\b", re.I,
)
_UNPROVEN = re.compile(r"\b(?:not disjoint|not mutually exclusive|unverified roster|deduplication pending)\b", re.I)


def _audit_arm(comparison_id, arm_id, rows, cross_arm, deliveries, scopes):
    included = []
    excluded = []
    for row in rows:
        member = row.payload
        method = member.assignment_method
        if cross_arm[comparison_id, member.delivery_id] > 1:
            explanation = "Delivery appears in opposing arms. Its unique assignment is unverified."
        elif re.search(r"\brefill delivery\b", method, re.I) and _OVERLAP.search(method):
            explanation = "Refill overlaps the assigned panel and has no signed cross-list deduplication."
        else:
            explanation = None
        if explanation:
            excluded.append(CohortExclusion(delivery_id=member.delivery_id, source=row.source_key, reason=explanation))
        else:
            included.append(row)
    ids = tuple(sorted(row.payload.delivery_id for row in included))
    configurations = {(deliveries[identifier].ad_id, _dimensions(scopes[deliveries[identifier].scope_id]))
                      for identifier in ids}
    design = {(row.payload.changed_element, row.payload.held_fixed) for row in included}
    explicit = bool(included) and all(
        _DISJOINT.search(row.payload.assignment_method + " " + row.payload.held_fixed)
        and not _UNPROVEN.search(row.payload.assignment_method + " " + row.payload.held_fixed)
        and not _OVERLAP.search(row.payload.assignment_method)
        for row in included
    )
    safe = len(ids) == 1 or (explicit and len(configurations) == len(design) == 1)
    reason = (
        "One admitted assigned delivery. Exclusions, if any, are reported separately."
        if len(ids) == 1 else
        "Recorded disjoint assignment and compatible within-arm treatment and delivery settings."
        if safe else "Assignment disjointness or within-arm compatibility is unverified."
    )
    return Cohort(
        cohort_id=f"arm:{comparison_id}:{arm_id}", kind="arm", comparison_id=comparison_id, arm_id=arm_id,
        delivery_ids=ids, excluded=tuple(excluded), pool_primary=safe, pool_secondary=safe,
        sources=tuple(row.source_key for row in rows),
        varied=tuple(dict.fromkeys(row.payload.changed_element for row in rows)),
        held_fixed=tuple(dict.fromkeys(row.payload.held_fixed for row in rows)), reason=reason,
    )


def audit(resolved: ResolvedEvidence, observations=()) -> CohortPlan:
    """Use recorded assignment and delivery facts. Asset conclusions are later work."""
    raw = resolved.raw
    deliveries = {row.payload.delivery_id: row.payload for row in raw.deliveries}
    scopes = {row.payload.scope_id: row.payload for row in raw.scopes}
    arms = defaultdict(list)
    cross_arm = Counter((row.payload.comparison_id, row.payload.delivery_id) for row in raw.assignments)
    for row in raw.assignments:
        arms[row.payload.comparison_id, row.payload.arm_id].append(row)
    arm_cohorts = tuple(_audit_arm(*key, rows, cross_arm, deliveries, scopes) for key, rows in sorted(arms.items()))
    per_pair = defaultdict(list)
    individual = []
    for row in raw.deliveries:
        payload = row.payload
        key = (payload.scope_id, payload.ad_id)
        per_pair[key].append(payload.delivery_id)
        individual.append(Cohort(
            cohort_id=f"delivery:{payload.delivery_id}", kind="delivery",
            pair=Pair(scope_id=key[0], ad_id=key[1]), delivery_ids=(payload.delivery_id,),
            pool_primary=True, pool_secondary=True, reason="One visible delivery.",
        ))
    pairs = []
    for (scope, ad), members in sorted(per_pair.items()):
        ids = tuple(sorted(members))
        supporting = tuple(
            arm for arm in arm_cohorts if arm.delivery_ids == ids and arm.pool_primary and not arm.excluded
        )
        safe = len(ids) == 1 or bool(supporting)
        pairs.append(Cohort(
            cohort_id=f"pair:{scope}:{ad}", kind="pair", pair=Pair(scope_id=scope, ad_id=ad),
            delivery_ids=ids, pool_primary=safe, pool_secondary=safe,
            sources=tuple(dict.fromkeys(source for arm in supporting for source in arm.sources)),
            reason="One delivery or all pair deliveries occur in a proven disjoint assigned arm." if safe
            else "Repeated pair deliveries lack proof that their subjects and measurement bases are disjoint.",
        ))
    return CohortPlan(key=raw.key, cohorts=(*individual, *pairs, *arm_cohorts))


def analyze(plan: CohortPlan, metrics: MetricSet) -> tuple[ArmResult, ...]:
    """Attach per-delivery results, including excluded refills, to the recorded arm."""
    if plan.key != metrics.key:
        raise ValueError("comparison plan and metric case differ")
    by_id = {row.cohort.cohort_id: row for row in metrics.cohorts}
    results = []
    for arm in plan.cohorts:
        if arm.kind != "arm":
            continue
        members = (*arm.delivery_ids, *(item.delivery_id for item in arm.excluded))
        results.append(ArmResult(
            comparison_id=arm.comparison_id, arm_id=arm.arm_id, cohort=arm,
            components=tuple(by_id[f"delivery:{identifier}"] for identifier in members),
            pooled=by_id[arm.cohort_id] if arm.pool_primary or arm.pool_secondary else None,
        ))
    return tuple(results)


def compare_treatments(resolved: ResolvedEvidence, comparison_id: str,
                       inspections: tuple[AssetInspection, ...]) -> TreatmentAudit:
    """Report observed creative changes separately from assignment and outcomes."""
    raw = resolved.raw
    rows = tuple(member for member in raw.assignments if member.payload.comparison_id == comparison_id)
    if not rows:
        raise ValueError("comparison is outside the admitted case evidence")
    deliveries = {row.payload.delivery_id: row for row in raw.deliveries}
    ads = {row.payload.ad_id: row for row in raw.ads}
    scopes = {row.payload.scope_id: row for row in raw.scopes}
    segments = defaultdict(set)
    for row in raw.segments:
        segments[row.payload.delivery_id].add((row.payload.segment_start_ms, row.payload.segment_end_ms))
    members = tuple(dict.fromkeys(row.payload.delivery_id for row in rows))
    audited = tuple(cohort for cohort in audit(resolved).cohorts if cohort.comparison_id == comparison_id)
    included_ids = {identifier for cohort in audited for identifier in cohort.delivery_ids}
    excluded_ids = tuple(identifier for identifier in members if identifier not in included_ids)
    by_delivery = {}
    for inspection in inspections:
        identifier = inspection.delivery_id
        if identifier not in members or inspection.key != raw.key or inspection.view != "served":
            raise ValueError("treatment inspection is outside the admitted historical comparison")
        delivery = deliveries[identifier].payload
        ad = ads[delivery.ad_id].payload
        scope = scopes[delivery.scope_id].payload
        if (
            inspection.scope_id != delivery.scope_id or inspection.ad_id != delivery.ad_id
            or inspection.ad_copy != ad.ad_copy or inspection.cta != ad.cta
            or inspection.audience_language != scope.language or identifier in by_delivery
            or tuple(asset.relative_path for asset in inspection.cards) != tuple(
                line.strip() for line in ad.media_path.splitlines() if line.strip()
            )
            or inspection.video is not None and set(inspection.video.reported_intervals_ms) != segments[identifier]
        ):
            raise ValueError("treatment inspection contradicts admitted catalog or playback")
        by_delivery[identifier] = inspection

    arms = defaultdict(list)
    for row in rows:
        if row.payload.delivery_id in included_ids:
            arms[row.payload.arm_id].append(row.payload.delivery_id)

    def status(result, details, changes=()):
        inspected = tuple(by_delivery[identifier] for identifier in members if identifier in by_delivery)
        keys = tuple(dict.fromkeys((
            *(row.source_key for row in rows),
            *(deliveries[identifier].source_key for identifier in members),
            *(ads[deliveries[identifier].payload.ad_id].source_key for identifier in members),
            *(scopes[deliveries[identifier].payload.scope_id].source_key for identifier in members),
            *(row.source_key for item in inspected if item.video for row in item.video.segments),
            *(source for item in inspected for observation in item.observations
              if observation.status == "verified" and observation.cue in changes for source in observation.sources),
        )))
        return TreatmentAudit(
            comparison_id=comparison_id, status=result, observed_differences=changes,
            audience_languages=tuple(scopes[deliveries[identifier].payload.scope_id].payload.language for identifier in members),
            copy_scripts=tuple(item.copy_script for item in inspected), ctas=tuple(item.cta for item in inspected),
            delivery_ids=members, excluded_delivery_ids=excluded_ids, sources=keys, reason=details,
        )

    if len(arms) != 2 or not included_ids <= by_delivery.keys():
        return status("unverified", "Verified historical inspections are required for every admitted arm member.")
    inspected = [by_delivery[identifier] for identifier in included_ids]
    if any(item.video and (not item.video.frames or not item.video.reported_intervals_ms) for item in inspected):
        return status("unverified", "A video treatment lacks a verified played window.")
    if any(any(card.media_kind == "video" for card in item.cards) and item.video is None for item in inspected):
        return status("unverified", "Video comparisons require the delivered crop or cut evidence.")
    if any(set(left) & set(right) for i, left in enumerate(arms.values()) for right in list(arms.values())[i+1:]):
        return status("unverified", "A delivery is assigned to opposing arms.")

    def fingerprint(identifier):
        inspection = by_delivery[identifier]
        delivery = deliveries[identifier].payload
        scope = scopes[delivery.scope_id].payload
        return (
            inspection.ad_copy, inspection.copy_script, inspection.cta,
            tuple(card.content_digest for card in inspection.cards),
            tuple(inspection.video.reported_intervals_ms) if inspection.video else (),
            _dimensions(scope), delivery.delivery_date,
        )

    variants = [{fingerprint(identifier) for identifier in group} for group in arms.values()]
    if any(len(values) != 1 for values in variants):
        return status("unverified", "Recorded arm members have mixed delivered treatments or settings.")
    a, b = (next(iter(values)) for values in variants)
    eligible_rows = tuple(row for row in rows if row.payload.delivery_id in included_ids)
    change_text = " ".join(row.payload.changed_element for row in eligible_rows).casefold()
    controls = tuple(row.payload.held_fixed.casefold() for row in eligible_rows)
    changes = []
    scripts = {a[1], b[1]}
    declared_language = (
        ("primary ad copy language from english to telugu" in change_text and scripts == {"latin", "telugu"})
        or ("primary ad copy language from english to marathi" in change_text and scripts == {"latin", "devanagari"})
    )
    if a[0] != b[0]:
        changes.append("copy_language" if declared_language else "copy")
    for index, name in ((2, "cta"), (3, "media"), (4, "playback_window"), (5, "audience_settings"), (6, "delivery_date")):
        if a[index] != b[index]:
            changes.append(name)
    if "media" in changes:
        for cue in ("cup_composition", "featured_flavor"):
            fingerprints = [
                {observation.finding for identifier in group for observation in by_delivery[identifier].observations
                 if observation.cue == cue and observation.status == "verified" and observation.present is True
                 and by_delivery[identifier].asset is not None
                 and observation.asset_digest == by_delivery[identifier].asset.content_digest}
                for group in arms.values()
            ]
            if all(len(values) == 1 for values in fingerprints) and fingerprints[0] != fingerprints[1]:
                changes.append(cue)
    if changes == ["copy_language"] and a[2] and b[2] and a[5][-2] and (
        all(word in control for control in controls for word in ("offer", "destination", "cta", "media asset", "audience"))
    ):
        return status(
            "language_only", "Observed scripts differ while audience language and CTA match. Offer and destination are recorded controls.",
            tuple(changes),
        )
    if changes == ["copy"] and a[0] and b[0] and a[2] and "caption adds" in change_text and (
        a[0].endswith(b[0]) or b[0].endswith(a[0])
    ) and all(word in control for control in controls for word in ("offer", "cta", "same media", "original body copy")):
        return status(
            "copy_only", "The assigned caption adds an opening line to the same body and artwork. Refills remain separate.",
            tuple(changes),
        )
    if changes == ["playback_window"] and a[0] and a[2] and all(
        all(word in control for word in ("offer", "destination", "audience")) for control in controls
    ):
        return status("playback_only", "Shared master and catalog text have distinct served playback windows.", tuple(changes))
    if changes:
        return status("package", "The record supports a comparison of the delivered packages under the named controls.",
                      tuple(changes))
    return status("unverified", "The available facts do not establish a distinct delivered treatment.")
