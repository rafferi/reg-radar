"""A recovery uses one different, explicitly supported pair, never a fabricated clause."""

from types import SimpleNamespace

import pytest

from radar.analysis.alternate_pair import recover_alternate_pair, verify_alternate_pair
from radar.analysis.evidence import EvidencePacket
from radar.analysis.schemas import ClauseMatch, IndependentEvidence, PublicationInput, RejectedMatch
from radar.analysis.validator import NEUTRAL_REVIEW_ACTION
from radar.regulation.schemas import Clause
from test_v11_client_conditions import CARD, CLAIM
from test_v15_card_stage import DOCUMENTS, REMOTE

WRONG = "На встрече обсудили итоги заседания рабочей группы."
DISPUTE = ("В случае совершения несанкционированной операции клиенту необходимо обратиться в банк-эмитент "
           "и написать заявление о несогласии с проведенной операцией. Оператор по переводу денежных средств "
           "обязан рассмотреть это заявление и предоставить клиенту информацию о результатах.")
P = "P1"
R = "R1"


def setup(strong=DOCUMENTS, rule=CARD, *, body=None, hints=("P2",), rejected_reason=None, primary=WRONG):
    clause = Clause(clause_id="7.1",process="Учебный процесс",text=rule)
    pub = PublicationInput(publication_id="test-alt",title="Учебная публикация",
        text=body if body is not None else f"{WRONG}\n\n{strong}",source="cbr",source_url="https://example.org/reg")
    version=SimpleNamespace(version="training",get_clause=lambda k:clause if k == "7.1" else None)
    packet=EvidencePacket(publication={P:WRONG,"P2":strong},clause={"7.1":{R:rule}},hints={"7.1":hints})
    match=ClauseMatch(clause_id="7.1",process=clause.process,publication_quote=primary,
                      clause_quote=rule,action="Сверить применимость.")
    rejected=(RejectedMatch(clause_id="7.1",reason=rejected_reason or
               "Пункт '7.1'. В выдержке из публикации не подтверждён процесс «учебный»."),)
    return dict(publication=pub,regulation_version=version,packet=packet,rejected=rejected), match


@pytest.mark.parametrize(("strong","rule"), [(DOCUMENTS,CARD),(REMOTE,CARD),(DISPUTE,CLAIM)])
def test_recovery_keeps_exact_pair_as_review_and_revalidates_primary_refusal(strong,rule):
    args,match=setup(strong,rule)
    result=recover_alternate_pair(primary_matches=(match,),**args)
    assert result and result.evidence.method == "alternate_process"
    assert result.evidence.rejected_refs == ((P,R),)
    assert result.match.publication_quote==strong and result.match.clause_quote==rule
    assert result.match.action==NEUTRAL_REVIEW_ACTION
    assert verify_alternate_pair(result.evidence,**args)==result


@pytest.mark.parametrize("kwargs",[
    {"body": WRONG + "\n\n" + DOCUMENTS.replace("посредника","агента")},
    {"strong": "Таблица 2 Стоимость выпуска банковской карты."},
    {"strong": DOCUMENTS, "rule": CLAIM},
    {"strong": DISPUTE.replace("в банк-эмитент","в Банк России"),"rule":CLAIM},
    {"strong": DISPUTE.replace("обязан рассмотреть","не обязан рассмотреть"),"rule":CLAIM},
    {"strong": DISPUTE.replace("это заявление","другое заявление"),"rule":CLAIM},
    {"hints": ("P1",)},
    {"primary": "?"},
    {"rejected_reason": "Цитата не подтверждается."},
])
def test_no_recovery_for_unproven_cross_actor_or_unrelated_candidates(kwargs):
    args,match=setup(**kwargs)
    assert recover_alternate_pair(primary_matches=(match,),**args) is None


def test_recovery_requires_an_actual_model_proposal_and_a_different_excerpt():
    args,match=setup()
    assert recover_alternate_pair(primary_matches=(),**args) is None
    assert verify_alternate_pair(IndependentEvidence("7.1","P2",R,"alternate_process",(("P2",R),)),**args) is None
    assert verify_alternate_pair(IndependentEvidence("7.1","P2",R,"alternate_process",(("P9",R),)),**args) is None
