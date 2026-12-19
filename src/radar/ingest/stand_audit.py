"""Reconcile seven daily collection journals with an independently prepared inventory."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_MOSCOW = timezone(timedelta(hours=3))
_SOURCES = ("cbr", "pravo")
_UTC_OFFSET = timedelta(0)


def _timestamp(value: str):
    value = datetime.fromisoformat(value)
    if value.utcoffset() != _UTC_OFFSET:
        raise ValueError("Journal times must be UTC")
    return value


def reconcile(inventory: dict, records: list[dict]) -> dict:
    first = date.fromisoformat(inventory["first_day_moscow"])
    days = [(first + timedelta(days=i)).isoformat() for i in range(7)]
    if sorted(inventory["days"]) != days:
        raise ValueError("Inventory requires exactly seven consecutive Moscow dates")
    release = inventory["collection_code_sha256"]
    if not isinstance(release, str) or len(release) != 64 or any(c not in "0123456789abcdef" for c in release):
        raise ValueError("Expected a SHA-256 release")
    result = []
    for day in days:
        answer = inventory["days"][day]
        if set(answer) != set(_SOURCES):
            raise ValueError("Both sources must be verified each day")
        start = datetime.combine(date.fromisoformat(day), datetime.min.time(), tzinfo=_MOSCOW)
        deadline = start + timedelta(days=2)
        in_time = []
        for record in records:
            if record.get("day_moscow") != day or record.get("collection_code_sha256") != release:
                continue
            begun, ended = _timestamp(record["started_at"]), _timestamp(record["finished_at"])
            # Check the completed day during the next Moscow date, not by backfill.
            if start + timedelta(days=1) <= begun <= ended < deadline:
                ledger = record["sources"]
                if len(ledger) != 2 or {r["source"] for r in ledger} != set(_SOURCES):
                    raise ValueError("Invalid journal sources")
                in_time.append((ended, {r["source"]: r for r in ledger}))
        for source in _SOURCES:
            expected = answer[source]
            if (not isinstance(expected, list) or any(not isinstance(x, str) or not x.startswith(source+"-")
                                                      for x in expected) or len(set(expected)) != len(expected)):
                raise ValueError("Inventory must list unique source external IDs")
            attempts, seen = [], set()
            for _, snapshot in sorted(in_time, key=lambda x: x[0]):
                row = snapshot[source]
                items = row.get("report", {}).get("items", [])
                known = [item["external_id"] for item in items
                         if item["outcome"] in {"created", "new_revision", "unchanged"}]
                if any(not isinstance(x, str) or not x.startswith(source + "-") for x in known):
                    raise ValueError("Missing claimed source ID")
                seen.update(known)
                attempts.append({"status": row["status"], "duplicates": sorted(k for k, n in
                                 Counter(known).items() if n > 1), "failed": sum(
                                 item["outcome"] == "error" for item in items)})
            missing = sorted(set(expected) - seen)
            unexpected = sorted(seen - set(expected))
            completed = any(a["status"] == "collected" and not a["duplicates"] and not a["failed"]
                            for a in attempts)
            result.append({"day_moscow": day, "source": source, "missing": missing, "unexpected": unexpected,
                           "attempts": attempts, "passed": completed and not missing and not unexpected and
                           not any(a["duplicates"] for a in attempts)})
    return {"collection_gate_passed": all(r["passed"] for r in result), "checks": result,
            "requires_independent_inventory": True, "not_overall_acceptance": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    args = parser.parse_args()
    inventory = json.loads(args.inventory.read_text(encoding="utf-8-sig"))
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.journal.glob("*.json"))]
    outcome = reconcile(inventory, runs)
    print(json.dumps(outcome, ensure_ascii=True, indent=2))
    return 0 if outcome["collection_gate_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
