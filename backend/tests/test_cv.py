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
