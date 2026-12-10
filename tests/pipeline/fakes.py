"""A fake ArcGIS server for tests: no network, records every request."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

LAYER_URL = "https://example.test/arcgis/rest/services/Planning/FeatureServer/0"

FIELDS = [
    {"name": "OBJECTID", "type": "esriFieldTypeOID"},
    {"name": "PlanningAuthority", "type": "esriFieldTypeString"},
    {"name": "ApplicationNumber", "type": "esriFieldTypeString"},
    {"name": "DevelopmentDescription", "type": "esriFieldTypeString"},
    {"name": "ITMEasting", "type": "esriFieldTypeDouble"},
    {"name": "ITMNorthing", "type": "esriFieldTypeDouble"},
    {"name": "ApplicantForename", "type": "esriFieldTypeString"},
    {"name": "ApplicantSurname", "type": "esriFieldTypeString"},
    {"name": "ApplicantAddress", "type": "esriFieldTypeString"},
    {"name": "Decision", "type": "esriFieldTypeString"},
    {"name": "NumResidentialUnits", "type": "esriFieldTypeInteger"},
    {"name": "FloorArea", "type": "esriFieldTypeDouble"},
    {"name": "AreaofSite", "type": "esriFieldTypeDouble"},
    {"name": "ReceivedDate", "type": "esriFieldTypeDate"},
    {"name": "DecisionDate", "type": "esriFieldTypeDate"},
    {"name": "WithdrawnDate", "type": "esriFieldTypeDate"},
    {"name": "GrantDate", "type": "esriFieldTypeDate"},
    {"name": "ExpiryDate", "type": "esriFieldTypeDate"},
    {"name": "AppealRefNumber", "type": "esriFieldTypeString"},
    {"name": "AppealDecision", "type": "esriFieldTypeString"},
    {"name": "AppealDecisionDate", "type": "esriFieldTypeDate"},
    {"name": "FIRequestDate", "type": "esriFieldTypeDate"},
    {"name": "FIRecDate", "type": "esriFieldTypeDate"},
]

DAY_MS = 86_400_000
JAN_2024 = 1_704_067_200_000  # 2024-01-01T00:00:00Z


def make_feature(oid: int, **overrides: Any) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        "OBJECTID": oid,
        "PlanningAuthority": "Dublin City Council",
        "ApplicationNumber": f"DCC/{oid:05d}",
        "DevelopmentDescription": "Construction of 24 no. apartments",
        "ITMEasting": 715_000.0 + oid,
        "ITMNorthing": 734_000.0 + oid,
        "ApplicantForename": "Should",
        "ApplicantSurname": "NeverArrive",
        "ApplicantAddress": "1 Private Road",
        "Decision": "GRANT PERMISSION",
        "NumResidentialUnits": 24,
        "FloorArea": 2000.0,
        "AreaofSite": 0.5,
        "ReceivedDate": JAN_2024 + oid * DAY_MS,
        "DecisionDate": JAN_2024 + (oid + 56) * DAY_MS,
        "WithdrawnDate": None,
        "GrantDate": None,
        "ExpiryDate": None,
        "AppealRefNumber": None,
        "AppealDecision": None,
        "AppealDecisionDate": None,
        "FIRequestDate": None,
        "FIRecDate": None,
    }
    attrs.update(overrides)
    return {"attributes": attrs}


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeServer:
    """Serves layer metadata, counts and pages; honours outFields like the real server."""

    def __init__(
        self,
        features: list[dict[str, Any]],
        max_record_count: int = 3,
        fail_first: int = 0,
        count_override: int | None = None,
        fields: list[dict[str, str]] | None = None,
        extra_meta: dict[str, Any] | None = None,
    ) -> None:
        self.features = features
        self.max_record_count = max_record_count
        self.fail_first = fail_first
        self.count_override = count_override
        self.fields = fields if fields is not None else FIELDS
        self.extra_meta = extra_meta or {}
        self.calls: list[dict[str, Any]] = []

    def get(
        self, url: str, params: Mapping[str, Any] | None = None, timeout: float = 0
    ) -> FakeResponse:
        params = dict(params or {})
        self.calls.append({"url": url, **params})
        if self.fail_first > 0:
            self.fail_first -= 1
            return FakeResponse({}, status_code=503)
        if url.endswith("/query"):
            if params.get("returnCountOnly") == "true":
                n = self.count_override if self.count_override is not None else len(self.features)
                return FakeResponse({"count": n})
            offset = int(params["resultOffset"])
            size = min(int(params["resultRecordCount"]), self.max_record_count)
            wanted = str(params["outFields"]).split(",")
            page = self.features[offset : offset + size]
            trimmed = [
                {**f, "attributes": {k: v for k, v in f["attributes"].items() if k in wanted}}
                for f in page
            ]
            more = offset + size < len(self.features)
            return FakeResponse({"features": trimmed, "exceededTransferLimit": more})
        meta = {
            "name": "IrishPlanningApplications",
            "fields": self.fields,
            "maxRecordCount": self.max_record_count,
            "advancedQueryCapabilities": {"supportsPagination": True},
            "objectIdField": "OBJECTID",
            "geometryType": "esriGeometryPoint",
        }
        meta.update(self.extra_meta)
        return FakeResponse(meta)
