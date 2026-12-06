"""Emit browser test input from the FastAPI fixture, never from a live catalog."""

import json
from pathlib import Path
import sys

from backend.optimization.models import Document, Limits

from synthetic import vector
from test_jobs import _payload, completed, harness


def response(inputs, payload, limits=Limits()):
    run = harness(inputs, limits=limits)
    job_id = run.client.post("/optimization/jobs", json=payload).json()["id"]
    completed(run, job_id)
    return run.client.get(f"/optimization/jobs/{job_id}").json()


def main(path):
    request, inputs = vector()
    payload = _payload(request)
    incomplete = response(inputs.model_copy(update={"expenses": Document.from_value({})}), payload)
    corrected = response(inputs.model_copy(update={
        "versions": inputs.versions.model_copy(update={"expense_version": "synthetic-expenses-2"}),
    }), payload)
    data = {
        "request": payload,
        "normal": response(inputs, payload),
        "incomplete": incomplete,
        "corrected": corrected,
        "partial": response(inputs, payload, limits=Limits(max_expansions=1)),
    }
    Path(path).write_text("window.syntheticComparison = " + json.dumps(data, ensure_ascii=True) + ";", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
