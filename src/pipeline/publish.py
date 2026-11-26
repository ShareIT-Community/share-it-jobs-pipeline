import logging
from collections import Counter

import httpx

from pipeline.models import RawJob

log = logging.getLogger(__name__)


async def publish(
    client: httpx.AsyncClient, base_url: str, api_key: str, jobs: list[RawJob]
) -> Counter[str]:
    """POST each offer; 201 = created, 409 = already published (idempotent reruns)."""
    outcome: Counter[str] = Counter()
    for job in jobs:
        try:
            res = await client.post(
                f"{base_url.rstrip('/')}/api/v1/jobs",
                json=job.model_dump(mode="json"),
                headers={"X-API-Key": api_key},
            )
        except httpx.HTTPError as exc:
            log.error("publish %s failed: %s", job.external_id, exc)
            outcome["failed"] += 1
            continue
        if res.status_code == 201:
            outcome["created"] += 1
        elif res.status_code == 409:
            outcome["duplicate"] += 1
        else:
            log.error("publish %s: HTTP %s %s", job.external_id, res.status_code, res.text[:200])
            outcome["failed"] += 1
    return outcome
