"""Один набор карточек проходит через Python, OpenAPI и компилятор TypeScript."""
import json
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from radar.analysis.publication import publication_response
from radar.analysis.schemas import AnalysisResult

ROOT = Path(__file__).resolve().parents[1]


def test_shared_publication_examples():
    spec = yaml.safe_load((ROOT / "docs/api/openapi.yaml").read_text(encoding="utf8"))
    schema = spec["components"]["schemas"]["Publication"]
    validator = Draft202012Validator({"components": spec["components"], **schema}, format_checker=FormatChecker())
    rows = json.loads((ROOT / "docs/api/cards.json").read_text(encoding="utf8"))
    assert len(rows) == 5
    assert {row["decision"] or row["processing_status"] for row in rows} == {
        "pending", "failed", "relevant", "irrelevant", "needs_review",
    }
    for row in rows:
        fields = dict(row)
        fields["publication_id"] = fields.pop("id")
        name = fields.pop("source_name")
        if row["processing_status"] == "failed":
            fields.update(error_message="private error", reason="private reason")
        result = AnalysisResult(**fields, prompt_version="test")
        actual = publication_response(result, source=row["source"], source_name=name)
        assert actual == row
        assert set(actual) == set(schema["properties"])
        validator.validate(actual)
        with pytest.raises(ValueError):
            publication_response(result, source=row["source"], source_name=" ")

    # Компилятор проверяет литералы, включая null и непустой массив matches.
    fixture = ROOT / "frontend/src/types/publicationResponse.test.ts"
    expected = "import type { PublicationResponse } from './publicationResponse';\n\n"
    expected += "export const cards = " + json.dumps(rows, ensure_ascii=False, indent=2)
    expected += " satisfies PublicationResponse[];\n"
    assert fixture.read_text(encoding="utf8") == expected
