import pytest

from planning_alpha.pipeline.arcgis import (
    ArcGISClient,
    ArcGISError,
    is_personal_field,
    polygon_centroid,
)
from tests.pipeline.fakes import LAYER_URL, FakeResponse, FakeServer, make_feature


def _client(server: FakeServer) -> ArcGISClient:
    return ArcGISClient(LAYER_URL, session=server, sleep=lambda _s: None)


def test_pages_cover_every_record_once() -> None:
    server = FakeServer([make_feature(i) for i in range(1, 8)], max_record_count=3)
    pages = list(_client(server).iter_pages(["OBJECTID"], page_size=3))
    ids = [f["attributes"]["OBJECTID"] for page in pages for f in page]
    assert ids == list(range(1, 8))
    assert [len(p) for p in pages] == [3, 3, 1]


def test_server_cap_below_page_size_still_pages() -> None:
    server = FakeServer([make_feature(i) for i in range(1, 6)], max_record_count=2)
    ids = [
        f["attributes"]["OBJECTID"]
        for page in _client(server).iter_pages(["OBJECTID"], page_size=10)
        for f in page
    ]
    assert ids == [1, 2, 3, 4, 5]


def test_pages_are_ordered_by_object_id() -> None:
    server = FakeServer([make_feature(1)])
    list(_client(server).iter_pages(["OBJECTID"], order_by="OBJECTID"))
    query = next(c for c in server.calls if c["url"].endswith("/query"))
    assert query["orderByFields"] == "OBJECTID ASC"


def test_refuses_to_request_personal_fields() -> None:
    server = FakeServer([make_feature(1)])
    with pytest.raises(ArcGISError, match="personal"):
        list(_client(server).iter_pages(["OBJECTID", "ApplicantSurname"]))
    assert server.calls == []


def test_retries_server_errors_then_succeeds() -> None:
    server = FakeServer([make_feature(1)], fail_first=2)
    assert _client(server).count() == 1
    assert len(server.calls) == 3


def test_gives_up_after_max_retries() -> None:
    server = FakeServer([make_feature(1)], fail_first=10)
    client = ArcGISClient(LAYER_URL, session=server, max_retries=3, sleep=lambda _s: None)
    with pytest.raises(ArcGISError, match="Gave up"):
        client.count()


def test_error_payload_raises() -> None:
    class ErrorServer(FakeServer):
        def get(self, url, params=None, timeout=0):  # type: ignore[no-untyped-def]
            return FakeResponse({"error": {"code": 400, "details": ["bad where"]}})

    client = ArcGISClient(LAYER_URL, session=ErrorServer([]), max_retries=1)
    with pytest.raises(ArcGISError, match="bad where"):
        client.count()


def test_client_error_is_not_retried() -> None:
    class NotFound(FakeServer):
        def get(self, url, params=None, timeout=0):  # type: ignore[no-untyped-def]
            self.calls.append({"url": url})
            return FakeResponse({}, status_code=404)

    server = NotFound([])
    with pytest.raises(ArcGISError, match="404"):
        ArcGISClient(LAYER_URL, session=server, sleep=lambda _s: None).count()
    assert len(server.calls) == 1


def test_layer_info() -> None:
    info = _client(FakeServer([], max_record_count=2000)).layer_info()
    assert info.max_record_count == 2000
    assert info.supports_pagination
    assert "ApplicantSurname" in [f.name for f in info.fields]


@pytest.mark.parametrize(
    ("name", "personal"),
    [
        ("ApplicantForename", True),
        ("ApplicantSurname", True),
        ("ApplicantAddress", True),
        ("applicant_name", True),
        ("OwnerAddress", True),
        ("DevelopmentAddress", False),
        ("PlanningAuthority", False),
        ("AppealRefNumber", False),
    ],
)
def test_personal_field_detection(name: str, personal: bool) -> None:
    assert is_personal_field(name) is personal


def test_centroid_of_square() -> None:
    square = [[[0.0, 0.0], [0.0, 10.0], [10.0, 10.0], [10.0, 0.0], [0.0, 0.0]]]
    assert polygon_centroid(square) == pytest.approx((5.0, 5.0))


def test_centroid_ignores_degenerate_rings() -> None:
    assert polygon_centroid([[[1.0, 1.0], [2.0, 2.0]]]) is None
    assert polygon_centroid([]) is None
