"""Select intact, source-backed excerpts for the versioned mapping prompt."""

import math
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from radar.analysis.card_stage import card_stage_weight
from radar.regulation.schemas import ClauseSearchHit

_PARAGRAPH = re.compile(r"\r?\n[ \t]*\r?\n+")
_EXCEPTION = re.compile(
    r"^(?:исключени\w*|за исключением|однако|это правило|данное (?:правило|требование)|"
    r"(?:правило|требование) не распространяется|except|however|unless|this rule)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_QUALIFIER = re.compile(
    r"^(?:исключени\w*|за исключением|однако|при этом|если|это правило|"
    r"except|however|unless|provided that|this rule)\b",
    re.IGNORECASE,
)
# Follow-up conditions cannot be separated from the sentence that identifies
# the addressee. Never use these lexical cues as a substitute for validation.
_FOLLOW_UP = re.compile(
    r"^(?:при (?:подготовке|составлении|социализации) ответ\w*|вам (?:должны|обязаны) ответить|(?:в )?сложн\w+ (?:случа|вопрос)\w*|"
    r"(?:в таком случае|в этом случае|при этом|в противном случае|кроме того, если)\b|"
    r"(?:с \d+ лет )?(?:они|она|оно|он) (?:мо(?:гут|жет)|обязан\w*|долж\w*|вправе)\b)",
    re.IGNORECASE,
)
_SCOPE_SIGNALS = {
    "issue": re.compile(
        r"\b(?:выда(?:ть|ч\w*|ют|ет)|оформ\w*|выпус[тк]\w*|эмисси\w*)\s+(?:\w+\s+){0,3}карт\w*\b"
    ),
    "filing": re.compile(
        r"\b(?:направ\w*|представ\w*|переда\w*|предостав\w*|отправ\w*)\b[^.!?]{0,130}"
        r"\b(?:реестр\w*|систем\w* учет\w*|отчет\w*|сведени\w+ о (?:\w+ ){0,2}карт\w*)"
    ),
    "appeal": re.compile(
        r"\b(?:обращени|жалоб|претензи|диспут|спорн\w+ (?:операци|списан|платеж)|"
        r"заявлени\w+ о несогласии|(?:утрат\w+|использовани\w+) [^.!?]{0,72}без согласи|"
        r"ответить в течение)\w*"
    ),
}
_DUTY = re.compile(
    r"\b(?:долж\w*|обязан\w*|необходим\w*|вправе|может|могут|следует|"
    r"запрещ\w*|провер\w+|регистри\w+|рассмотр\w+|услови\w+|согласи\w+)\b"
)
_SUBJECT = re.compile(
    r"\b(?:банк(?:и|ом|ам|ами)?(?! россии)|(?:финансов\w+|кредитн\w+) организаци\w+|оператор\w*)\b"
)


def _scope(text: str) -> set[str]:
    plain = text.casefold().replace("ё", "е")
    return {tag for tag, pattern in _SCOPE_SIGNALS.items() if pattern.search(plain)}


_MAX_QUOTE_CHARS = 2_000
_PER_CLAUSE = 3
_CLAUSE_BUDGET = 5_000
_LABEL_OVERHEAD = 12


@dataclass(frozen=True)
class EvidencePacket:
    publication: Mapping[str, str]
    clause: Mapping[str, Mapping[str, str]]
    hints: Mapping[str, Sequence[str]]


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    text: str
    terms: frozenset[str]
    required_context: bool = False


def _terms(text: str) -> frozenset[str]:
    # Lightweight prefix matching for word forms, used only to rank suggestions.
    return frozenset(word[:6] for word in _WORD.findall(text.casefold().replace("ё", "е")) if len(word) >= 4)


def _spans(
    text: str,
    split_sentences: Callable[[str], Sequence[str]],
    *,
    excluded: Callable[[str], bool],
    prioritize_obligations: bool = False,
    preserve_exceptions: bool = False,
) -> list[_Span]:
    spans: list[_Span] = []
    index = 0
    previous = None
    for paragraph in _PARAGRAPH.split(text):
        # Explicit exceptions may start a new paragraph in HTML or a PDF.
        if not preserve_exceptions or not _EXCEPTION.match(paragraph.lstrip()):
            previous = None
        for sentence in split_sentences(paragraph):
            cleaned = " ".join(sentence.split())
            if not cleaned:
                continue
            index += 1
            linked = (
                _QUALIFIER.match(cleaned)
                or (prioritize_obligations and _FOLLOW_UP.match(cleaned))
                or (preserve_exceptions and _EXCEPTION.match(cleaned))
            )
            if len(cleaned) > _MAX_QUOTE_CHARS or excluded(cleaned):
                if previous is not None and linked:
                    while spans and spans[-1].end == previous.end:
                        spans.pop()
                previous = None
                continue
            current = _Span(index, index, cleaned, _terms(cleaned))
            if previous is not None and linked:
                # A clear follow-up exception must travel with its preceding statement.
                while spans and spans[-1].end == previous.end:
                    spans.pop()
                combined = f"{previous.text} {cleaned}"
                previous = (
                    _Span(
                        previous.start, index, combined, previous.terms | current.terms, required_context=True
                    )
                    if len(combined) <= _MAX_QUOTE_CHARS
                    else None
                )
                if previous is not None:
                    spans.append(previous)
                continue
            spans.append(current)
            if (
                previous is not None
                and previous.start == previous.end
                and len(previous.text) + len(cleaned) + 1 <= _MAX_QUOTE_CHARS
            ):
                spans.append(
                    _Span(previous.start, index, f"{previous.text} {cleaned}", previous.terms | current.terms)
                )
            previous = current
    by_text: dict[str, _Span] = {}
    for span in spans:
        by_text.setdefault(span.text, span)
    return list(by_text.values())


def _weights(spans: Sequence[_Span]) -> dict[str, float]:
    singles = [span for span in spans if span.start == span.end or span.required_context]
    counts = Counter(term for span in singles for term in span.terms)
    return {term: math.log((len(singles) + 1) / (count + 1)) + 1 for term, count in counts.items()}


def _rank(
    spans: Sequence[_Span],
    primary: frozenset[str],
    secondary: frozenset[str],
    weights: Mapping[str, float],
    *,
    scope: set[str] | None = None,
    card_stage: bool = False,
    precontract_disclosure: bool = False,
) -> list[_Span]:
    def score(span: _Span) -> float:
        bonus = 0.0
        if scope and scope.intersection(_scope(span.text)):
            # Match action families even when inflection or a different actor's
            # wording hides lexical overlap. Prefer explicit conditions to statistics.
            plain = span.text.casefold().replace("ё", "е")
            bonus = 7.0 + 7.0 * bool(_DUTY.search(plain)) + 4.0 * bool(_SUBJECT.search(plain))
            if re.search(r"\b(?:ваш\w* обращени\w*|рассмотрели|сообщаем|выросли|снизились)\b", plain):
                bonus *= 0.15
            elif re.search(
                r"\b(?:при подготовке|необходимо|должны ответить|учитывайте|подготовки ответа)\b", plain
            ):
                bonus += 15.0
        if card_stage and scope and "issue" in scope:
            bonus += card_stage_weight(span.text, precontract_disclosure=precontract_disclosure)
        return (
            bonus
            + sum(weights.get(term, 1.0) * 2 for term in sorted(span.terms & primary))
            + sum(weights.get(term, 1.0) for term in sorted(span.terms & secondary))
        ) / (len(span.terms) + 1) ** 0.4

    scored = [(score(span), span) for span in spans]
    ranked = sorted(scored, key=lambda pair: (-pair[0], len(pair[1].text), pair[1].start))
    return [span for value, span in ranked if value > 0]


def _diverse(spans: Sequence[_Span], limit: int, *, max_chars: int) -> list[_Span]:
    result: list[_Span] = []
    for span in spans:
        if len(span.text) + _LABEL_OVERHEAD > max_chars:
            continue
        if all(span.end < old.start or old.end < span.start for old in result):
            result.append(span)
            if len(result) == limit:
                break
    return result


def _label(spans: Sequence[_Span], prefix: str) -> dict[_Span, str]:
    return {
        span: f"{prefix}{number}"
        for number, span in enumerate(sorted(spans, key=lambda item: (item.start, item.end)), 1)
    }


def _add(target: list[_Span], offered: Sequence[_Span], budget: int, *, allow_pairs: bool) -> int:
    picked_text = {span.text for span in target}
    for span in offered:
        if span.text in picked_text or (
            not allow_pairs and span.start != span.end and not span.required_context
        ):
            continue
        cost = len(span.text) + _LABEL_OVERHEAD
        if cost <= budget:
            target.append(span)
            picked_text.add(span.text)
            budget -= cost
    return budget


def build_evidence_packet(
    text: str,
    title: str,
    candidates: Sequence[ClauseSearchHit],
    *,
    max_chars: int,
    split_sentences: Callable[[str], Sequence[str]],
    prioritize_obligations: bool = False,
    preserve_exceptions: bool = False,
    prioritize_card_stage: bool = False,
    precontract_disclosure: bool = False,
) -> EvidencePacket:
    """Reserve room across clauses, then fill remaining room in source order.

    Select complete sentences, retaining any linked exceptions.
    Ranking never establishes applicability, proof of a match, or a recommendation.
    """
    heading = title.casefold().rstrip(".!?")
    spans = _spans(
        text,
        split_sentences,
        excluded=lambda quote: "?" in quote or quote.casefold().rstrip(".!?") == heading,
        prioritize_obligations=prioritize_obligations,
        preserve_exceptions=preserve_exceptions,
    )
    weights = _weights(spans)
    ranked_by_clause = {
        clause.clause_id: _diverse(
            _rank(
                spans,
                _terms(clause.process),
                _terms(clause.text),
                weights,
                scope=_scope(f"{clause.process} {clause.text}") if prioritize_obligations else None,
                card_stage=prioritize_card_stage,
                precontract_disclosure=precontract_disclosure,
            ),
            _PER_CLAUSE,
            max_chars=max_chars,
        )
        for clause in candidates
    }

    picked: list[_Span] = []
    remaining = max_chars
    # First eligible excerpt for each clause before second/third choices.
    for index in range(_PER_CLAUSE):
        offered = [rank[index] for rank in ranked_by_clause.values() if index < len(rank)]
        remaining = _add(picked, offered, remaining, allow_pairs=True)
    _add(picked, spans, remaining, allow_pairs=False)

    labels = _label(picked, "P")
    publication = {code: span.text for span, code in labels.items()}
    hints = {
        clause_id: tuple(labels[span] for span in ranked if span in labels)
        for clause_id, ranked in ranked_by_clause.items()
    }
    clause_parts: dict[str, dict[str, str]] = {}
    next_ref = 1
    for clause in candidates:
        clause_spans = _spans(
            clause.text,
            split_sentences,
            excluded=lambda quote: False,
            prioritize_obligations=prioritize_obligations,
            preserve_exceptions=preserve_exceptions,
        )
        suggested_terms = _terms(" ".join(publication[ref] for ref in hints[clause.clause_id]))
        ordered = _rank(clause_spans, suggested_terms, _terms(clause.process), _weights(clause_spans))
        best = _diverse(ordered, _PER_CLAUSE, max_chars=_CLAUSE_BUDGET)
        selected: list[_Span] = []
        clause_budget = _add(selected, best, _CLAUSE_BUDGET, allow_pairs=True)
        _add(selected, clause_spans, clause_budget, allow_pairs=False)
        ordered_parts = _label(selected, "R")
        if prioritize_obligations:
            # Local R1/R2 in every clause can silently turn a wrong-clause code
            # into a valid excerpt. v9 labels are unique over the entire packet.
            ordered_parts = {span: f"R{i}" for i, span in enumerate(ordered_parts, next_ref)}
            next_ref += len(ordered_parts)
        clause_parts[clause.clause_id] = {code: span.text for span, code in ordered_parts.items()}
    return EvidencePacket(publication, clause_parts, hints)
