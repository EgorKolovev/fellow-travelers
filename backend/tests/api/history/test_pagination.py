"""Пагинация истории по seq и лимитам."""

from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event
from tests.api.history.helpers import (
    GROUP_ACTIONS_NEWEST_FIRST,
    Group,
    add_record,
    get_history,
    items_of,
)

# ---------------------------------------------------------------- страницы


async def test_pages_follow_each_other_without_overlap(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    full = items_of(await get_history(api_client, event.id))
    seen: list[dict[str, Any]] = []
    sizes: list[int] = []
    params: dict[str, Any] = {"limit": 2}

    for _ in range(len(full)):
        page = (await get_history(api_client, event.id, params=params)).json()
        seen += page["items"]
        sizes.append(len(page["items"]))
        if page["next_before_seq"] is None:
            break
        assert page["next_before_seq"] == page["items"][-1]["seq"]
        params = {"limit": 2, "before_seq": page["next_before_seq"]}

    # последняя страница неполная, а next_before_seq на ней null (цикл вышел по break)
    assert sizes == [2, 2, 2, 1]
    assert page["next_before_seq"] is None
    assert seen == full


async def test_next_before_seq_only_when_older_entries_exist(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    total = len(GROUP_ACTIONS_NEWEST_FIRST)

    exact = (await get_history(api_client, event.id, params={"limit": total})).json()
    short = (await get_history(api_client, event.id, params={"limit": total - 1})).json()

    assert len(exact["items"]) == total
    assert exact["next_before_seq"] is None
    assert len(short["items"]) == total - 1
    assert short["next_before_seq"] == short["items"][-1]["seq"]
    last = (
        await get_history(api_client, event.id, params={"before_seq": short["next_before_seq"]})
    ).json()
    assert len(last["items"]) == 1
    assert last["next_before_seq"] is None


async def test_before_seq_is_exclusive_and_oldest_has_nothing_older(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    full = items_of(await get_history(api_client, event.id))

    below_newest = await get_history(api_client, event.id, params={"before_seq": full[0]["seq"]})
    below_oldest = await get_history(api_client, event.id, params={"before_seq": full[-1]["seq"]})

    assert items_of(below_newest) == full[1:]
    assert below_oldest.json() == {"items": [], "next_before_seq": None}


async def test_before_seq_beyond_bigint_is_not_an_error(
    api_client: AsyncClient, event: Event, group: Group
) -> None:
    full = items_of(await get_history(api_client, event.id))

    response = await get_history(api_client, event.id, params={"before_seq": 2**64})

    assert items_of(response) == full


async def test_default_page_is_100_and_limit_200_takes_more(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    for _ in range(101):
        add_record(db_session, event)
    await db_session.flush()

    default = (await get_history(api_client, event.id)).json()
    widest = (await get_history(api_client, event.id, params={"limit": 200})).json()

    assert len(default["items"]) == 100
    assert default["next_before_seq"] == default["items"][-1]["seq"]
    assert len(widest["items"]) == 101
    assert widest["next_before_seq"] is None
