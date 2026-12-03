from services.affiliate import is_amazon_store
from stores.amazon_mx import AmazonMxAdapter
from stores.base import StoreAdapter, UnsupportedOperation
from stores.generic import GenericAdapter

_amazon = AmazonMxAdapter()
_generic = GenericAdapter()


def get_adapter(store: str | None) -> StoreAdapter:
    if is_amazon_store(store):
        return _amazon
    return _generic


__all__ = [
    "AmazonMxAdapter",
    "GenericAdapter",
    "StoreAdapter",
    "UnsupportedOperation",
    "get_adapter",
]
