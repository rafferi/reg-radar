"""Conservative recovery of one client-side condition, wholly inside the exact mapper packet."""

from collections.abc import Sequence
from typing import NamedTuple

from radar.analysis.client_conditions import client_condition_recovery_reason
from radar.analysis.evidence import EvidencePacket
from radar.analysis.prompts import INDEPENDENT_EVIDENCE_PROMPT_VERSION
from radar.analysis.schemas import (
    ClauseMatch,
    IndependentEvidence,
    MappingDraft,
    PublicationInput,
)
from radar.analysis.validator import validate_mapping
from radar.regulation.schemas import RegulationVersion


class ConditionReview(NamedTuple):
    evidence: IndependentEvidence
    match: ClauseMatch
    reason: str


def verify_condition_review(
    refs: IndependentEvidence,
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    packet: EvidencePacket,
) -> ConditionReview | None:
    rule = regulation_version.get_clause(refs.clause_id)
    context = packet.clause.get(refs.clause_id, {})
    pub_text = packet.publication.get(refs.publication_ref)
    clause_text = context.get(refs.clause_ref)
    if (
        rule is None
        or not pub_text
        or not clause_text
        or refs.publication_ref not in packet.hints.get(refs.clause_id, ())
    ):
        return None
    reason = client_condition_recovery_reason(pub_text, clause_text, rule.text)
    if reason is None:
        return None

    # Passing the complete pair through the same validator retains exact membership,
    # source quote, actor/operation and recommendation checks. This never promotes a card.
    proposed = ClauseMatch(
        clause_id=rule.clause_id,
        process=rule.process,
        publication_quote=pub_text,
        clause_quote=clause_text,
        action="Проверить применимость условия.",
    )
    outcome = validate_mapping(
        MappingDraft(decision="needs_review", summary="Проверка условия", matches=(proposed,)),
        publication=publication,
        regulation_version=regulation_version,
        candidate_clause_ids={rule.clause_id},
        prompt_version=INDEPENDENT_EVIDENCE_PROMPT_VERSION,
        client_condition_recovery=True,
        allowed_publication_quotes=packet.publication.values(),
        allowed_clause_quotes={rule.clause_id: context.values()},
    )
    if outcome.decision != "needs_review" or len(outcome.matches) != 1:
        return None
    return ConditionReview(refs, outcome.matches[0], reason)


def recover_one_condition(
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    packet: EvidencePacket,
    primary_matches: Sequence[ClauseMatch],
) -> ConditionReview | None:
    """Try bounded ranked excerpts for the already retrieved clauses; no extra model call."""
    seen = {(m.clause_id, m.publication_quote, m.clause_quote) for m in primary_matches}
    for clause_id, parts in packet.clause.items():
        for p_ref in packet.hints.get(clause_id, ()):
            for r_ref, r_text in parts.items():
                if (clause_id, packet.publication[p_ref], r_text) in seen:
                    # Don't reinterpret the identical rejected proposal as independent evidence.
                    continue
                result = verify_condition_review(
                    IndependentEvidence(clause_id, p_ref, r_ref),
                    publication=publication,
                    regulation_version=regulation_version,
                    packet=packet,
                )
                if result is not None:
                    return result
    return None
