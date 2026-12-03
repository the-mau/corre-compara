from abc import ABC, abstractmethod
from typing import Any, Mapping


class UnsupportedOperation(Exception):
    """La tienda todavía no hace esta operación.

    No cobra, no habla con un protocolo de pago y no guarda tarjetas ni credenciales.
    """


class StoreAdapter(ABC):
    """Conexión de una tienda. Hoy solo arma el enlace; el precio y la compra quedan abiertos."""

    store_key: str

    @abstractmethod
    def build_link(self, listing: Mapping[str, Any], *, affiliate: bool) -> str:
        """Devuelve la URL a la que se redirige. No la modifica si la tienda no es de afiliados."""

    def fetch_price(self, listing: Mapping[str, Any]) -> Any:
        raise UnsupportedOperation(f"{self.store_key} no consulta precio todavía")

    def buy(self, listing: Mapping[str, Any], mandate: Mapping[str, Any] | None = None) -> Any:
        """Reservado. No ejecuta una compra ni recibe datos de pago."""
        raise UnsupportedOperation(f"{self.store_key} no compra todavía")
