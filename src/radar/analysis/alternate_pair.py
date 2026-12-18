"""A different checked P/R pair for one model-nominated process, for review only."""

import itertools
import re
from collections.abc import Sequence

from radar.analysis.card_stage import confirmed_card_stage
from radar.analysis.client_conditions import is_only_fraud_attributed
from radar.analysis.evidence import EvidencePacket
from radar.analysis.prompts import (
    ALTERNATE_PAIR_PROMPT_VERSION,
    ALTERNATE_PAIR_PROMPT_VERSIONS,
    SCOPE_DISCLOSURE_PROMPT_VERSIONS,
)
from radar.analysis.recovery import ConditionReview
from radar.analysis.schemas import (
    ClauseMatch,
    IndependentEvidence,
    MappingDraft,
    PublicationInput,
    RejectedMatch,
)
from radar.analysis.validator import NEUTRAL_REVIEW_ACTION, validate_mapping
from radar.regulation.schemas import RegulationVersion

# A limited two-step customer complaint: report an unauthorized operation to
# the issuing bank, then the operator handles that same complaint.
_UNAUTHORIZED = re.compile(r"\bнесанкционированн\w+ (?:карточн\w+ )?операци\w*\b")
_BANK_RECEIVES = re.compile(r"\bобратиться в банк(?:-эмитент|\b(?! россии))")
_DISPUTE_REPORT = re.compile(r"\bзаявлени\w+ о несогласии (?:с |по )[^.!?;]{1,60}\bопераци\w*\b")
_HANDLING = re.compile(
    r"\bоператор по переводу денежных средств обязан рассмотреть (?:это|указанное) заявлени\w*\b"
)
_INNER_DISPUTE = re.compile(r"\b(?:спорн\w+|несанкционированн\w+) (?:операци\w*|списани\w*)\b")
_INNER_ACT = re.compile(r"\b(?:регистр\w*|принима\w*|рассматрива\w*|обрабатыва\w*)\b")
_EXCLUSION = re.compile(r"\b(?:не обязан|не требуется|сотрудни\w* полиции|мошенник\w+ утвержда\w*)\b")
_MAX_REJECTED = 4
_MAX_RULE_REFS = 4
_MAX_SOURCE_REFS = 3


def _plain(s: str) -> str:
    return " ".join(s.casefold().replace("ё", "е").split())


def _strong_reason(source: str, rule: str, *, version: str = ALTERNATE_PAIR_PROMPT_VERSION) -> str | None:
    if card_reason := confirmed_card_stage(
        source, rule, precontract_disclosure=version in SCOPE_DISCLOSURE_PROMPT_VERSIONS
    ):
        return card_reason
    p, r = _plain(source), _plain(rule)
    if "?" in p or _EXCLUSION.search(p) or not (_INNER_DISPUTE.search(r) and _INNER_ACT.search(r)):
        return None
    statements = re.split(r"(?<=[.!?;])\s+", p)
    for first, second in itertools.pairwise(statements):
        if (
            _UNAUTHORIZED.search(first)
            and _BANK_RECEIVES.search(first)
            and _DISPUTE_REPORT.search(first)
            and _HANDLING.search(second)
        ):
            return "В одной выдержке связаны обращение в банк по спорной операции и рассмотрение того же заявления."
    return None


def _process_only(rejected: Sequence[RejectedMatch], clause_id: str) -> bool:
    prefix = f"Пункт '{clause_id}'. В выдержке из публикации не подтверждён процесс «"
    errors = [x.reason for x in rejected if x.clause_id == clause_id]
    return bool(errors) and all(reason.startswith(prefix) for reason in errors)


def _validate(
    clause_id: str,
    p: str,
    r: str,
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    packet: EvidencePacket,
    version: str,
):
    rule = regulation_version.get_clause(clause_id)
    pub_part = packet.publication.get(p)
    clause_part = packet.clause.get(clause_id, {}).get(r)
    if rule is None or not pub_part or not clause_part:
        return None
    draft = MappingDraft(
        decision="needs_review",
        summary="Сверка пары цитат.",
        matches=(
            ClauseMatch(
                clause_id=clause_id,
                process=rule.process,
                publication_quote=pub_part,
                clause_quote=clause_part,
                action=NEUTRAL_REVIEW_ACTION,
            ),
        ),
    )
    return validate_mapping(
        draft,
        publication=publication,
        regulation_version=regulation_version,
        candidate_clause_ids={clause_id},
        prompt_version=version,
        allowed_publication_quotes=packet.publication.values(),
        allowed_clause_quotes={clause_id: packet.clause[clause_id].values()},
    )


def verify_alternate_pair(
    proof: IndependentEvidence,
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    packet: EvidencePacket,
    rejected: Sequence[RejectedMatch],
    version: str = ALTERNATE_PAIR_PROMPT_VERSION,
) -> ConditionReview | None:
    if (
        version not in ALTERNATE_PAIR_PROMPT_VERSIONS
        or proof.method != "alternate_process"
        or not (1 <= len(proof.rejected_refs) <= _MAX_REJECTED)
        or len(set(proof.rejected_refs)) != len(proof.rejected_refs)
        or not _process_only(rejected, proof.clause_id)
        or proof.publication_ref not in packet.hints.get(proof.clause_id, ())[:_MAX_SOURCE_REFS]
    ):
        return None
    p = packet.publication.get(proof.publication_ref)
    r = packet.clause.get(proof.clause_id, {}).get(proof.clause_ref)
    if (
        not p
        or not r
        or not (reason := _strong_reason(p, r, version=version))
        or is_only_fraud_attributed(publication.text, p)
    ):
        return None
    args = {
        "publication": publication,
        "regulation_version": regulation_version,
        "packet": packet,
        "version": version,
    }
    for pp, rr in proof.rejected_refs:
        if packet.publication.get(pp) == p:
            return None
        refusal = _validate(proof.clause_id, pp, rr, **args)
        if refusal is None or refusal.matches or not _process_only(refusal.rejected_matches, proof.clause_id):
            return None
    checked = _validate(proof.clause_id, proof.publication_ref, proof.clause_ref, **args)
    if (
        checked is None
        or checked.decision != "needs_review"
        or len(checked.matches) != 1
        or checked.rejected_matches
    ):
        return None
    return ConditionReview(proof, checked.matches[0], reason)


def recover_alternate_pair(
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    packet: EvidencePacket,
    primary_matches: Sequence[ClauseMatch],
    rejected: Sequence[RejectedMatch],
    version: str = ALTERNATE_PAIR_PROMPT_VERSION,
) -> ConditionReview | None:
    recovered = []
    for clause_id, parts in packet.clause.items():
        if not _process_only(rejected, clause_id):
            continue
        p_inv = {text: ref for ref, text in packet.publication.items()}
        r_inv = {text: ref for ref, text in parts.items()}
        old = [
            (p_inv.get(m.publication_quote), r_inv.get(m.clause_quote))
            for m in primary_matches
            if m.clause_id == clause_id
        ]
        if not old or len(old) > _MAX_REJECTED or any(not p or not r for p, r in old):
            continue
        rejected_refs = tuple(dict.fromkeys((p, r) for p, r in old if p and r))
        for p in packet.hints.get(clause_id, ())[:_MAX_SOURCE_REFS]:
            for r in tuple(parts)[:_MAX_RULE_REFS]:
                candidate = verify_alternate_pair(
                    IndependentEvidence(clause_id, p, r, "alternate_process", rejected_refs),
                    publication=publication,
                    regulation_version=regulation_version,
                    packet=packet,
                    rejected=rejected,
                    version=version,
                )
                if candidate:
                    recovered.append(candidate)
                    break
            else:
                continue
            break
        # Never choose between different clauses on the strength of a fallback.
        if len(recovered) > 1:
            return None
    return recovered[0] if recovered else None
