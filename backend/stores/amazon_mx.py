from typing import Any, Mapping

from services.affiliate import affiliate_enabled, amazon_tag, apply_amazon_tag
from stores.base import StoreAdapter


class AmazonMxAdapter(StoreAdapter):
    store_key = "amazon_mx"

    def build_link(self, listing: Mapping[str, Any], *, affiliate: bool) -> str:
        target = (listing.get("affiliate_url") or "").strip() or (listing.get("url") or "").strip()
        if not target:
            return ""
        enabled = bool(affiliate) and affiliate_enabled()
        return apply_amazon_tag(target, enabled=enabled, tag=amazon_tag())
