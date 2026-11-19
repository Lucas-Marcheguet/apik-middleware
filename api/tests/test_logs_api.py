"""Global logs API (/logs): browse (filters, quick search, keyset paging), detail, CSV export."""

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import insert

import main
from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel

COLUMNS = (
    "created_at,instance_name,app_id,app_name,key_prefix,model,method,status,duration_ms,"
    "ids_count,param_names,request_bytes,response_bytes,error_name,error_message"
).split(",")


class World:
    pass


@pytest.fixture
async def world(make_user, make_instance, make_app, client) -> World:
    w = World()
    w.alice = await make_user("alice")  # admin
    w.bob = await make_user("bob")  # member of A1
    w.carol = await make_user("carol")  # stranger
    w.inst = (await make_instance(w.alice, "inst1"))["id"]
    w.inst2 = (await make_instance(w.alice, "inst2"))["id"]
    w.b1 = (await make_app(w.alice, w.inst2, "b1"))["id"]
    w.a1 = (await make_app(w.alice, w.inst, "a1"))["id"]
    w.a2 = (await make_app(w.alice, w.inst, "a2"))["id"]
    r = await client.post(
        f"/instances/{w.inst}/apps/{w.a1}/members",
        json={"user": "bob"},
        headers=w.alice.headers,
    )
    assert r.status_code == 201, r.text
    w.url = "/logs"
    return w


def _row(world, app_id=None, at=None, **kw) -> dict:
    app_id = app_id or world.a1
    row = dict(
        created_at=at or datetime.now(timezone.utc) - timedelta(minutes=1),
        instance_id=world.inst2 if app_id == world.b1 else world.inst,
        app_id=app_id,
        api_key_id=1,
        app_name={world.a1: "a1", world.a2: "a2", world.b1: "b1"}.get(app_id, "x"),
        key_prefix="apik_ab",
        model="res.partner",
        method="read",
        status=200,
        duration_ms=5,
        ids_count=None,
        param_names=["fields"],
        request_bytes=10,
        response_bytes=20,
        error_name=None,
        error_message=None,
        has_payload=False,
    )
    row.update(kw)
    return row


async def _insert(rows: list[dict]) -> None:
    async with main.app.state.session_factory() as session:
        await session.execute(insert(CallLogModel), rows)
        await session.commit()


async def _insert_with_payload(row: dict) -> int:
    async with main.app.state.session_factory() as session:
        entry = CallLogModel(**{**row, "has_payload": True})
        session.add(entry)
        await session.flush()
        session.add(
            CallLogPayloadModel(
                log_id=entry.id,
                created_at=row["created_at"],
                request_body="REQSECRET",
                response_body="RESPSECRET",
                request_truncated=False,
                response_truncated=True,
            )
        )
        await session.commit()
        return entry.id


async def test_admin_lists_newest_first_with_paging(client, world):
    now = datetime.now(timezone.utc)
    await _insert(
        [_row(world, at=now - timedelta(seconds=300 - i)) for i in range(120)]
    )
    r = await client.get(world.url, headers=world.alice.headers)
    assert r.status_code == 200, r.text
    page1 = r.json()
    assert len(page1["items"]) == 50
    assert page1["next_cursor"]
    assert page1["count"] == 120 and page1["count_capped"] is False
    dates = [i["created_at"] for i in page1["items"]]
    assert dates == sorted(dates, reverse=True)

    r = await client.get(
        world.url, params={"cursor": page1["next_cursor"]}, headers=world.alice.headers
    )
    page2 = r.json()
    assert len(page2["items"]) == 50 and page2["next_cursor"]
    r = await client.get(
        world.url, params={"cursor": page2["next_cursor"]}, headers=world.alice.headers
    )
    page3 = r.json()
    assert len(page3["items"]) == 20 and page3["next_cursor"] is None
    assert page3["count"] == 120  # the count ignores the cursor
    ids = [i["id"] for p in (page1, page2, page3) for i in p["items"]]
    assert len(set(ids)) == 120


async def test_paging_with_identical_timestamps(client, world):
    at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await _insert([_row(world, at=at) for _ in range(60)])
    seen = []
    cursor = None
    while True:
        params = {"cursor": cursor} if cursor else {}
        page = (
            await client.get(world.url, params=params, headers=world.alice.headers)
        ).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 60 and len(set(seen)) == 60


async def _ids(client, world, **params) -> list[int]:
    r = await client.get(world.url, params=params, headers=world.alice.headers)
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]]


async def test_filters(client, world):
    now = datetime.now(timezone.utc)
    await _insert(
        [
            _row(world, at=now - timedelta(hours=1)),  # 1: a1 ok
            _row(world, app_id=world.a2, at=now - timedelta(hours=2)),  # 2
            _row(world, model="sale.order", at=now - timedelta(hours=3)),  # 3
            _row(world, method="write", at=now - timedelta(hours=4)),  # 4
            _row(world, status=403, at=now - timedelta(hours=5)),  # 5
            _row(world, status=500, api_key_id=7, at=now - timedelta(hours=6)),  # 6
            _row(world, status=299, at=now - timedelta(hours=7)),  # 7
            _row(world, status=300, at=now - timedelta(days=3)),  # 8
        ]
    )
    assert sorted(await _ids(client, world, app_id=world.a2)) == [2]
    assert await _ids(client, world, model="sale.order") == [3]
    assert await _ids(client, world, method="write") == [4]
    assert sorted(await _ids(client, world, outcome="error")) == [5, 6, 8]
    assert sorted(await _ids(client, world, outcome="success")) == [1, 2, 3, 4, 7]
    assert await _ids(client, world, status=403) == [5]
    assert await _ids(client, world, api_key_id=7) == [6]
    # Default range: the last 7 days; explicit range is half-open.
    assert len(await _ids(client, world)) == 8
    frm = (now - timedelta(hours=3, minutes=30)).isoformat()
    to = (now - timedelta(minutes=30)).isoformat()
    assert sorted(await _ids(client, world, **{"from": frm, "to": to})) == [1, 2, 3]
    r = await client.get(
        world.url,
        params={"from": (now - timedelta(hours=1)).isoformat(),
                "to": (now - timedelta(hours=1) + timedelta(seconds=1)).isoformat()},
        headers=world.alice.headers,
    )
    assert len(r.json()["items"]) == 1  # `from` is inclusive
    r = await client.get(
        world.url,
        params={"from": (now - timedelta(days=4)).isoformat(),
                "to": (now - timedelta(hours=1)).isoformat()},
        headers=world.alice.headers,
    )
    assert 1 not in [i["id"] for i in r.json()["items"]]  # `to` is exclusive


async def test_date_validation(client, world):
    now = datetime.now(timezone.utc)
    r = await client.get(
        world.url, params={"from": "2026-01-01T00:00:00"}, headers=world.alice.headers
    )
    assert r.status_code == 422
    assert r.json()["invalid_fields"][0]["field"] == "from"
    r = await client.get(
        world.url,
        params={"from": now.isoformat(), "to": (now - timedelta(days=1)).isoformat()},
        headers=world.alice.headers,
    )
    assert r.status_code == 422


async def test_quick_search(client, world):
    await _insert(
        [
            _row(world, status=422, error_name="X", error_message="Bad Value"),  # 1
            _row(world, status=422, error_name="X", error_message="gave 50% off"),  # 2
            _row(world, status=422, error_name="X", error_message="gave 500 off"),  # 3
            _row(world, model="x_custom.model"),  # 4: literal underscore
            _row(world),  # 5
        ]
    )
    assert await _ids(client, world, q="bad value") == [1]
    assert await _ids(client, world, q="BAD VALUE") == [1]
    assert await _ids(client, world, q="50%") == [2]
    assert await _ids(client, world, q="_") == [4]
    assert await _ids(client, world, q="\\") == []


async def test_member_visibility(client, world):
    await _insert([_row(world), _row(world, app_id=world.a2)])
    a1_log = await _insert_with_payload(_row(world))
    a2_log = await _insert_with_payload(_row(world, app_id=world.a2))
    bob, alice, carol = world.bob.headers, world.alice.headers, world.carol.headers

    r = await client.get(world.url, headers=bob)
    assert r.status_code == 200
    assert {i["app_id"] for i in r.json()["items"]} == {world.a1}
    assert r.json()["count"] == 2
    # Filtering on an app the member cannot see: an empty page, not a 404.
    r = await client.get(world.url, params={"app_id": world.a2}, headers=bob)
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["count"] == 0

    assert (await client.get(f"{world.url}/{a2_log}", headers=bob)).status_code == 404
    r = await client.get(f"{world.url}/{a1_log}", headers=bob)
    assert r.status_code == 200
    assert not r.json().get("request_body") and not r.json().get("response_body")
    assert "SECRET" not in r.text
    r = await client.get(f"{world.url}/{a1_log}", headers=alice)
    assert r.json()["request_body"] == "REQSECRET"
    assert r.json()["response_body"] == "RESPSECRET"
    assert r.json()["request_truncated"] is False
    assert r.json()["response_truncated"] is True

    assert (await client.get(f"{world.url}/{a1_log}", headers=carol)).status_code == 404


async def test_member_of_app_without_logs_sees_nothing(client, world, make_user, make_app):
    # A member of an app that has no logs gets an empty page.
    a3 = (await make_app(world.alice, world.inst, "a3"))["id"]
    erin = await make_user("erin")
    await client.post(
        f"/instances/{world.inst}/apps/{a3}/members",
        json={"user": "erin"},
        headers=world.alice.headers,
    )
    await _insert([_row(world), _row(world, app_id=world.a2)])
    r = await client.get(world.url, headers=erin.headers)
    assert r.status_code == 200
    assert r.json()["items"] == [] and r.json()["count"] == 0


async def test_unknown_log_404(client, world):
    r = await client.get(f"{world.url}/999999", headers=world.alice.headers)
    assert r.status_code == 404


async def test_count_capped(client, world):
    now = datetime.now(timezone.utc)
    await _insert([_row(world, at=now - timedelta(seconds=i)) for i in range(10005)])
    r = await client.get(world.url, headers=world.alice.headers)
    body = r.json()
    assert body["count"] == 10000 and body["count_capped"] is True
    assert len(body["items"]) == 50


async def test_export_csv(client, world):
    now = datetime.now(timezone.utc)
    await _insert(
        [
            _row(world, at=now - timedelta(minutes=3), param_names=["a", "b"]),
            _row(world, app_id=world.a2, at=now - timedelta(minutes=2)),
            _row(world, at=now - timedelta(minutes=1), status=500,
                 error_name="E", error_message="boom"),
        ]
    )
    await _insert_with_payload(_row(world, at=now - timedelta(minutes=4)))
    r = await client.get(
        f"{world.url}/export",
        params={"from": (now - timedelta(minutes=3, seconds=30)).isoformat()},
        headers=world.alice.headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    disposition = r.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="logs-')
    assert disposition.endswith('.csv"')
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == COLUMNS
    assert len(rows) == 4
    assert rows[1][COLUMNS.index("status")] == "500"  # newest first
    assert "a;b" in rows[3][COLUMNS.index("param_names")]
    assert "SECRET" not in r.text

    r = await client.get(f"{world.url}/export", headers=world.alice.headers)
    assert len(list(csv.reader(io.StringIO(r.text)))) == 5  # incl. payload entry
    assert "SECRET" not in r.text


async def test_export_neutralises_formulas_in_instance_name(
    client, world, make_instance, make_app
):
    inst = (await make_instance(world.alice, "=cmd"))["id"]
    app_id = (await make_app(world.alice, inst, "x1"))["id"]
    await _insert([_row(world, instance_id=inst, app_id=app_id, app_name="x1")])
    r = await client.get(f"{world.url}/export", headers=world.alice.headers)
    rows = list(csv.reader(io.StringIO(r.text)))
    assert [row[1] for row in rows[1:]] == ["'=cmd"]


async def test_export_neutralises_formulas(client, world):
    await _insert(
        [_row(world, status=422, error_name="E",
              error_message='=HYPERLINK("http://evil","x")')]
    )
    r = await client.get(f"{world.url}/export", headers=world.alice.headers)
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[1][COLUMNS.index("error_message")].startswith("'=HYPERLINK")


async def test_export_dates_in_app_timezone(client, world):
    # 23:30 UTC yesterday: in most time zones another day than the UTC one.
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=1)
    at = start.replace(hour=23, minute=30)
    await _insert([_row(world, at=at)])
    r = await client.get(
        f"{world.url}/export",
        params={"from": start.isoformat(), "to": today.isoformat()},
        headers=world.alice.headers,
    )
    tz = main.app.state.settings.tzinfo
    first = list(csv.reader(io.StringIO(r.text)))[1][0]
    assert datetime.fromisoformat(first) == at
    assert datetime.fromisoformat(first).utcoffset() == at.astimezone(tz).utcoffset()
    day = lambda d: d.astimezone(tz).date().isoformat()  # noqa: E731
    expected = (
        f'filename="logs-'
        f'{day(start)}-'
        f'{day(today)}.csv"'
    )
    assert expected in r.headers["content-disposition"]


async def test_bad_cursor_422(client, world):
    # "bm9waXBl" is base64 of "nopipe"; the last one has a bad id.
    for bad in ("not-a-cursor", "bm9waXBl", "MjAyNi0wMS0wMVQwMDowMDowMCswMDowMHx4"):
        r = await client.get(
            world.url, params={"cursor": bad}, headers=world.alice.headers
        )
        assert r.status_code == 422, bad
        assert r.json()["invalid_fields"][0]["field"] == "cursor"


async def test_empty_scope_means_no_rows_not_no_restriction(client, world):
    """Fail closed: an empty LogScope matches nothing."""
    from adapters.sqlalchemy.call_log import SqlCallLogRepository
    from domain.call_log import LogFilters, LogScope

    now = datetime.now(timezone.utc)
    await _insert([_row(world), _row(world, app_id=world.a2)])

    def filters(scope, **kw):
        return LogFilters(
            scope=scope, date_from=now - timedelta(days=1), date_to=now, **kw
        )

    empty = LogScope(frozenset(), frozenset())
    assert empty.is_empty()
    async with main.app.state.session_factory() as session:
        repo = SqlCallLogRepository(session)
        page = await repo.search(filters(empty), None)
        assert page.items == [] and page.count == 0 and page.next_cursor is None
        assert [e async for e in repo.stream(filters(empty))] == []
        # instance_ids never widens an empty scope.
        narrowed = filters(empty, instance_ids=[world.inst])
        assert (await repo.search(narrowed, None)).count == 0
        admin = LogScope(frozenset({world.inst}), frozenset())
        assert (await repo.search(filters(admin), None)).count == 2
        member = LogScope(frozenset(), frozenset({world.a1}))
        assert (await repo.search(filters(member), None)).count == 1


async def test_global_list_spans_visible_instances(client, world):
    await _insert([_row(world), _row(world, app_id=world.b1)])
    r = await client.get(world.url, headers=world.alice.headers)
    assert r.status_code == 200
    items = r.json()["items"]
    assert {(i["instance_id"], i["instance_name"]) for i in items} == {
        (world.inst, "inst1"),
        (world.inst2, "inst2"),
    }
    assert r.json()["count"] == 2


async def test_instance_filter_narrows(client, world):
    await _insert([_row(world), _row(world, app_id=world.b1)])
    r = await client.get(
        world.url, params={"instance_id": world.inst}, headers=world.alice.headers
    )
    assert {i["instance_id"] for i in r.json()["items"]} == {world.inst}
    assert r.json()["count"] == 1
    r = await client.get(
        world.url,
        params=[("instance_id", world.inst), ("instance_id", world.inst2)],
        headers=world.alice.headers,
    )
    assert {i["instance_id"] for i in r.json()["items"]} == {world.inst, world.inst2}
    assert r.json()["count"] == 2


async def test_invisible_instance_ignored(client, world):
    await _insert([_row(world), _row(world, app_id=world.a2), _row(world, app_id=world.b1)])
    bob = world.bob.headers
    r = await client.get(world.url, params={"instance_id": world.inst2}, headers=bob)
    assert r.status_code == 200
    assert r.json()["items"] == [] and r.json()["count"] == 0
    r = await client.get(
        world.url,
        params=[("instance_id", world.inst), ("instance_id", world.inst2)],
        headers=bob,
    )
    assert r.status_code == 200
    assert {i["app_id"] for i in r.json()["items"]} == {world.a1}


async def test_member_cannot_widen(client, world):
    await _insert([_row(world, app_id=world.a2)])
    a2_log = await _insert_with_payload(_row(world, app_id=world.a2))
    bob = world.bob.headers
    r = await client.get(world.url, params={"app_id": world.a2}, headers=bob)
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["count"] == 0
    assert (await client.get(f"{world.url}/{a2_log}", headers=bob)).status_code == 404


async def test_member_detail_has_no_body(client, world):
    log = await _insert_with_payload(_row(world))
    r = await client.get(f"{world.url}/{log}", headers=world.bob.headers)
    assert r.status_code == 200
    assert not r.json().get("request_body") and "SECRET" not in r.text
    assert r.json()["instance_name"] == "inst1"


async def test_admin_detail_has_body(client, world):
    log = await _insert_with_payload(_row(world, app_id=world.b1))
    r = await client.get(f"{world.url}/{log}", headers=world.alice.headers)
    assert r.json()["request_body"] == "REQSECRET"
    assert r.json()["response_body"] == "RESPSECRET"


async def test_mixed_role_admin_of_one_instance_member_of_an_app_elsewhere(
    client, world, make_user, make_instance, make_app
):
    dave = await make_user("dave")
    i2 = (await make_instance(dave, "daves"))["id"]  # dave administers I2
    c1 = (await make_app(dave, i2, "c1"))["id"]
    r = await client.post(  # ... and is a member of A1 on I1 (alice's)
        f"/instances/{world.inst}/apps/{world.a1}/members",
        json={"user": "dave"},
        headers=world.alice.headers,
    )
    assert r.status_code == 201, r.text
    i2_row = dict(instance_id=i2, app_id=c1, app_name="c1")
    a1_id = await _insert_with_payload(_row(world))  # I1 / A1: member only
    a2_id = await _insert_with_payload(_row(world, app_id=world.a2))  # I1 / A2
    c1_id = await _insert_with_payload(_row(world, **i2_row))  # I2: admin
    await _insert([_row(world, **i2_row)])

    r = await client.get(world.url, headers=dave.headers)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert r.json()["count"] == 3
    assert {(i["instance_id"], i["app_id"]) for i in items} == {
        (i2, c1),
        (world.inst, world.a1),
    }
    assert a2_id not in {i["id"] for i in items}

    r = await client.get(f"{world.url}/{a1_id}", headers=dave.headers)
    assert r.status_code == 200
    assert r.json()["has_payload"] is True
    assert not r.json().get("request_body") and "SECRET" not in r.text
    r = await client.get(f"{world.url}/{a2_id}", headers=dave.headers)
    assert r.status_code == 404
    r = await client.get(f"{world.url}/{c1_id}", headers=dave.headers)
    assert r.status_code == 200
    assert r.json()["request_body"] == "REQSECRET"


async def test_no_visible_instance_empty(client, world):
    log = await _insert_with_payload(_row(world))
    carol = world.carol.headers
    r = await client.get(world.url, headers=carol)
    assert r.status_code == 200
    assert r.json()["items"] == [] and r.json()["count"] == 0
    r = await client.get(f"{world.url}/export", headers=carol)
    assert r.status_code == 200
    assert list(csv.reader(io.StringIO(r.text))) == [COLUMNS]
    assert (await client.get(f"{world.url}/{log}", headers=carol)).status_code == 404


async def test_export_has_instance_name(client, world):
    await _insert([_row(world), _row(world, app_id=world.b1)])
    r = await client.get(f"{world.url}/export", headers=world.alice.headers)
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == COLUMNS
    assert {row[1] for row in rows[1:]} == {"inst1", "inst2"}


async def test_old_routes_gone(client, world):
    h = world.alice.headers
    log = await _insert_with_payload(_row(world))
    for path in (
        f"/instances/{world.inst}/logs",
        f"/instances/{world.inst}/logs/export",
        f"/instances/{world.inst}/logs/{log}",
    ):
        assert (await client.get(path, headers=h)).status_code == 404, path
