"""Finding the Page and Instagram account from the token (Jeff, 2026-12-01).

No account IDs are stored in config: the system user's token sees exactly one Page (spec
O7), and that Page's linked Instagram account is the one. Anything else fails the run, so a
second Page can't be picked up by accident. The Page's own token, needed for Page insights,
is held in memory only.
"""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError

from arcadehub.sources.meta.client import GraphClient
from arcadehub.sync.source import SyncError

LABEL = "Finding the Page"


class _Linked(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str


class _Page(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    name: str | None = None
    access_token: str
    instagram_business_account: _Linked | None = None


class _Pages(BaseModel):
    model_config = ConfigDict(extra="ignore")
    data: list[_Page]


@dataclass(frozen=True)
class MetaAccounts:
    page_id: str
    page_name: str | None
    page_token: str
    instagram_id: str | None

    def __repr__(self) -> str:  # never show the token
        return f"MetaAccounts(page_id={self.page_id!r}, instagram_id={self.instagram_id!r})"


def find_accounts(client: GraphClient) -> MetaAccounts:
    body = client.get(
        LABEL,
        "me/accounts",
        {"fields": "id,name,access_token,instagram_business_account"},
        keep_tokens=True,
    )
    try:
        pages = _Pages.model_validate(body).data
    except ValidationError:
        raise SyncError(
            "bad_format", f"{LABEL}: Meta's list of Pages isn't in the expected format."
        ) from None
    if len(pages) != 1:
        raise SyncError(
            "meta_accounts",
            f"{LABEL}: the token sees {len(pages)} Pages; ArcadeHub expects exactly one "
            "(spec O7). Check the system user's assets in Business Settings.",
        )
    page = pages[0]
    linked = page.instagram_business_account
    return MetaAccounts(page.id, page.name, page.access_token, linked.id if linked else None)
