"""Log statistics (GET /logs/stats): totals, median, buckets, top errors, scope."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import and_, func, insert, text

import main
from adapters.sqlalchemy import call_log as call_log_adapter
from adapters.sqlalchemy.models.call_log import CallLogModel
from adapters.sqlalchemy.partitions import drop_partition, ensure_partitions
from config.settings import Settings

URL = "/logs/stats"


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
    return w


def _row(world, app_id=None, at=None, **kw) -> dict:
    app_id = app_id or world.a1
    row = dict(
        created_at=at or datetime.now(timezone.utc) - timedelta(minutes=1),
        instance_id=world.inst2 if app_id == world.b1 else world.inst,
        app_id=app_id,
        api_key_id=1,
        app_name={world.a1: "a1", world.a2: "a2", world.b1: "b1"}[app_id],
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


def _iso(d: datetime) -> str:
    return d.isoformat()


def _hour_range(hours: int) -> tuple[datetime, datetime]:
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return end - timedelta(hours=hours), end


async def _stats(client, user, **params):
    return await client.get(URL, params=params, headers=user.headers)


async def test_stats_counts(client, world):
    start, end = _hour_range(6)
    at = start + timedelta(minutes=30)
    rows = [_row(world, at=at, status=200, duration_ms=d) for d in (10, 20, 30)]
    rows += [_row(world, at=at, status=403, duration_ms=d) for d in (40, 50)]
    rows += [_row(world, at=at, status=502, duration_ms=60)]
    await _insert(rows)
    r = await _stats(client, world.alice, **{"from": _iso(start), "to": _iso(end)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 6 and body["error_count"] == 3
    assert body["p50_duration_ms"] == 35


async def test_buckets_hourly_filled(client, world):
    start, end = _hour_range(6)
    await _insert(
        [
            _row(world, at=start + timedelta(minutes=10)),
            _row(world, at=start + timedelta(hours=2, minutes=10), status=500),
        ]
    )
    r = await _stats(client, world.alice, **{"from": _iso(start), "to": _iso(end)})
    body = r.json()
    assert body["bucket"] == "hour" and len(body["buckets"]) == 6
    pairs = [(b["success"], b["error"]) for b in body["buckets"]]
    assert pairs == [(1, 0), (0, 0), (0, 1), (0, 0), (0, 0), (0, 0)]
    starts = [b["start"] for b in body["buckets"]]
    assert starts == sorted(starts)


async def test_buckets_daily(client, world):
    tz = Settings().tzinfo
    midnight = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight - timedelta(days=7)
    await _insert([_row(world, at=start + timedelta(hours=12))])
    r = await _stats(
        client, world.alice, **{"from": _iso(start), "to": _iso(midnight)}
    )
    body = r.json()
    assert body["bucket"] == "day" and len(body["buckets"]) == 7
    assert body["buckets"][0]["success"] == 1
    assert sum(b["success"] + b["error"] for b in body["buckets"][1:]) == 0


async def test_top_errors(client, world):
    start, end = _hour_range(6)
    at = start + timedelta(minutes=5)
    rows = [_row(world, at=at)]  # success rows never appear
    rows += [_row(world, at=at, status=400, error_name="E_c") for _ in range(3)]
    for i, name in enumerate(["E_a", "E_b", "E_d", "E_e", "E_f"]):
        rows += [_row(world, at=at, status=500, error_name=name) for _ in range(5 - i)]
    rows += [_row(world, at=at, status=500, error_name="E_z")]  # 6th, dropped
    await _insert(rows)
    r = await _stats(client, world.alice, **{"from": _iso(start), "to": _iso(end)})
    top = r.json()["top_errors"]
    assert [(t["error_name"], t["count"]) for t in top] == [
        ("E_a", 5),
        ("E_b", 4),
        ("E_c", 3),
        ("E_d", 3),
        ("E_e", 2),
    ]


async def test_stats_follow_filters(client, world):
    start, end = _hour_range(6)
    at = start + timedelta(minutes=5)
    await _insert(
        [
            _row(world, at=at, model="res.partner"),
            _row(world, at=at, model="sale.order", status=500),
            _row(world, app_id=world.a2, at=at),
            _row(world, app_id=world.b1, at=at),
        ]
    )
    base = {"from": _iso(start), "to": _iso(end)}

    async def count(**params) -> int:
        r = await _stats(client, world.alice, **base, **params)
        assert r.status_code == 200, r.text
        return r.json()["count"]

    assert await count() == 4
    assert await count(q="sale") == 1
    assert await count(app_id=world.a2) == 1
    assert await count(outcome="error") == 1
    assert await count(instance_id=world.inst2) == 1


async def test_stats_scope(client, world):
    start, end = _hour_range(6)
    at = start + timedelta(minutes=5)
    await _insert(
        [_row(world, at=at), _row(world, app_id=world.a2, at=at, status=500)]
    )
    params = {"from": _iso(start), "to": _iso(end)}
    r = await _stats(client, world.bob, **params)
    assert r.json()["count"] == 1 and r.json()["error_count"] == 0
    r = await _stats(client, world.carol, **params)
    body = r.json()
    assert body["count"] == 0 and body["p50_duration_ms"] is None
    assert len(body["buckets"]) == 6
    assert all(b["success"] == b["error"] == 0 for b in body["buckets"])
    assert body["top_errors"] == []


async def test_stats_range_limit(client, world):
    end = datetime.now(timezone.utc)
    params = {"from": _iso(end - timedelta(days=32)), "to": _iso(end)}
    r = await _stats(client, world.alice, **params)
    assert r.status_code == 422
    assert r.json()["invalid_fields"][0]["field"] == "from"
    for path in ("/logs", "/logs/export"):
        r = await client.get(path, params=params, headers=world.alice.headers)
        assert r.status_code == 200, path
    r = await _stats(
        client,
        world.alice,
        **{"from": _iso(end), "to": _iso(end - timedelta(hours=1))},
    )
    assert r.status_code == 422


# --- Time zones with DST (Europe/Paris) ---------------------------------------
# Dates five years back: outside the conftest partition window, so the
# partitions these tests need are created here and dropped afterwards.
PARIS = ZoneInfo("Europe/Paris")
DST_YEAR = datetime.now(timezone.utc).year - 5


def _last_sunday(year: int, month: int) -> date:
    day = date(year, month + 1, 1) - timedelta(days=1)
    return day - timedelta(days=(day.weekday() + 1) % 7)


FALL_BACK = _last_sunday(DST_YEAR, 10)  # 25 local hours
SPRING_FORWARD = _last_sunday(DST_YEAR, 3)  # 23 local hours


def _local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=PARIS)


@pytest.fixture
async def paris(monkeypatch):
    """The app answers (and aligns buckets) in Europe/Paris for this test."""
    monkeypatch.setattr(main.app.state.settings, "timezone", "Europe/Paris")


@pytest.fixture
async def dst_partitions(client):
    """Partitions for the DST months, dropped afterwards (never the others)."""
    async with main.app.state.session_factory() as session:
        created = await ensure_partitions(
            session, date(DST_YEAR, 3, 1), date(DST_YEAR, 10, 1)
        )
        await session.commit()
    yield
    async with main.app.state.session_factory() as session:
        for name in created:
            await session.execute(text(f"DROP TABLE IF EXISTS {name}"))
        await session.commit()


def _starts(body) -> list[datetime]:
    return [datetime.fromisoformat(b["start"]) for b in body["buckets"]]


async def _paris_day(client, user, day: date, days: int = 1):
    start = _local_midnight(day)
    end = _local_midnight(day + timedelta(days=days))
    r = await _stats(client, user, **{"from": _iso(start), "to": _iso(end)})
    assert r.status_code == 200, r.text
    return r.json()


async def test_dst_fall_back_day_has_25_hour_buckets(client, world, paris, dst_partitions):
    first = _local_midnight(FALL_BACK).astimezone(timezone.utc)
    # 00:30Z and 01:30Z are both local 02:30: two different real hours.
    await _insert(
        [
            _row(world, at=first + timedelta(hours=2, minutes=30)),
            _row(world, at=first + timedelta(hours=3, minutes=30)),
        ]
    )
    body = await _paris_day(client, world.alice, FALL_BACK)
    assert body["bucket"] == "hour" and len(body["buckets"]) == 25
    instants = [d.astimezone(timezone.utc) for d in _starts(body)]
    assert len(set(instants)) == 25 and instants == sorted(instants)
    assert instants[0] == first and instants[-1] == first + timedelta(hours=24)
    assert [b["success"] for b in body["buckets"]].count(1) == 2
    assert body["buckets"][2]["success"] == body["buckets"][3]["success"] == 1


async def test_dst_spring_forward_day_has_23_hour_buckets(
    client, world, paris, dst_partitions
):
    first = _local_midnight(SPRING_FORWARD).astimezone(timezone.utc)
    await _insert([_row(world, at=first + timedelta(hours=2, minutes=30))])
    body = await _paris_day(client, world.alice, SPRING_FORWARD)
    assert body["bucket"] == "hour" and len(body["buckets"]) == 23
    instants = [d.astimezone(timezone.utc) for d in _starts(body)]
    assert len(set(instants)) == 23 and instants == sorted(instants)
    assert body["count"] == 1 and sum(b["success"] for b in body["buckets"]) == 1


async def test_dst_day_buckets_start_at_local_midnight(
    client, world, paris, dst_partitions
):
    day = SPRING_FORWARD - timedelta(days=3)  # a week across the change
    body = await _paris_day(client, world.alice, day, days=7)
    assert body["bucket"] == "day" and len(body["buckets"]) == 7
    starts = _starts(body)
    assert [d.astimezone(PARIS).time().isoformat() for d in starts] == ["00:00:00"] * 7
    assert [d.astimezone(PARIS).date() for d in starts] == [
        day + timedelta(days=i) for i in range(7)
    ]
    assert len({d.astimezone(timezone.utc) for d in starts}) == 7


async def test_stats_hourly_boundary_is_48_hours(client, world):
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    r = await _stats(
        client, world.alice, **{"from": _iso(end - timedelta(hours=48)), "to": _iso(end)}
    )
    assert r.status_code == 200 and r.json()["bucket"] == "hour"
    assert len(r.json()["buckets"]) == 48
    r = await _stats(
        client,
        world.alice,
        **{"from": _iso(end - timedelta(hours=48, seconds=1)), "to": _iso(end)},
    )
    assert r.status_code == 200 and r.json()["bucket"] == "day"


async def test_stats_range_boundary_is_31_days(client, world):
    end = datetime.now(timezone.utc).replace(microsecond=0)
    r = await _stats(
        client, world.alice, **{"from": _iso(end - timedelta(days=31)), "to": _iso(end)}
    )
    assert r.status_code == 200, r.text
    r = await _stats(
        client,
        world.alice,
        **{"from": _iso(end - timedelta(days=31, seconds=1)), "to": _iso(end)},
    )
    assert r.status_code == 422


# --- Query timeout (APP_LOG_QUERY_TIMEOUT_MS) -----------------------------------


def test_query_timeout_setting_default_and_validation():
    assert Settings().log_query_timeout_ms == 30000
    with pytest.raises(ValueError):
        Settings(log_query_timeout_ms=0)


@pytest.mark.parametrize("path", ["/logs", "/logs/stats", "/logs/export"])
async def test_slow_query_answers_503(client, world, monkeypatch, path):
    await _insert([_row(world)])
    visible = call_log_adapter._visible
    # Every scanned row sleeps 0.5 s: far above the 50 ms timeout set below.
    monkeypatch.setattr(
        call_log_adapter,
        "_visible",
        lambda scope: and_(visible(scope), func.pg_sleep(0.5).is_not(None)),
    )
    monkeypatch.setattr(main.app.state.settings, "log_query_timeout_ms", 50)
    r = await client.get(path, headers=world.alice.headers)
    assert r.status_code == 503, r.text
    assert r.json() == {
        "detail": "The log query took too long; narrow the filters or the period"
    }
    monkeypatch.undo()
    r = await client.get(path, headers=world.alice.headers)  # the next one is fine
    assert r.status_code == 200, r.text
