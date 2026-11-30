"""Regression tests for the prune guard, removed-board prune and the publish-run wiring (S20)."""

import asyncio
import json

import httpx
import pytest
import respx

from pipeline.__main__ import main, run
from tests.conftest import FIXTURES, GETONBRD_URL, JOBS_URL, NOW
from tests.test_prune import deleted_ids, mock_backend, offer, page

GH = "https://boards-api.greenhouse.io/v1/boards/clara/jobs"
GH2 = "https://boards-api.greenhouse.io/v1/boards/other/jobs"
LEVER = "https://api.lever.co/v0/postings/despegar"


def fx(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def gob_live(n):
    return [i["id"] for i in fx("getonbrd_programming_ar.json")["data"][:n]]


def profile(settings, boards=""):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: [programming]\ntech_title_keywords: [analyst, data]\n"
        + (f"ats_boards: [{boards}]\n" if boards else ""),
        encoding="utf-8",
    )


def go(settings):
    return asyncio.run(run(settings, dry_run=False, limit=10, now=NOW))


def parsed_ids(ats, data, company):
    from pipeline.sources.ats import parse
    from pipeline.sources.common import is_tech

    items = data if ats == "lever" else data["jobs"]
    jobs = [j for i in items if (j := parse(ats, i, company))]
    return [j.external_id for j in jobs if is_tech(j.title, ["analyst", "data"])]


@respx.mock
def test_exact_share_deletes(settings):
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    live = gob_live(2)
    _, deleted = mock_backend(
        page(
            [offer(1, "getonbrd", live[0]), offer(2, "getonbrd", live[1])]
            + [offer(3, "getonbrd", "c3"), offer(4, "getonbrd", "c4"), offer(5, "manual", None)]
        )
    )
    assert go(settings) == 0
    assert deleted_ids(deleted) == ["3", "4"]  # 2 of 4 == 0.5


@respx.mock
def test_three_of_five_blocked(settings, caplog):
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    live = gob_live(2)
    _, deleted = mock_backend(
        page(
            [offer(1, "getonbrd", live[0]), offer(2, "getonbrd", live[1])]
            + [offer(i, "getonbrd", f"c{i}") for i in (3, 4, 5)]
        )
    )
    assert go(settings) == 0
    assert not deleted.called
    assert "prune blocked for getonbrd: 3 of 5" in caplog.text


@respx.mock
def test_small_source_exempt(settings):
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    _, deleted = mock_backend(page([offer(i, "getonbrd", f"c{i}") for i in (1, 2, 3)]))
    go(settings)
    assert deleted_ids(deleted) == ["1", "2", "3"]


@respx.mock
def test_per_ats_type_guard_and_independence(settings, caplog):
    caplog.set_level("INFO")
    profile(
        settings,
        "{ats: greenhouse, slug: clara, company: Clara},"
        " {ats: lever, slug: despegar, company: Despegar}",
    )
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    respx.get(GH).respond(json=fx("greenhouse_clara.json"))
    respx.get(LEVER).respond(json=fx("lever_despegar.json"))
    gh = parsed_ids("greenhouse", fx("greenhouse_clara.json"), "Clara")
    lv = parsed_ids("lever", fx("lever_despegar.json"), "Despegar")
    assert gh and lv
    _, deleted = mock_backend(
        page(
            [offer(1, "greenhouse", gh[0])]
            + [offer(i, "greenhouse", f"g{i}") for i in (2, 3, 4)]
            + [offer(10, "lever", lv[0])]
            + [offer(10 + i, "lever", f"l{i}") for i in (1, 2, 3)]
            + [offer(20, "getonbrd", "gone")]
            + [offer(30, "ashby", "a0")]
            + [offer(40, "manual", None)]
        )
    )
    go(settings)
    assert sorted(deleted_ids(deleted)) == ["20", "30"]
    assert "prune blocked for greenhouse: 3 of 4" in caplog.text
    assert "prune blocked for lever: 3 of 4" in caplog.text


@respx.mock
def test_removed_type_with_many_offers_is_blocked(settings, caplog):
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    _, deleted = mock_backend(
        page([offer(i, "lever", f"l{i}") for i in range(4)] + [offer(9, "ashby", "a")])
    )
    go(settings)
    assert deleted_ids(deleted) == ["9"]
    assert "prune blocked for lever: 4 of 4" in caplog.text


@respx.mock
def test_himalayas_410_exempt_while_getonbrd_blocked(settings):
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    respx.get(url__startswith="https://himalayas.app/").respond(410)
    _, deleted = mock_backend(
        page(
            [offer(i, "getonbrd", f"c{i}") for i in range(4)]
            + [offer(10 + i, "himalayas", f"h{i}") for i in range(5)]
            + [offer(99, "manual", None)]
        )
    )
    go(settings)
    assert sorted(deleted_ids(deleted)) == [str(10 + i) for i in range(5)]


@respx.mock
def test_configured_board_empty_or_failed_never_deletes(settings):
    profile(settings, "{ats: greenhouse, slug: clara, company: Clara}")
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    respx.get(GH).respond(json={"jobs": []})
    _, deleted = mock_backend(page([offer(1, "greenhouse", "g1")]))
    go(settings)
    assert not deleted.called
    respx.get(GH).respond(500)
    respx.get(JOBS_URL).respond(json=page([offer(1, "greenhouse", "g1")]))
    go(settings)
    assert not deleted.called


@respx.mock
def test_missing_key_fails_before_any_fetch(settings):
    settings.BACKEND_API_KEY = ""
    settings.OPENROUTER_API_KEY = "x"
    gob = respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    llm = respx.post(url__startswith="https://openrouter.ai").respond(500)
    assert go(settings) == 1
    assert not gob.called
    assert not llm.called


@pytest.mark.parametrize("arg", ["0", "-1"])
def test_limit_zero_rejected(arg):
    with pytest.raises(SystemExit) as e:
        main(["--dry-run", "--limit", arg])
    assert e.value.code == 2


def _publish_one():
    from pipeline.publish import publish
    from tests.conftest import job

    async def go_():
        async with httpx.AsyncClient() as c:
            return await publish(c, "http://backend.test", "k", [job()])

    return asyncio.run(go_())


def test_retried_post_never_double_creates():
    for side, want, calls in [
        ([httpx.Response(502), httpx.Response(409)], {"duplicate": 1}, 2),
        ([httpx.Response(409)], {"duplicate": 1}, 1),  # a plain 409 is not retried
        ([httpx.ConnectError("x"), httpx.Response(201)], {"created": 1}, 2),
        ([httpx.Response(422)], {"failed": 1}, 1),
        ([httpx.Response(503)] * 3, {"failed": 1}, 3),
    ]:
        with respx.mock:
            r = respx.post(JOBS_URL).mock(side_effect=side)
            assert _publish_one() == want
            assert r.call_count == calls


def _old_retried_post():
    r = respx.post(JOBS_URL).mock(side_effect=[httpx.Response(502), httpx.Response(409)])
    assert _publish_one() == {"duplicate": 1}
    assert r.call_count == 2
    r = respx.post(JOBS_URL).mock(side_effect=[httpx.Response(409)])
    assert _publish_one() == {"duplicate": 1}
    assert r.call_count == 1  # a plain 409 is not retried
    r = respx.post(JOBS_URL).mock(side_effect=[httpx.ConnectError("x"), httpx.Response(201)])
    assert _publish_one() == {"created": 1}
    assert r.call_count == 2
    r = respx.post(JOBS_URL).mock(side_effect=[httpx.Response(422)])
    assert _publish_one() == {"failed": 1}
    assert r.call_count == 1
    r = respx.post(JOBS_URL).mock(side_effect=[httpx.Response(503)] * 3)
    assert _publish_one() == {"failed": 1}
    assert r.call_count == 3


@respx.mock
def test_get_and_delete_retry(settings):
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    respx.post(JOBS_URL).respond(201)
    respx.get(JOBS_URL).mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(200, json=page([offer(1, "getonbrd", "gone")])),
        ]
    )
    d = respx.delete(url__startswith=f"{JOBS_URL}/").mock(
        side_effect=[httpx.Response(502), httpx.Response(404)]
    )
    assert go(settings) == 0
    assert d.call_count == 2


@respx.mock
def test_published_offers_are_not_extracted_when_publishing(settings):
    settings.OPENROUTER_API_KEY = "x"
    respx.get(GETONBRD_URL).respond(json=fx("getonbrd_programming_ar.json"))
    ids = gob_live(1000)
    mock_backend(page([offer(i, "getonbrd", x) for i, x in enumerate(ids)]))
    llm = respx.post(url__startswith="https://openrouter.ai").respond(500)
    go(settings)
    assert not llm.called
