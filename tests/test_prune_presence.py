import asyncio

import pytest
import respx

from pipeline.__main__ import run
from tests.conftest import GETONBRD_URL, NOW
from tests.test_ats import GREENHOUSE_URL, fixture
from tests.test_prune import deleted_ids, mock_backend, offer, page


@pytest.mark.parametrize("identity_known", [True, False])
@respx.mock
def test_getonbrd_prune_uses_listed_ids_even_when_a_job_cannot_be_normalized(
    settings, getonbrd_page, identity_known
):
    keep, malformed = getonbrd_page["data"][:2]
    former_id = malformed["id"]
    del malformed["attributes"]["title"]
    if not identity_known:
        del malformed["id"]
    getonbrd_page["data"] = [keep, malformed]
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    _, deleted = mock_backend(
        page(
            [
                offer(1, "getonbrd", keep["id"]),
                offer(2, "getonbrd", former_id),
                offer(3, "getonbrd", "closed"),
            ]
        )
    )

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert deleted_ids(deleted) == (["3"] if identity_known else [])


@pytest.mark.parametrize("identity_known", [True, False])
@respx.mock
def test_ats_prune_uses_listed_ids_even_when_a_job_is_not_publishable(settings, identity_known):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: []\n"
        "ats_boards: [{ats: greenhouse, slug: clara, company: Clara}]\n"
        "tech_title_keywords: [analyst]\n",
        encoding="utf-8",
    )
    board = fixture("greenhouse_clara.json")
    keep, ineligible = board["jobs"]
    # Preserve the original external ID even when an offer no longer matches location policy.
    former_id = str(ineligible["id"])
    if not identity_known:
        del ineligible["id"]
    respx.get(GREENHOUSE_URL).respond(json=board)
    _, deleted = mock_backend(
        page(
            [
                offer(1, "greenhouse", str(keep["id"])),
                offer(2, "greenhouse", former_id),
                offer(3, "greenhouse", "closed"),
            ]
        )
    )

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert deleted_ids(deleted) == (["3"] if identity_known else [])


@respx.mock
def test_ats_prune_requires_a_list_from_every_board_of_the_source(settings):
    settings.PROFILE_PATH.write_text(
        "getonbrd_categories: []\n"
        "ats_boards:\n"
        "  - {ats: greenhouse, slug: clara, company: Clara}\n"
        "  - {ats: greenhouse, slug: other, company: Other}\n"
        "tech_title_keywords: [analyst]\n",
        encoding="utf-8",
    )
    respx.get(GREENHOUSE_URL).respond(json=fixture("greenhouse_clara.json"))
    respx.get(GREENHOUSE_URL.replace("/clara/", "/other/")).respond(json={"error": "maintenance"})
    _, deleted = mock_backend(page([offer(1, "greenhouse", "possibly-open")]))

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert not deleted.called


@respx.mock
def test_getonbrd_prune_requires_known_pagination(settings, getonbrd_page):
    del getonbrd_page["meta"]
    respx.get(GETONBRD_URL).respond(json=getonbrd_page)
    _, deleted = mock_backend(page([offer(1, "getonbrd", "possibly-on-another-page")]))

    assert asyncio.run(run(settings, dry_run=False, limit=10, now=NOW)) == 0

    assert not deleted.called
