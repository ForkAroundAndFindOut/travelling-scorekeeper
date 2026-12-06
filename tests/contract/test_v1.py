import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from contracts.v1.fixtures import build_fixture
from contracts.v1.generate import HERE, artifacts
from contracts.v1.models import MODELS, PlanInput, RoadEstimate


def test_generated_files_and_fixture_are_current():
    for name, content in artifacts().items():
        assert (HERE / name).read_text(encoding="utf-8") == content + "\n", name
    assert json.loads((HERE / "fixtures.json").read_text(encoding="utf-8")) == build_fixture()


@pytest.mark.parametrize("case", build_fixture()["cases"], ids=lambda case: case["name"])
def test_both_validators_accept_fixture(case):
    models = {model.__name__: model for model in MODELS}
    model = models[case["model"]].model_validate(case["data"])
    assert model.model_dump(mode="json", by_alias=True) == case["data"]
    schema = json.loads((HERE / "schema.json").read_text(encoding="utf-8"))
    schema["$ref"] = f'#/$defs/{case["model"]}'
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(case["data"])


@pytest.mark.parametrize("departure", ["2026-11-01T01:15:00", "2026-11-01T01:15:00-04:00"])
def test_dst_local_values_do_not_enter_the_wire_contract(departure):
    plan = next(item["data"] for item in build_fixture()["cases"] if item["name"] == "open-plan")
    plan["availability"]["fromUtc"] = departure
    with pytest.raises(ValidationError, match="UTC"):
        PlanInput.model_validate(plan)


def test_unknown_road_never_means_zero():
    estimate = next(item["data"] for item in build_fixture()["cases"] if item["name"] == "missing-road")
    estimate.update(durationSeconds=0, distanceMeters=0)
    with pytest.raises(ValidationError, match="only a successful"):
        RoadEstimate.model_validate(estimate)
