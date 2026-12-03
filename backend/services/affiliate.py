import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def affiliate_enabled() -> bool:
    raw = os.getenv("AFFILIATE_ENABLED", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def amazon_tag() -> str:
    return os.getenv("AMAZON_TAG", "correcompara-20").strip() or "correcompara-20"


def is_amazon_store(store: str | None) -> bool:
    value = (store or "").strip().lower()
    return value == "amazon" or value.startswith("amazon_")


def apply_amazon_tag(url: str, *, enabled: bool, tag: str) -> str:
    """Quita `tag` y lo vuelve a poner solo si los afiliados de Amazon están activos."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key.lower() != "tag"]
    if enabled and tag:
        query.append(("tag", tag))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def build_destination(*, store: str, url: str, affiliate_url: str | None) -> str:
    target = (affiliate_url or "").strip() or (url or "").strip()
    if not target:
        return ""
    if not is_amazon_store(store):
        return target
    return apply_amazon_tag(target, enabled=affiliate_enabled(), tag=amazon_tag())
