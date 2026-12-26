#!/usr/bin/env python3
"""Generate evidence/sources-manifest.json from the frozen plan.json.

Deterministic (no timestamps beyond those frozen in the plan), so it can be
committed before publication and the publishing tree stays clean.
"""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
plan = json.loads((REPO / "plan.json").read_text(encoding="utf-8"))

raw_note = ("gzipped exact copies (deterministic gzip, roundtrip-verified to the pinned "
            "sha256) under sources/ in the build repo and in the HF release repo"
            if (REPO / "sources").joinpath(plan["files"][0]["table"] + ".csv.gz").exists()
            and not (REPO / ".gitignore").read_text().count("sources/*.csv.gz")
            else "gzipped exact copies (deterministic gzip, roundtrip-verified to the pinned "
                 "sha256) under sources/ in the HF release repo only (over GitHub's file-size "
                 "limit); identities pinned in plan.json and locks/source-lock.json")

manifest = {
    "catalog": {**plan["catalog"],
                "license_label": plan["license"],
                "publisher": plan["publisher"]},
    "frozen_utc": plan["frozen_utc"],
    "landing": plan["landing"],
    "methodology": plan.get("methodology"),
    "national_total_faq": plan.get("national_total_faq"),
    "parse": plan["parse"],
    "restatements_note": plan.get("restatements_note"),
    "files": {
        f["table"]: {
            "title": f["title"], "edition": f["edition"], "dataset_uuid": f["dataset_uuid"],
            "url": f["url"], "bytes": f["bytes"], "sha256": f["sha256"],
            "last_modified": f.get("last_modified"), "etag": f.get("etag"),
            "retrieved_utc": f["retrieved_utc"], "catalog_modified": f["catalog_modified"],
            "license": f["license"], "rows": f["rows"],
        } for f in plan["files"]
    },
    "raw_retained": raw_note,
}
manifest = {k: v for k, v in manifest.items() if v is not None}
out = REPO / "evidence" / "sources-manifest.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
print(f"wrote {out}")
