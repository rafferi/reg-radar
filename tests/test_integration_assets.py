import json
import logging
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator, ValidationError
from pydantic import ValidationError as SettingsError

from radar.analysis.schemas import CompanyProfile, PublicationInput
from radar.core.config import Settings
from radar.core.logging import configure_logging, operation
from radar.regulation.parser import parse_regulation_markdown

ROOT = Path(__file__).resolve().parents[1]


def test_settings_precedence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path(".env").write_text("PARSER_TIMEOUT=7\nGIGACHAT_CREDENTIALS=hidden-secret\n")
    monkeypatch.delenv("GIGACHAT_CREDENTIALS", raising=False)
    monkeypatch.delenv("PARSER_TIMEOUT", raising=False)
    assert Settings().parser_timeout == 7
    assert "hidden-secret" not in repr(Settings())
    monkeypatch.setenv("PARSER_TIMEOUT", "4")
    assert Settings().parser_timeout == 4
    monkeypatch.setenv("PARSER_TIMEOUT", "0")
    with pytest.raises(SettingsError):
        Settings()


def test_log_redaction_and_retry(tmp_path, monkeypatch, capsys):
    settings = Settings(_env_file=None, radar_log_file=True, radar_data_dir=tmp_path,
                        gigachat_credentials="hidden-secret")
    logger = logging.getLogger("radar")
    monkeypatch.setattr(logger, "handlers", [])
    monkeypatch.setattr(logger, "propagate", logger.propagate)
    old_level = logger.level
    try:
        configure_logging(settings)
        configure_logging(settings)
        with pytest.raises(ValueError):
            with operation("test", "id42") as log:
                log.info("hidden-secret Bearer private-value password=secret-pass")
                raise ValueError("private exception text")
        for text in (capsys.readouterr().err, (tmp_path / "logs/radar.log").read_text(encoding="utf8")):
            assert text.count("start publication_id=id42") == 1
            assert "error=ValueError" in text and "elapsed_ms=" in text
            assert all(s not in text for s in ("hidden-secret", "private-value", "secret-pass", "private exception"))
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.setLevel(old_level)


def test_demo_versions_and_inputs():
    base = ROOT / "examples"
    CompanyProfile.model_validate_json((base / "company-profile.json").read_bytes())
    versions = []
    for version in ("v1", "v2"):
        clauses = parse_regulation_markdown((base / f"regulation-{version}.md").read_text(encoding="utf8"))
        versions.append({c.clause_id: c.text for c in clauses})
    a, b = versions
    assert len(a) == 15 and a.keys() == b.keys()
    assert [k for k in a if a[k] != b[k]] == ["4.2"]
    inputs = json.loads((base / "evaluation/publications.json").read_bytes())
    expected = json.loads((base / "evaluation/expected-results.json").read_bytes())
    ids = {PublicationInput.model_validate(row).publication_id for row in inputs["synthetic"]}
    assert ids | {s["id"] for s in inputs["sources"]} == set(expected)
    for decision, clauses in expected.values():
        assert decision in {"relevant", "irrelevant", "needs_review"}
        assert set(clauses) <= a.keys()


def test_api_contract():
    doc = yaml.safe_load((ROOT / "docs/api/openapi.yaml").read_text(encoding="utf8"))
    schemas = doc["components"]["schemas"]
    operations = [op["operationId"] for path in doc["paths"].values() for op in path.values()]
    assert len(operations) == len(set(operations)) == 14
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)
    for line in json.dumps(doc).split("#/components/schemas/")[1:]:
        assert line.split('"')[0] in schemas
    validator = Draft202012Validator({"components": doc["components"], **schemas["Publication"]})
    row = dict(id="cbr-1", revision=1, title="Пример", source="cbr", source_name="Банк России",
               source_url="https://www.cbr.ru/", published_on=None, processing_status="pending",
               decision=None, summary=None, topic=None, reason=None, regulation_version=None, matches=[])
    validator.validate(row)
    with pytest.raises(ValidationError):
        validator.validate(dict(row, decision="relevant"))
    validator.validate(dict(row, processing_status="completed", decision="needs_review", reason="Проверить PDF"))
    with pytest.raises(ValidationError):
        validator.validate(dict(row, processing_status="completed"))
