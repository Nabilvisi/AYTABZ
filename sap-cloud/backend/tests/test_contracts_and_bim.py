"""Tests for reconstructed OpenAPI 3.1 / JSON Schema 2020-12 contracts and clean-room IFC/BIM exchange."""

import json
import pathlib

from fastapi.testclient import TestClient
import yaml

from app.bim_exchange import export_ifc, parse_ifc
from app.main import app
from sap_cloud_shared import StructuralModel


def test_reconstructed_json_schema_and_openapi_contracts() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]
    schema_path = root / "schemas" / "structural-model" / "structural_model.schema.json"
    openapi_path = root / "contracts" / "openapi" / "structeng_openapi.yaml"

    assert schema_path.exists()
    assert openapi_path.exists()

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    live_schema = StructuralModel.model_json_schema()
    assert set(schema["properties"].keys()) == set(live_schema["properties"].keys())

    spec = yaml.safe_load(openapi_path.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"
    for path in (
        "/v1/analysis-jobs",
        "/v1/models/{project_id}/versions",
        "/design/sni/seismic",
        "/analysis/corotational",
        "/analysis/corotational-3d",
        "/analysis/frame-pushover",
        "/analysis/fiber-moment-curvature",
        "/design/sni/connection",
        "/design/eurocode/steel",
        "/design/eurocode/concrete",
        "/import/ifc",
        "/export/ifc",
    ):
        assert path in spec["paths"], f"Missing {path} in OpenAPI spec"
        assert "post" in spec["paths"][path], f"Missing POST operation for {path}"
        assert path in app.openapi()["paths"], f"Missing live API route {path}"
        assert "post" in app.openapi()["paths"][path], f"Live API route {path} has no POST operation"


def test_bim_ifc_roundtrip_and_malformed_rejection() -> None:
    model = StructuralModel.model_validate({
        "name": "IFC Portal",
        "units": "SI",
        "materials": [{"id": "STEEL", "name": "Steel", "elastic_modulus": 200e9, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "w_shape", "id": "W12X40", "material_id": "STEEL", "designation": "W12X40"}],
        "area_sections": [{"id": "SLAB", "material_id": "STEEL", "thickness": 0.2, "type": "shell"}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [6.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, 3.5]},
            {"id": "J4", "position": [6.0, 0.0, 3.5]},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "B1", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "W12X40"},
        ],
        "areas": [
            {"id": "A1", "joint_ids": ["J1", "J2", "J4", "J3"], "section_id": "SLAB"},
        ],
    })

    ifc_text = export_ifc(model)
    assert "ISO-10303-21;" in ifc_text
    assert "IFCSTRUCTURALCURVEMEMBER" in ifc_text

    parsed = parse_ifc(ifc_text)
    assert len(parsed.joints) == 4
    assert len(parsed.frames) == 3
    assert len(parsed.areas) == 1
    assert parsed.joints[0].restraint_id is not None

    client = TestClient(app)
    exp_resp = client.post("/export/ifc", json={"model": model.model_dump()})
    assert exp_resp.status_code == 200
    imp_resp = client.post("/import/ifc", json={"text": exp_resp.json()["text"]})
    assert imp_resp.status_code == 200
    assert len(imp_resp.json()["frames"]) == 3

    # Malformed / oversized IFC rejected safely with 422
    bad_resp = client.post("/import/ifc", json={"text": "NOT_AN_IFC_FILE"})
    assert bad_resp.status_code == 422
    oversized = "ISO-10303-21;\n" + ("X" * 2_000_100) + "\nEND-ISO-10303-21;"
    big_resp = client.post("/import/ifc", json={"text": oversized})
    assert big_resp.status_code == 422
