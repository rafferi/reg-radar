from evaluation.evaluate import run, score


def test_missed_alert_and_empty_denominators():
    assert score([])["precision"] is None
    assert score([])["verified"] is None
    row = score([dict(expected="needs_review", decision=None),
                 dict(expected="relevant", decision="needs_review", quotes=[True, False]),
                 dict(expected="irrelevant", decision="relevant")])
    assert (row["tp"], row["fp"], row["fn"], row["failures"]) == (1, 1, 1, 1)
    assert row["verified"] == row["precision"] == 0.5


def test_offline_evaluation():
    report = run()
    assert report["ai"] is report["ai_clause_recall"] is None
    assert len(report["search"]) == 10
    parser = report["parser"]
    assert parser["extracted"] == parser["documents"] == parser["unchanged"] == 15
    assert parser["revisions"] == 16 and parser["update"] == "new_revision"
    assert 0 <= report["recall_at_1"] <= report["recall_at_5"] <= 1


def test_page_chrome_is_not_a_publication_attachment():
    from radar.ingest.cbr import _extract_pdf_attachment_urls

    html = """
    <nav><a href="/shared.pdf">Справка</a></nav>
    <main><a href="/report.pdf">Приложение</a></main>
    <footer><a href="/other.pdf">Документы сайта</a></footer>
    """
    assert _extract_pdf_attachment_urls(html, "https://www.cbr.ru/press/event?id=1") == [
        "https://www.cbr.ru/report.pdf"
    ]
