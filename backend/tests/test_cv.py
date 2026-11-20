import copy
import uuid

from httpx import AsyncClient


async def _create(client: AsyncClient, data: dict, **extra) -> dict:
    res = await client.post("/cv", json={"data": data, **extra})
    assert res.status_code == 201, res.text
    return res.json()


async def test_active_is_404_when_no_cv(client: AsyncClient) -> None:
    res = await client.get("/cv/active")
    assert res.status_code == 404
    assert "seed" in res.json()["detail"]


async def test_create_returns_validated_cv(client: AsyncClient, cv_data: dict) -> None:
    cv = await _create(client, cv_data)
    assert cv["version"] == 1
    assert cv["is_active"] is True
    assert cv["label"] == "Default"
    assert cv["data"]["basics"]["name"] == cv_data["basics"]["name"]

    active = (await client.get("/cv/active")).json()
    assert active["id"] == cv["id"]


async def test_new_version_replaces_active(client: AsyncClient, cv_data: dict) -> None:
    v1 = await _create(client, cv_data)
    v2 = await _create(client, cv_data, label="Second")

    assert v2["version"] == 2
    assert (await client.get("/cv/active")).json()["id"] == v2["id"]
    assert (await client.get(f"/cv/{v1['id']}")).json()["is_active"] is False


async def test_create_without_activating_keeps_current(client: AsyncClient, cv_data: dict) -> None:
    v1 = await _create(client, cv_data)
    v2 = await _create(client, cv_data, activate=False)

    assert v2["is_active"] is False
    assert (await client.get("/cv/active")).json()["id"] == v1["id"]


async def test_activate_rolls_back_to_older_version(client: AsyncClient, cv_data: dict) -> None:
    v1 = await _create(client, cv_data)
    await _create(client, cv_data)

    res = await client.post(f"/cv/{v1['id']}/activate")
    assert res.status_code == 200
    versions = (await client.get("/cv/versions")).json()
    assert [(v["version"], v["is_active"]) for v in versions] == [(2, False), (1, True)]
    assert "data" not in versions[0]


async def test_duplicate_ids_are_rejected(client: AsyncClient, cv_data: dict) -> None:
    bad = copy.deepcopy(cv_data)
    dup = bad["experience"][0]["highlights"][0]["id"]
    bad["projects"][0]["highlights"][0]["id"] = dup

    res = await client.post("/cv", json={"data": bad})
    assert res.status_code == 422
    [err] = res.json()["detail"]
    assert err["loc"] == "body.data"
    assert f"duplicate id '{dup}'" in err["msg"]
    assert "input" not in err  # the full CV is not echoed back


async def test_dates_are_validated(client: AsyncClient, cv_data: dict) -> None:
    bad = copy.deepcopy(cv_data)
    bad["experience"][0]["start"] = "March 2022"
    res = await client.post("/cv", json={"data": bad})
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == "body.data.experience.0.start"

    bad = copy.deepcopy(cv_data)
    bad["experience"][1]["end"] = "2018-01"  # before its 2019-06 start
    res = await client.post("/cv", json={"data": bad})
    assert res.status_code == 422
    assert "is before start" in res.json()["detail"][0]["msg"]


async def test_unknown_version_is_404(client: AsyncClient) -> None:
    assert (await client.get(f"/cv/{uuid.uuid4()}")).status_code == 404
    assert (await client.post(f"/cv/{uuid.uuid4()}/activate")).status_code == 404


# --- Day 24: versions with draft counts, previews of the whole CV ---------------

from tests.test_pdf import needs_weasyprint  # noqa: E402
from tests.test_tailor import FakeLLM, good_output, make_job, use_llm  # noqa: E402,F401  (fixture)


async def test_versions_count_drafts(client: AsyncClient, cv_data: dict, use_llm) -> None:
    v1 = await _create(client, cv_data, label="test")
    use_llm(FakeLLM(good_output(), good_output()))
    job_id = await make_job(client)
    for _ in range(2):
        assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    v2 = await _create(client, cv_data, label="Second")

    versions = (await client.get("/cv/versions")).json()
    assert [(v["id"], v["drafts"]) for v in versions] == [(v2["id"], 0), (v1["id"], 2)]


def test_master_content_keeps_every_highlight(cv_data: dict) -> None:
    from app.schemas.master_cv import MasterCVData
    from app.services import render

    data = MasterCVData.model_validate(cv_data)
    view = render.build_view(data, render.master_content(data))
    assert view["summary"] == (data.basics.summary or None)
    assert [len(e["bullets"]) for e in view["experience"]] == [len(e.highlights) for e in data.experience]
    assert [len(p["bullets"]) for p in view["projects"]] == [len(p.highlights) for p in data.projects]


async def test_preview_and_pdf_of_a_version(client: AsyncClient, cv_data: dict) -> None:
    needs_weasyprint()
    cv = await _create(client, cv_data)
    html = await client.get(f"/cv/{cv['id']}/preview")
    assert html.status_code == 200 and html.headers["content-type"].startswith("text/html")
    assert cv_data["basics"]["name"] in html.text
    first = cv_data["experience"][0]["highlights"][0]["text"]
    assert first[:30] in html.text
    assert int(html.headers["x-resume-pages"]) >= 1

    r = await client.get(f"/cv/{cv['id']}/pdf", params={"download": True})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "CV-v1" in r.headers["content-disposition"]

    assert (await client.get(f"/cv/{uuid.uuid4()}/preview")).status_code == 404


async def test_preview_unsaved_cv(client: AsyncClient, cv_data: dict) -> None:
    needs_weasyprint()
    body = copy.deepcopy(cv_data)
    body["basics"]["name"] = "ZZ Unsaved Person"
    r = await client.post("/cv/preview", json=body)
    assert r.status_code == 200 and "ZZ Unsaved Person" in r.text
    assert (await client.get("/cv/versions")).json() == []

    body["experience"][0]["start"] = "not a date"
    assert (await client.post("/cv/preview", json=body)).status_code == 422
