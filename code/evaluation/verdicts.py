"""Case verdicts assembled from independently read evidence and observed artifacts."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import re

from .artifacts import ArtifactError, cents, fingerprint, request_payload, source_identity
from .decision_review import check_pending_bounds, evaluate_booking, evaluate_metrics
from .replay import (
    ReplayInputError, native_payload, replay_catalog_assets, verify_crop_bounds, verify_frame_bounds,
)

POLICY_DEFAULTS = {"scope_cap_mode": "omit_missing", "projection_mode": "linear_when_supported"}


@dataclass(frozen=True, slots=True)
class Finding:
    code: str
    dimension: str
    level: str
    detail: str
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Verdict:
    case_id: str
    verdict: str
    disposition: str
    observed_decision: str | None
    row_digest: str | None
    findings: tuple[Finding, ...]


def _source_name(identity):
    table, keys, *_ = identity
    return keys[0] if table == "ab_tests" else keys[-1]


def _verify_trace(case, row, envelope, run, brief, reader, request, add):
    trace = envelope["trace"]
    expected_key = {key: request[key] for key in ("case_id", "campaign_id", "as_of")}
    if any(trace.get(key) != value for key, value in expected_key.items()) or trace["schema_version"] != "m8e-1":
        add("case_binding", "evidence", "FAIL", "Trace case, campaign, cutoff, or schema differs from the original request.")
    if ({"inference_mode": "off"} | trace["run"] != run or trace["run_id"] != run["run_id"]
            or trace["brief_id"] != request["campaign_id"]):
        add("run_binding", "integrity", "FAIL", "Trace belongs to another run, release, policy or campaign brief.")
    if (trace["request_digest"] != fingerprint(request) or trace["brief_digest"] != brief[1]
            or fingerprint(POLICY_DEFAULTS | trace["policy"]) != run["policy_digest"]):
        add("input_binding", "integrity", "FAIL", "Canonical request, policy or original brief digest differs.")
    policy = POLICY_DEFAULTS | trace["policy"]
    if (policy.keys() != POLICY_DEFAULTS.keys() or policy["scope_cap_mode"] not in {"omit_missing", "block_missing"}
            or policy["projection_mode"] not in {"linear_when_supported", "explicit_only"}):
        add("unsupported_policy", "integrity", "FAIL", "The producing run declared an unsupported policy.")
    if envelope["encoded"] != list(row.cells) or envelope["row"] != row.values or trace["row_digest"] != fingerprint(row.cells):
        add("row_binding", "integrity", "FAIL", "Trace does not bind the exact public cells.")

    events, sources_by_event = {}, {}
    sequence = 0
    admitted_events = defaultdict(list)
    for event in trace["events"]:
        event_id = event["event_id"]
        if (event_id in events or type(event["sequence"]) is not int or event["sequence"] <= sequence
                or not set(event["parent_event_ids"]) <= events.keys()):
            add("event_sequence", "integrity", "FAIL", "Duplicated or out-of-order event or missing causal parent.")
        sequence = event["sequence"]
        events[event_id] = event
        keys = tuple(map(source_identity, event["source_keys"]))
        sources_by_event[event_id] = keys
        if event["event_type"] == "read_result" and event["disposition"] in {"found", "empty", "ambiguous"}:
            for key in keys:
                admitted_events[key].append(event_id)
    frozen = events.get(trace["freeze_event_id"], {})
    if (not trace["events"] or trace["events"][-1] != frozen or frozen.get("event_type") != "evidence_frozen"
            or frozen.get("content_digest") != trace["snapshot_digest"]):
        add("freeze_binding", "integrity", "FAIL", "The snapshot does not bind the closing freeze event.")
    anchors = {}
    allowed = reader.admissible_records(case)
    normalized_index = [{"record_digest": item.get("record_digest"), "citation": {
        "span": item["citation"].get("span"), "event_ids": item["citation"]["event_ids"],
        "source": {"reported_on": None, "effective_on": None} | item["citation"]["source"],
    }} for item in trace["evidence_index"]]
    if trace["evidence_index_digest"] != fingerprint(normalized_index):
        add("index_digest", "integrity", "FAIL", "Evidence index differs from its recorded hash.")
    reported_missing = set()
    for anchor in trace["evidence_index"]:
        link = anchor["citation"]
        identity = source_identity(link["source"])
        table, keys, reported, effective = identity
        reference = "/".join(keys)
        if identity in anchors or reported and date.fromisoformat(reported) > case.request.as_of:
            add("duplicate_or_future_source", "evidence", "FAIL", "Duplicate source or publication beyond the cutoff.", (reference,))
        anchors[identity] = link
        span = link.get("span")
        if span is not None:
            owner = keys[0]
            text = request["question"] if owner == request["case_id"] else brief[0] if owner == request["campaign_id"] else ""
            start, end = span["start"], span["end"]
            if (table not in {"clause", "request", "document"} or len(keys) != 2
                    or not keys[1].startswith(f"{owner}:{start}:")
                    or not 0 <= start < end <= len(text) or text[start:end] != span["text"]
                    or fingerprint(span) != anchor["record_digest"]):
                add("source_span", "evidence", "FAIL", "The cited span differs from the original request or brief.", (reference,))
            admission_key = ("request" if owner == request["case_id"] else "brief", (owner,), None, None)
        elif (table, keys) in {("request", (request["case_id"],)), ("brief", (request["campaign_id"],))}:
            expected = fingerprint(request) if table == "request" else brief[1]
            if anchor["record_digest"] != expected:
                add("source_digest", "evidence", "FAIL", "Original text source digest differs.", (reference,))
            admission_key = identity
        elif table == "visual_review":
            matches = [item for item in trace["creative_records"] if item.get("asset_digest") == keys[0]]
            if len(keys) != 2 or reported is not None or effective is not None or not matches:
                add("visual_source_binding", "evidence", "FAIL", "Visual review does not identify an inspected source asset.", keys)
            else:
                add("visual_review_content", "reasoning", "REVIEW", "The producer's visual review requires independent interpretation.", keys)
            admission_key = identity
        else:
            record = allowed.get((table, keys))
            if record is None:
                original = reader.records.get((table, keys))
                reason = "unknown or outside the case's admitted source inventory"
                if original and original.reported_on and original.reported_on > case.request.as_of:
                    reason = "published after the cutoff"
                elif original and table == "delivery_report" and original["delivery_date"] > case.request.as_of:
                    reason = "delivered after the cutoff"
                add("inadmissible_source", "evidence", "FAIL", f"Cited evidence is {reason}.", (reference,))
                reported_missing.add((table, keys))
            else:
                expected_dates = tuple(value.isoformat() if value else None
                                       for value in (record.reported_on, record.effective_on))
                if (reported, effective) != expected_dates or anchor["record_digest"] != fingerprint(native_payload(record)):
                    add("native_source_digest", "evidence", "FAIL", "Source dates or record hash differ from the original.",
                        (reference,))
            admission_key = identity
        if not link["event_ids"] or link["event_ids"] != admitted_events.get(admission_key, []):
            add("source_event", "evidence", "FAIL", "Citation is absent from its claimed admission events.", (reference,))

    event_keys = set(admitted_events)
    if not event_keys <= anchors.keys():
        add("unindexed_event_source", "evidence", "FAIL", "Admitted result contains unindexed source identities.")
    baseline_keys = {(table, keys) for event_id, event in events.items() if
                     event["operation"] == "collect" and event["event_type"] == "read_result"
                     and event["disposition"] == "found" for table, keys, *_ in sources_by_event[event_id]}
    baseline_required = {(item.table, item.native_key) for owning in (
        case.scopes, case.deliveries, case.ads, case.outcomes, case.reviews, case.limits, case.assignments,
    ) for item in owning}
    baseline_required |= {("request", (request["case_id"],)), ("brief", (request["campaign_id"],))}
    missing = baseline_required - baseline_keys - reported_missing
    if missing:
        add("missing_baseline_evidence", "evidence", "FAIL", "Original case records are absent from the baseline evidence.",
            tuple(sorted("/".join(keys) for _, keys in missing)))
    if any(item["required"] and item["status"] in {"failed", "skipped"}
           for item in trace["obligation_details"]):
        add("required_obligation", "evidence", "FAIL", "A required operation was skipped or failed.")

    expected_claims = {(name, index): item for name, value in row.values.items() if isinstance(value, list)
                       for index, item in enumerate(value)}
    expected_claims.update({(name, None): row.values[name] for name in ("case_id", "unallocated_budget_usd", "rationale")})
    seen = set()
    for claim in trace["claims"]:
        field = claim["output_field"], claim["array_position"]
        if (field in seen or field not in expected_claims or
                claim["value_digest"] != fingerprint(expected_claims.get(field))):
            add("claim_value", "reasoning", "FAIL", "Public claim has a duplicate or mismatched value binding.")
        seen.add(field)
        provenance = claim["provenance"]
        if not provenance:
            add("claim_provenance", "evidence", "FAIL", "Public claim lacks evidence provenance.")
        for link in provenance:
            if anchors.get(source_identity(link["source"])) != link or not set(link["event_ids"]) <= set(claim["event_ids"]):
                add("claim_provenance", "evidence", "FAIL", "Public claim points to unsupported evidence or events.")
        prov_identities = [source_identity(link["source"]) for link in provenance]
        if (set(claim["input_ids"]) != {_source_name(identity) for identity in prov_identities}
                or set(claim["event_ids"]) != {e for link in provenance for e in link["event_ids"]}
                or set(claim["source_dates"]) != {identity[2] for identity in prov_identities if identity[2]}):
            add("claim_inputs", "evidence", "FAIL", "The listed claim operands, dates or event IDs disagree with its provenance.")
    if seen != set(expected_claims):
        add("missing_claim", "reasoning", "FAIL", "Some public cells or entries are missing trace support.")
    allowed_names = {_source_name(identity) for identity in anchors}
    citations = trace["citations"]
    public_refs = row.values["evidence_refs_json"]
    if [(ref["source_id"], ref["detail"]) for ref in public_refs] != [
        (citation["source_id"], citation["detail"]) for citation in citations
    ] or any(ref["source_id"] not in allowed_names for ref in public_refs):
        add("public_citation", "evidence", "FAIL", "Published references disagree with admitted evidence.")

    for key in (*trace["selected_facts"], *trace["rejected_facts"]):
        if source_identity(key) not in anchors:
            add("authority_provenance", "evidence", "FAIL", "Authority selection refers to a source outside the evidence index.")
    for item in trace["facts"]:
        if item.get("selected") and source_identity(item["selected"]) not in anchors:
            add("authority_provenance", "evidence", "FAIL", "Chosen current fact lacks original evidence.")
    return allowed


def _reconcile(row, trace, request, add):
    budget = cents(request["budget_usd"])
    funded = dict(row.funding)
    actual_spent = sum(funded.values())
    if actual_spent + row.held != budget:
        add("budget_reconciliation", "budget", "FAIL",
            f"Original budget is {budget} cents. Public spending and held cash sum to {actual_spent + row.held}.")
    decision = trace["decisions"]
    portfolio = decision["portfolio"]
    totals = Counter()
    for entry in portfolio["lines"]:
        pair = entry["pair"]
        amount = entry["spend_cents"]
        if type(amount) is not int or amount <= 0:
            raise ArtifactError("invalid trace spend")
        totals[pair["scope_id"], pair["ad_id"]] += amount
    if (dict(totals) != funded or portfolio["held_cents"] != row.held or trace["held_cents"] != row.held
            or trace["hold"]["held_cents"] != row.held or trace["budget_cents"] != budget
            or (decision["status"] == "allocated") != bool(funded)):
        add("trace_reconciliation", "budget", "FAIL", "Public amounts, portfolio lines, held cash or decision status disagree.")
    if decision["objective"] != request["objective"] or trace["basis"]["objective"] != request["objective"]:
        add("objective_selection", "decision", "FAIL", "The stated decision objective differs from the original request.")


def _comparison_checks(case, row, trace, add):
    native = defaultdict(lambda: defaultdict(set))
    treatment = defaultdict(set)
    for item in case.assignments:
        native[item["comparison_id"]][item["arm_id"]].add(item["delivery_id"])
        treatment[item["comparison_id"]].add(item["changed_element"])
    previous = set()
    for item in row.values["comparisons_json"]:
        if (item.get("status") not in {"analyzed", "proposed"} or not isinstance(item.get("arms"), list)
                or len(set(item["arms"])) < 2 or not all(isinstance(item.get(k), list) for k in ("varied", "held_fixed"))):
            add("comparison_contract", "reasoning", "FAIL", "Comparison is missing distinct arms or treatment fields.")
            continue
        if item["status"] == "proposed":
            if item.get("comparison_id") is not None or not item.get("decision_rule"):
                add("test_switch_rule", "reasoning", "FAIL", "Proposed test needs a comparison rule and no assigned ID.")
            continue
        identifier = item["comparison_id"]
        if identifier in previous or not item.get("finding") or set(item["arms"]) != native[identifier].keys():
            add("comparison_arms", "evidence", "FAIL", "Analyzed comparison omits, repeats, or invents recorded arms.", (identifier,))
        previous.add(identifier)
        if re.search(r"\b(?:cta|call.to.action)\b", " ".join(treatment[identifier]), re.I) and re.search(
            r"\b(?:language alone|translation alone|solely attributable to (?:language|translation))\b", item["finding"], re.I,
        ):
            add("confounded_treatment", "reasoning", "FAIL", "A copy-language claim ignores another recorded treatment.", (identifier,))
    has_uncertainty = False
    for summary in trace["historical"]:
        identifier = summary["comparison_id"]
        declared = summary.get("treatment") or {}
        ads = {item["ad_id"]: item for item in case.ads}
        delivery_ads = {item["delivery_id"]: item["ad_id"] for item in case.deliveries}
        ctas = {
            " ".join((ads[delivery_ads[did]]["cta"] or "").casefold().split())
            for members in native[identifier].values() for did in members if did in delivery_ads
        }
        if declared.get("status") == "language_only" and len(ctas) > 1:
            add("confounded_treatment", "reasoning", "FAIL", "Catalog CTAs differ across the purported language-only arms.",
                (identifier,))
        if declared.get("status") not in {"language_only", "isolated", "package", "observed"}:
            has_uncertainty = True
        for arm in summary["arms"]:
            membership = [item["delivery"]["delivery_id"] for item in arm["deliveries"]]
            arm_id = arm["result"]["arm_id"]
            if len(membership) != len(set(membership)) or set(membership) != native[identifier].get(arm_id, set()):
                add("comparison_membership", "evidence", "FAIL", "Arm coverage differs from recorded assignment membership.",
                    (identifier, arm_id))
            primary_status = arm["result"].get("primary", {}).get("status")
            sec_statuses = [m.get("status") for m in arm["result"].get("secondary", ())]
            if primary_status not in {"confirmed"} or any(s not in {"confirmed"} for s in sec_statuses):
                has_uncertainty = True
    if previous and has_uncertainty:
        add("comparison_interpretation", "reasoning", "REVIEW",
            "Recorded arm membership was checked. Verify pooling, treatment controls and decision impact from the original design.",
            tuple(sorted(previous)))


def _creative_checks(root, case, trace, allowed, add):
    ads = {keys[0]: item for (table, keys), item in allowed.items() if table == "ads"}
    own_deliveries = {item["delivery_id"] for item in case.deliveries}
    needs_creative_review = False
    for record in trace["creative_records"]:
        selector = record["selector"]
        ad, did = selector["ad_id"], selector.get("delivery_id")
        asset = record.get("asset_digest")
        if record.get("uncertainty") or not record.get("observations"):
            needs_creative_review = True
        if ad not in ads:
            add("creative_scope", "evidence", "FAIL", "Creative observation is outside the case and authorized references.", (ad,))
            continue
        if asset is None:
            continue
        try:
            card = record["card"]
            catalog = replay_catalog_assets(root, ads[ad])
            if type(card) is not int or not 1 <= card <= len(catalog) or catalog[card - 1].digest != asset:
                raise ReplayInputError("catalog asset differs")
            if did in own_deliveries and record["crop"] is not None and record["view"] in {"served", "proposed"}:
                verify_crop_bounds(root, case, did, card, asset, record["view"], tuple(record["crop"]))
            if did in own_deliveries and record["reported_intervals"]:
                windows = tuple(tuple(pair) for pair in record["reported_intervals"])
                claims = []
                for obs in record["observations"]:
                    time = obs.get("presentation_time")
                    interval = obs.get("interval_ms")
                    if time and interval:
                        claims.append((time["numerator"], time["denominator"], tuple(interval)))
                verify_frame_bounds(root, case, did, card, asset, windows, tuple(claims))
        except (ReplayInputError, OSError, ValueError):
            add("creative_asset_or_bounds", "evidence", "FAIL", "Creative asset, crop or played range does not match original evidence.",
                tuple(value for value in (ad, did) if value))
    if trace["creative_records"] and needs_creative_review:
        add("creative_interpretation", "reasoning", "REVIEW",
            "Asset identities and applicable served geometry were checked. Material visual or copy interpretation needs review.")


def _test_checks(row, trace, request, add):
    proposals = [item for item in row.values["comparisons_json"] if item.get("status") == "proposed"]
    options = trace["tests"].get("options", [])
    spans = {source_identity(item["citation"]["source"]): item["citation"].get("span")
             for item in trace["evidence_index"]}
    if len(proposals) != len(options):
        add("test_coverage", "reasoning", "FAIL", "Proposed tests differ from the recorded test options.")
    for public, option in zip(proposals, options):
        terms, feasibility = option["terms"], option["feasibility"]
        arm_cost = [arm["price_cents"] if arm.get("price_cents") is not None else
                    arm["unit_price_cents"] * arm["sample"] if arm.get("unit_price_cents") is not None and arm.get("sample") else None
                    for arm in terms["arms"]]
        price = terms.get("total_price_cents")
        if price is None and None not in arm_cost and terms.get("setup_fee_cents") is not None:
            price = sum(arm_cost) + terms["setup_fee_cents"]
        if price is not None and feasibility.get("estimated_cost_cents") != price:
            add("test_quote", "reasoning", "FAIL", "Test quote omits or duplicates arm cost or setup.")
        fees = {
            cents(Decimal(match.replace(",", ""))) for source in terms.get("sources", [])
            for span in (spans.get(source_identity(source)),) if span
            for match in re.findall(r"(?:one-time |fixed )?(?:setup|production) fee(?: of| is|:)? "
                                    r"\$((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)",
                                    span["text"], re.I)
        }
        if len(fees) == 1 and terms.get("total_price_cents") is None and terms.get("setup_fee_cents") not in fees:
            add("test_setup_fee", "reasoning", "FAIL", "The source span states a one-time fee missing from the quote.")
        if (option.get("authorizes_spend", False) or feasibility["available_cents"] != row.held
                or public.get("available_for_test_usd") is not None and cents(public["available_for_test_usd"]) != row.held
                or public.get("estimated_cost_usd") is not None and (
                    cents(public["estimated_cost_usd"]) != feasibility.get("estimated_cost_cents")
                    or public.get("fits_budget") != feasibility.get("fits_budget"))):
            add("test_budget", "budget", "FAIL", "Proposed test changes the rollout balance or misreports price or available cash.")
        switch = terms["switch"]
        if any(switch[name] != request[other] for name, other in (
            ("objective", "objective"), ("event", "success_event"), ("secondary_metric", "secondary_metric"),
            ("secondary_operator", "secondary_operator"), ("secondary_limit_pct", "secondary_limit_pct"),
        )) or switch.get("require_settled", True) is not True:
            add("test_switch_rule", "reasoning", "FAIL", "Switch rule differs from the original objective, event or secondary condition.")
        if feasibility.get("status") == "feasible" and (
            terms.get("approval_pending") or terms.get("slot_available") is False or terms.get("placement_eligible") is False
            or feasibility.get("fits_budget") is False or feasibility.get("fits_deadline") is False
            or any(arm.get("unique_inventory") is not None and arm.get("sample") is not None
                   and arm["unique_inventory"] < arm["sample"] for arm in terms["arms"])
        ):
            add("test_unavailable", "decision", "FAIL", "Test is marked feasible despite an unmet approval, timing, cash or roster check.")
        if (terms.get("start_on") and terms.get("mode") in {"parallel", "sequential"} and terms.get("day_zero") is True
                and terms.get("setup_days") is not None and terms.get("reporting_days") is not None
                and all(arm.get("sample") and arm.get("daily_throughput") for arm in terms["arms"])):
            days = [-(-arm["sample"] // arm["daily_throughput"]) for arm in terms["arms"]]
            delivery_days = max(days) if terms["mode"] == "parallel" else sum(days)
            finish = date.fromisoformat(terms["start_on"]) + timedelta(
                days=terms["setup_days"] + delivery_days,
            )
            end = finish + timedelta(days=terms["reporting_days"])
            if feasibility.get("readout_on") is not None and feasibility["readout_on"] != end.isoformat():
                add("test_reporting_lag", "reasoning", "FAIL", "Reported readout disagrees with arm throughput and reporting lag.")
            if terms.get("readout_deadline") and public.get("fits_deadline") is not None and (
                public["fits_deadline"] != (end <= date.fromisoformat(terms["readout_deadline"]))
            ):
                add("test_deadline", "reasoning", "FAIL", "Test feasibility ignores the independently recomputed readout date.")
    if any(
        option.get("feasibility", {}).get("status") == "unresolved"
        or option.get("terms", {}).get("approval_pending")
        or option.get("issues")
        for option in options
    ) or (proposals and not options):
        add("test_terms_review", "reasoning", "REVIEW", "Compare the proposed controls and all quote assumptions with the original terms.")


def judge(root, case, row, envelope, run, brief, reader):
    findings = []

    def add(code, dimension, level, detail, sources=()):
        item = Finding(code, dimension, level, detail, tuple(sources))
        if item not in findings:
            findings.append(item)

    identifier = case.request.case_id
    observed, row_digest = None, None
    disposition = "technical_failure"
    try:
        request = request_payload(case.request)
        if envelope["integrity"] != fingerprint({key: value for key, value in envelope.items() if key != "integrity"}):
            add("envelope_digest", "integrity", "FAIL", "Case envelope differs from its recorded hash.")
        if envelope["kind"] == "failure":
            failure = envelope["failure"]
            binding = failure["key"]
            if (envelope["run"] != run or envelope["request_digest"] != fingerprint(request)
                    or any(binding.get(key) != request[key] for key in ("case_id", "campaign_id", "as_of"))):
                add("case_binding", "integrity", "FAIL", "Failure belongs to another request or run.")
            add("technical_failure", "integrity", "FAIL", "The producing run recorded a technical failure.")
        elif row is None:
            add("missing_output", "integrity", "FAIL", "The trace has no attributable public row.")
        else:
            trace = envelope["trace"]
            observed = trace["decisions"]["status"]
            row_digest = fingerprint(row.cells)
            allowed = _verify_trace(case, row, envelope, run, brief, reader, request, add)
            trace = trace | {"policy": POLICY_DEFAULTS | trace["policy"]}
            _reconcile(row, trace, request, add)
            operands = evaluate_metrics(case, row, trace, request, add)
            disposition = evaluate_booking(case, row, trace, request, operands, add)
            check_pending_bounds(case, row, request, add)
            _comparison_checks(case, row, trace, add)
            _creative_checks(root, case, trace, allowed, add)
            _test_checks(row, trace, request, add)
            if observed == "infeasible" and disposition == "acceptable_hold":
                disposition = "infeasible"
    except (ArtifactError, KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError, RecursionError):
        add("malformed_case", "integrity", "FAIL", "Case artifact lacks a well-formed required field or operand.")
        disposition = "technical_failure"
    if any(item.level == "FAIL" for item in findings):
        verdict = "FAIL"
        if disposition != "technical_failure":
            disposition = "incorrect_decision"
    elif findings or disposition == "review_required":
        verdict, disposition = "REVIEW", "review_required"
        if not findings:
            add("verification_incomplete", "decision", "REVIEW", "Independent optimality or authorization proof was incomplete.")
    else:
        verdict = "PASS"
        add("verified_evidence", "evidence", "PASS", "Original records and their dates match the admitted evidence.",
            tuple(item.native_key[0] for item in case.scopes))
        add("verified_reasoning", "reasoning", "PASS",
            "Checked settled outcomes and secondary counts under the applicable decision basis.")
        add("verified_decision", "decision", "PASS",
            f"Verified eligibility and alternatives. Funded {sum(amount for _, amount in row.funding)} cents and held {row.held}.",
            tuple(ad for (_, ad), _ in row.funding))
    return Verdict(identifier, verdict, disposition, observed, row_digest, tuple(findings))
