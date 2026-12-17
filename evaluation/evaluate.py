"""python -m evaluation.evaluate [--onnx] [--live-ai] [--live-cbr]"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import httpx

from radar.analysis import AnalysisService, CompanyProfile, GigaChatLLM, PublicationInput
from radar.analysis.validator import quote_exists_in_source
from radar.core.config import Settings
from radar.ingest.cbr import CbrAdapter
from radar.ingest.service import IngestService
from radar.ingest.storage import FileArtifactStore, PublicationRepository
from radar.regulation import LocalHashEmbedder, LocalOnnxEmbedder, RegulationStore

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
VERSION = "training-credit-v1"
KEYWORDS = ("кредит", "выгруз", "отчёт", "реестр", "договор")
ALERT = {"relevant", "needs_review"}


def ratio(n, d):
    return n / d if d else None


def score(rows):
    tp = fp = fn = correct = reviews = failures = 0
    for row in rows:
        expected, actual = row["expected"], row["decision"]
        tp += expected in ALERT and actual in ALERT
        fp += expected not in ALERT and actual in ALERT
        fn += expected in ALERT and actual not in ALERT
        correct += expected == actual
        reviews += actual == "needs_review"
        failures += actual is None
    checks = [ok for row in rows for ok in row.get("quotes", [])]
    return dict(tp=tp, fp=fp, fn=fn, precision=ratio(tp, tp+fp),
                exact_accuracy=ratio(correct, len(rows)), manual=reviews, failures=failures,
                quote_pairs=len(checks), verified=ratio(sum(checks), len(checks)))


def ingest(dataset, live):
    pages = {f"https://www.cbr.ru/na/{9000+i}": x["text"] for i, x in enumerate(dataset) if x["text"]}

    def respond(request):
        body = escape(pages[str(request.url)])
        return httpx.Response(200, html=f"<html><body><main><h1>Учебный документ</h1><p>{body}</p></main></body></html>")

    with TemporaryDirectory() as tmp, httpx.Client(transport=httpx.MockTransport(respond)) as client:
        repo = PublicationRepository("sqlite:///" + (Path(tmp) / "test.db").as_posix())
        repo.init_db()
        try:
            service = IngestService(adapter=CbrAdapter(http_client=client), repository=repo,
                                    artifact_store=FileArtifactStore(Path(tmp) / "raw"))
            first = [service.ingest_url(url) for url in pages]
            repeats = [service.ingest_url(url)[0].outcome for url in pages]
            url = next(iter(pages))
            pages[url] += " Новая редакция."
            update = service.ingest_url(url)[0]
            result = dict(mode="synthetic_html", documents=repo.count_publications(),
                          extracted=sum(pages[r.canonical_url].removesuffix(" Новая редакция.") in
                                        r.revisions[0].extracted_text for _, r in first),
                          unchanged=repeats.count("unchanged"), update=update.outcome,
                          revisions=repo.count_revisions())
        finally:
            repo.close()
    if live:
        result["live"] = []
        for item in json.loads((EX / "evaluation/publications.json").read_bytes())["sources"]:
            try:
                with CbrAdapter(ca_bundle=Settings().cbr_ca_bundle or True) as adapter:
                    doc = adapter.fetch_publication(item["url"])
                    row = dict(status=doc.extraction_status, chars=len(doc.extracted_text),
                               title=doc.title, date=str(doc.published_on),
                               attachments=[a.filename for a in doc.attachments],
                               html_chars=len(doc.extracted_text.split("[Вложение:")[0]),
                               has_body=("кредитован" if item["id"] == "cbr-33021" else "датасет") in doc.extracted_text.lower(),
                               preview=" ".join(doc.extracted_text.split())[:120],
                               title_offset=doc.extracted_text.find(doc.title),
                               markers=[s for s in ("Что вы хотите найти", "Карта сайта", "Обратная связь",
                                                    "Интернет-приемная") if s in doc.extracted_text])
            except Exception as exc:
                row = dict(status="failed", error=type(exc).__name__)
            result["live"].append(dict(url=item["url"], **row))
    return result


def run(onnx=False, live_ai=False, live_cbr=False):
    raw = (ROOT / "evaluation/dataset.json").read_bytes()
    data = json.loads(raw)
    if live_ai and not Settings().credentials:
        raise ValueError("Для --live-ai нужен GIGACHAT_CREDENTIALS")
    profile = CompanyProfile.model_validate_json((EX / "company-profile.json").read_bytes())
    md = (EX / "regulation-v1.md").read_text(encoding="utf8")
    embedder = LocalOnnxEmbedder() if onnx else LocalHashEmbedder()
    store = RegulationStore.in_memory(embedder=embedder)
    start = perf_counter()
    store.upload_markdown(md, version=VERSION)
    index_ms = round((perf_counter()-start)*1000, 2)
    ai = AnalysisService(regulation_store=store, llm=GigaChatLLM()) if live_ai else None
    baseline, searches, predictions = [], [], []
    for case in data:
        text = case["text"]
        base = dict(id=case["id"], expected=case["expected"])
        alert = any(k in text.lower() for k in KEYWORDS)
        baseline.append(dict(**base, decision="relevant" if alert else "irrelevant"))
        if case["clauses"]:
            hits = [h.clause_id for h in store.search(text, version=VERSION, top_k=5)]
            searches.append(dict(id=case["id"], expected=case["clauses"], hits=hits))
        if ai:
            pub = PublicationInput(publication_id=case["id"], title="Учебное сообщение",
                                   source="training", source_url="https://example.org/"+case["id"],
                                   text=text, extraction_status="ok" if text else "needs_review")
            start = perf_counter()
            out = ai.analyze(pub, profile=profile, regulation_version=VERSION)
            checks = []
            for match in out.matches:
                clause = store.get_clause(VERSION, match.clause_id)
                checks.append(bool(clause and quote_exists_in_source(match.clause_quote, clause.text)
                                   and quote_exists_in_source(match.publication_quote, text)))
            predictions.append(dict(**base, decision=out.decision, status=out.processing_status,
                                    model=out.model, prompt=out.prompt_version, quotes=checks,
                                    ms=round((perf_counter()-start)*1000, 2),
                                    matches=[m.clause_id for m in out.matches]))
    def recall(rows, k):
        return ratio(sum(len(set(r["expected"]) & set(r["hits"][:k])) for r in rows),
                     sum(len(r["expected"]) for r in rows))
    final = [dict(expected=c["clauses"], hits=p["matches"]) for c, p in zip(data, predictions)]
    return dict(created=datetime.now(timezone.utc).isoformat(), dataset="synthetic-development",
                sha256=hashlib.sha256(raw).hexdigest(), regulation=VERSION, embedder=embedder.model_name,
                index_ms=index_ms, parser=ingest(data, live_cbr), keyword=score(baseline),
                keyword_rows=baseline, search=searches, recall_at_1=recall(searches, 1),
                recall_at_5=recall(searches, 5), ai=score(predictions) if ai else None,
                ai_clause_recall=recall(final, None), predictions=predictions)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for option in ("--onnx", "--live-ai", "--live-cbr"):
        cli.add_argument(option, action="store_true")
    cli.add_argument("--output", type=Path, default=ROOT / "data/local/evaluation/results.json")
    args = cli.parse_args()
    result = run(args.onnx, args.live_ai, args.live_cbr)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print("retrieval", result["embedder"], result["recall_at_1"], result["recall_at_5"], result["index_ms"])
    print(args.output, result["parser"], result["keyword"], result["recall_at_1"], result["recall_at_5"], result["ai"])
