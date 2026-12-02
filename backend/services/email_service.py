"""
Email delivery via Resend (resend.com).
Free tier: 3 000 emails/month, 100/day.
"""
import html
import logging
from datetime import date
from urllib.parse import quote

import httpx

from backend.config import get_settings

log = logging.getLogger(__name__)

_RESEND_URL = "https://api.resend.com/emails"

# ── HTML template ─────────────────────────────────────────────────────────────

_BASE_STYLE = """
  body { margin:0; padding:0; background:#f3f4f6; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; color:#111827; }
  .wrap  { max-width:600px; margin:0 auto; background:#fff; border-radius:12px; overflow:hidden; }
  .hdr   { background:#1e3a5f; padding:28px 32px 20px; }
  .hdr h1 { margin:0; color:#fff; font-size:22px; font-weight:700; letter-spacing:-0.5px; }
  .hdr p  { margin:4px 0 0; color:#93c5fd; font-size:13px; }
  .body  { padding:24px 32px; }
  .intro { font-size:15px; color:#374151; margin:0 0 20px; }
  .card  { border:1px solid #e5e7eb; border-radius:10px; padding:20px; margin-bottom:16px; }
  .card-top  { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }
  .card-title { font-size:16px; font-weight:600; margin:0 0 2px; color:#111827; }
  .card-company { font-size:13px; color:#6b7280; margin:0; }
  .badge  { flex-shrink:0; font-size:18px; font-weight:700; border-radius:8px; padding:4px 12px;
            text-align:center; min-width:48px; }
  .card-loc  { font-size:12px; color:#9ca3af; margin:10px 0 10px; }
  .card-why  { font-size:13px; color:#374151; margin:0 0 8px; }
  .card-gap  { font-size:12px; color:#9ca3af; margin:0 0 14px; }
  .btn   { display:inline-block; background:#1e3a5f; color:#fff !important; text-decoration:none;
           font-size:13px; font-weight:600; padding:9px 18px; border-radius:7px; }
  .footer { background:#f9fafb; border-top:1px solid #e5e7eb; padding:18px 32px; font-size:11px; color:#9ca3af; }
  .footer a { color:#6b7280; }
  @media (max-width:480px) {
    .body { padding:18px 16px; }
    .hdr  { padding:20px 16px 16px; }
    .card { padding:14px; }
    .footer { padding:14px 16px; }
  }
"""


def _score_badge(score: int) -> str:
    if score >= 8:
        return f'<span class="badge" style="background:#dcfce7;color:#15803d">{score}/10</span>'
    if score >= 6:
        return f'<span class="badge" style="background:#fef3c7;color:#b45309">{score}/10</span>'
    return f'<span class="badge" style="background:#fee2e2;color:#b91c1c">{score}/10</span>'


_LIST_TITLES = {
    "canada": "🇨🇦 Canadá",
    "canada_undated": "🇨🇦 Canadá · fecha no publicada (aviso oficial abierto)",
    "chile": "🇨🇱 Chile",
    "remote": "🌎 Remoto internacional",
}
_MODALITY = {"remote": "Remoto", "hybrid": "Híbrido", "onsite": "Presencial", "unknown": "Modalidad no indicada"}


def _job_card(job: dict) -> str:
    e = lambda v: html.escape(str(v)) if v not in (None, "") else ""  # noqa: E731
    days = job.get("days_posted")
    if job.get("date_status") == "updated_only":
        upd = job.get("days_updated")
        when = "fecha de publicación no indicada" + ("" if upd is None else f" · actualizado hace {upd} día{'s' if upd != 1 else ''}")
    elif job.get("date_status") == "undated":
        when = "fecha no publicada"
    else:
        when = "fecha desconocida" if days is None else ("hoy" if days == 0 else f"hace {days} día{'s' if days != 1 else ''}")
    meta = [e(job.get("location")), _MODALITY.get(job.get("modality") or "unknown", ""), when]
    if job.get("salary"):
        meta.append("💰 " + e(job["salary"]))
    url = str(job.get("url") or "")
    linkedin_only = "linkedin.com" in url and job.get("text_verified") is False
    tags = []
    if job.get("agency") or job.get("employer_kind") == "agencia":
        tags.append("🏢 Agencia de reclutamiento")
    elif job.get("employer_kind") == "consultora":
        tags.append("🏛️ Consultora")
    if linkedin_only:
        tags.append("🔗 Ábrela en LinkedIn para ver el detalle")
    elif job.get("text_verified") is False:
        tags.append("⚠ Sin texto verificado")
    if job.get("employment_type") and job["employment_type"] != "unknown":
        tags.append({"employee_eor": "Empleado (EOR)", "employee": "Empleado", "contractor": "Contractor"}.get(job["employment_type"], ""))
    if job.get("timezone"):
        tags.append("🕒 " + e(job["timezone"]))
    if job.get("applies_to"):
        tags.append("Aplica desde: " + e(", ".join(job["applies_to"])))
    tags_html = f'<p class="card-gap">{" · ".join(t for t in tags if t)}</p>' if tags else ""
    extra_html = _canada_extras(job, e)
    return f"""
<div class="card">
  <div class="card-top">
    <div>
      <p class="card-title">{e(job.get("title"))}</p>
      <p class="card-company">{e(job.get("company"))}</p>
    </div>
    {_score_badge(int((job.get("rank_score") if job.get("rank_score") is not None else job.get("score")) or 0))}
  </div>
  <p class="card-loc">📍 {" · ".join(m for m in meta if m)}</p>
  {tags_html}
  <p class="card-why">{e(job.get("reason"))}</p>
  {extra_html}
  <a class="btn" href="{html.escape(url or "#", quote=True)}" target="_blank">{"Abrir en LinkedIn →" if linkedin_only else "Postular →"}</a>
  {_kit_button(url)}
</div>"""


def _canada_extras(job: dict, e) -> str:
    """Canada only: migration pathway (apart from the score), degree gap and the posting's explicit logistics."""
    lines = []
    pw = job.get("pathway")
    if pw:
        possible = pw.get("possible") or "sin vía inferida"
        confirmed = "; ".join(pw.get("confirmed") or []) or "nada en el aviso"
        verify = "; ".join(pw.get("to_verify") or [])
        lines.append(f"🛂 <b>Vía posible</b> (no acreditada, no suma al puntaje): {e(possible)}. "
                     f"<b>Confirmado en el aviso:</b> {e(confirmed)}. <b>Por verificar:</b> {e(verify)}.")
    if job.get("degree_gap"):
        lines.append("🎓 <b>Brecha:</b> " + e(job["degree_gap"]))
    for lg in job.get("logistics") or []:
        lines.append(f"📌 <b>{e(lg.get('tipo'))}:</b> {e(lg.get('texto'))}")
    if not lines:
        return ""
    return '<p class="card-gap" style="line-height:1.5">' + "<br>".join(lines) + "</p>"


def _kit_button(url: str) -> str:
    if not url:
        return ""
    base = get_settings().public_base_url.rstrip("/")
    if not base:
        return ""
    kit_url = f"{base}/api/kits/new?job_url={quote(url, safe='')}"
    return (f'<a class="btn" style="background:#eef2f7;color:#1e3a5f;margin-left:6px" '
            f'href="{html.escape(kit_url, quote=True)}" target="_blank">🧰 Preparar kit</a>')


def _section(key: str, jobs: list[dict]) -> str:
    if key == "canada_undated" and not jobs:
        return ""   # optional section: only shown when there is something in it
    body = "\n".join(_job_card(j) for j in jobs) if jobs else \
        '<p class="intro">Sin ofertas que calcen hoy.</p>'
    return f'<h2 style="font-size:17px;margin:22px 0 8px">{_LIST_TITLES.get(key, key)} ({len(jobs)})</h2>\n{body}'


def _stats_block(list_stats: dict | None) -> str:
    """One line per list: offers found, with verified text, without text — so the reader knows how much to trust it."""
    if not list_stats:
        return ""
    rows = ""
    for k in ("canada", "chile", "remote"):
        st = list_stats.get(k) or {}
        rows += (f'<tr><td style="padding:2px 10px 2px 0">{_LIST_TITLES.get(k, k)}</td>'
                 f'<td style="padding:2px 10px;text-align:right">{st.get("found", 0)}</td>'
                 f'<td style="padding:2px 10px;text-align:right;color:#15803d">{st.get("with_text", 0)}</td>'
                 f'<td style="padding:2px 0 2px 10px;text-align:right;color:#b45309">{st.get("without_text", 0)}</td></tr>')
    return (f'<h2 style="font-size:14px;margin:26px 0 6px;color:#6b7280">Transparencia del envío</h2>'
            f'<table style="font-size:12px;color:#6b7280;border-collapse:collapse">'
            f'<tr style="color:#9ca3af"><td></td><td style="padding:2px 10px;text-align:right">encontradas</td>'
            f'<td style="padding:2px 10px;text-align:right">con texto</td>'
            f'<td style="padding:2px 0 2px 10px;text-align:right">sin texto</td></tr>{rows}</table>')


def build_digest_html(lists: dict[str, list[dict]], unscored: int = 0, list_stats: dict | None = None) -> str:
    today = date.today().strftime("%d %b %Y")
    count = sum(len(v) for v in lists.values())
    subject_line = f"{count} ofertas en 3 listas"
    sections = "\n".join(_section(k, lists.get(k, [])) for k in ("canada", "canada_undated", "chile", "remote"))
    note = f'<p class="intro">⚠️ {unscored} oferta{"s" if unscored != 1 else ""} no pudo{"ieron" if unscored != 1 else ""} puntuarse hoy por fallos del servicio de IA.</p>' if unscored else ""
    sections = sections + "\n" + _stats_block(list_stats)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{subject_line}</title>
<style>{_BASE_STYLE}</style>
</head>
<body>
<div class="wrap">
  <div class="hdr">
    <h1>🐵 Resumonkey</h1>
    <p>Digest diario · {today}</p>
  </div>
  <div class="body">
    <p class="intro">Tres listas, máximo 5 ofertas cada una, ordenadas por puntaje (0 a 10).</p>
    {sections}
    {note}
  </div>
  <div class="footer">
    Resumonkey · <a href="https://resumonkey.dev">resumonkey.dev</a> ·
    Generado automáticamente. No respondas a este correo.
  </div>
</div>
</body>
</html>"""


# ── Resend sender ─────────────────────────────────────────────────────────────

async def _post_email(payload: dict) -> dict:
    """POST to Resend. Returns {"sent": bool, "id": str|None, "error": str|None} and keeps Resend's own error text."""
    settings = get_settings()
    if not settings.resend_api_key:
        log.warning("email_service: RESEND_API_KEY not set — skipping send")
        return {"sent": False, "id": None, "error": "RESEND_API_KEY no está configurada"}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(_RESEND_URL, json=payload,
                                     headers={"Authorization": f"Bearer {settings.resend_api_key}"})
        if resp.status_code >= 400:
            msg = resp.text[:400]
            log.error("email_service: Resend rejected the email (HTTP %s): %s", resp.status_code, msg)
            return {"sent": False, "id": None, "error": f"Resend HTTP {resp.status_code}: {msg}"}
        email_id = resp.json().get("id")
        log.info("email_service: accepted by Resend id=%s to %s", email_id, payload["to"])
        return {"sent": True, "id": email_id, "error": None}
    except Exception as exc:
        log.error("email_service: send failed: %s", exc)
        return {"sent": False, "id": None, "error": str(exc)[:300]}


async def send_digest_email(lists: dict[str, list[dict]], unscored: int = 0, list_stats: dict | None = None) -> dict:
    """Send the digest via Resend. Returns {"sent", "id", "error"}."""
    settings = get_settings()
    c = {k: len(lists.get(k, [])) for k in ("canada", "chile", "remote")}
    today = date.today().strftime("%d %b %Y")
    subject = f"🐵 Digest: Canadá {c['canada']} · Chile {c['chile']} · Remoto {c['remote']} — {today}"
    return await _post_email({
        "from": settings.digest_from_email,
        "to": [settings.digest_recipient_email],
        "subject": subject,
        "html": build_digest_html(lists, unscored, list_stats),
    })


async def send_test_email() -> dict:
    """Tiny message to check the sender/recipient pair works, without running the digest."""
    settings = get_settings()
    return await _post_email({
        "from": settings.digest_from_email,
        "to": [settings.digest_recipient_email],
        "subject": "🐵 Resumonkey: correo de prueba",
        "html": "<p>Si lees esto, el envío del digest funciona.</p>",
    })


async def get_email_status(email_id: str) -> dict:
    """Delivery state from Resend. last_event: queued, sent, delivered, delivery_delayed, bounced, complained..."""
    settings = get_settings()
    if not settings.resend_api_key:
        return {"id": email_id, "last_event": None, "error": "RESEND_API_KEY no está configurada"}
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(f"{_RESEND_URL}/{email_id}",
                                    headers={"Authorization": f"Bearer {settings.resend_api_key}"})
        if resp.status_code >= 400:
            return {"id": email_id, "last_event": None, "error": f"Resend HTTP {resp.status_code}: {resp.text[:300]}"}
        d = resp.json()
        return {"id": email_id, "last_event": d.get("last_event"), "to": d.get("to"), "created_at": d.get("created_at"), "error": None}
    except Exception as exc:
        return {"id": email_id, "last_event": None, "error": str(exc)[:300]}
