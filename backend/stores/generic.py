from typing import Any, Mapping

from stores.base import StoreAdapter


class GenericAdapter(StoreAdapter):
    store_key = "generic"

    def build_link(self, listing: Mapping[str, Any], *, affiliate: bool) -> str:
        del affiliate
        return (listing.get("affiliate_url") or "").strip() or (listing.get("url") or "").strip()
