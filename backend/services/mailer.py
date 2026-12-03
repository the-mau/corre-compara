import html
import logging
import os
from decimal import Decimal

import httpx

logger = logging.getLogger(__name__)


def _site_base() -> str:
    return os.getenv("PUBLIC_SITE_URL", "").strip().rstrip("/")


def api_base() -> str:
    explicit = os.getenv("PUBLIC_API_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
    if domain:
        return f"https://{domain}"
    return _site_base()


def unsubscribe_link(token: str) -> str:
    site = _site_base() or api_base()
    return f"{site}/alerts/unsubscribe/{token}"


def confirm_link(token: str) -> str:
    site = _site_base() or api_base()
    return f"{site}/alerts/confirm/{token}"


def go_link(listing_id: str) -> str:
    base = api_base()
    path = f"/go/{listing_id}"
    return f"{base}{path}" if base else path


def _format_mxn(amount: Decimal | str | float) -> str:
    value = Decimal(str(amount))
    quantized = f"{value:,.2f}"
    return f"${quantized} MXN"


async def send_email(*, to: str, subject: str, html_body: str) -> bool:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("ALERT_FROM_EMAIL", "").strip()
    if not api_key or not sender:
        logger.error("No se envió el correo: faltan RESEND_API_KEY o ALERT_FROM_EMAIL")
        return False

    from_header = sender if "<" in sender else f"Corre Compara <{sender}>"
    base = os.getenv("RESEND_API_URL", "https://api.resend.com").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{base}/emails",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": from_header,
                    "to": [to],
                    "subject": subject,
                    "html": html_body,
                },
            )
    except Exception:
        logger.exception("Error llamando a Resend")
        return False

    if response.status_code >= 400:
        logger.error("Resend respondió %s: %s", response.status_code, response.text[:400])
        return False
    return True


def confirm_request_html(*, product_name: str, target_price: Decimal, token: str) -> str:
    name = html.escape(product_name)
    price = html.escape(_format_mxn(target_price))
    link = html.escape(confirm_link(token), quote=True)
    return f"""
    <p>Para avisarte cuando <strong>{name}</strong> llegue a {price} o menos, confirma la alerta.</p>
    <p><a href="{link}">Abrir la página de confirmación</a></p>
    <p>La alerta no se activa al abrir el enlace. En la página hay que presionar el botón.</p>
    <p>Corre Compara</p>
    """


def confirmation_html(*, product_name: str, target_price: Decimal, token: str) -> str:
    name = html.escape(product_name)
    price = html.escape(_format_mxn(target_price))
    link = html.escape(unsubscribe_link(token), quote=True)
    return f"""
    <p>Quedó activa tu alerta para <strong>{name}</strong>.</p>
    <p>Te escribimos cuando el precio llegue a {price} o menos.</p>
    <p>Si ya no la quieres, <a href="{link}">date de baja aquí</a>.</p>
    <p>Corre Compara</p>
    """


def triggered_html(
    *,
    product_name: str,
    price: Decimal,
    target_price: Decimal,
    store: str,
    listing_id: str,
    token: str,
) -> str:
    name = html.escape(product_name)
    seen = html.escape(_format_mxn(price))
    target = html.escape(_format_mxn(target_price))
    store_name = html.escape(store)
    offer = html.escape(go_link(listing_id), quote=True)
    bye = html.escape(unsubscribe_link(token), quote=True)
    return f"""
    <p><strong>{name}</strong> bajó a {seen} (tu objetivo era {target}).</p>
    <p>Lo vimos en {store_name}.</p>
    <p><a href="{offer}">Ver en la tienda</a></p>
    <p>Esta alerta ya se cumplió. <a href="{bye}">Dar de baja otras alertas</a>.</p>
    """
