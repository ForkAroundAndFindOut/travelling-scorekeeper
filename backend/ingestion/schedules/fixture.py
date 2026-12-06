"""Explicitly synthetic, offline schedule source and reference adapter."""

import json
from pathlib import Path


class FixtureProvider:
    source_id = "synthetic:fixture-provider"
    rights_reference = "synthetic:project-owned-test-vectors"
    retention_reference = rights_reference

    def __init__(self, filename):
        data = json.loads(Path(filename).read_text(encoding="utf-8"))
        if data.get("synthetic") is not True:
            raise ValueError("Offline fixture must be explicitly marked synthetic")
        self.asset_version = data["assetVersion"]
        self.scopes = data["partitions"]

    def _find(self, scope):
        return next((item for item in self.scopes if item["scope"] == scope.as_dict()), {})

    def reference(self, scope):
        return self._find(scope).get("reference")

    def fetch_events(self, scope, cursor):
        from .partition import SourcePage

        item = self._find(scope)
        status = item.get("status", "unpublished")
        if status != "complete":
            return SourcePage((), status=status)
        pages = item["pages"]
        index = int(cursor) if cursor else 0
        page = pages[index]
        return SourcePage(
            tuple(page.get("events", [])), tuple(page.get("venues", [])),
            str(index + 1) if index + 1 < len(pages) else None,
            expected_count=item.get("expectedCount"), source_updated_at=item.get("sourceUpdatedAt"),
        )
