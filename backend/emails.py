"""Brand-styled HTML emails via Resend or SMTP (logged only when neither is configured)."""
import html, logging, smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from .config import ENV

log = logging.getLogger("tracker.email")
SENT = []  # test hook: list of (to, subject, html)


def esc(s):
    return html.escape(str(s if s is not None else ""))


def layout(title, body_html, cta_url=None, cta_text="Buka Daily Tracker"):
    cta = f'<p style="margin:24px 0"><a href="{esc(cta_url)}" style="background:#D7191F;color:#fff;text-decoration:none;padding:12px 20px;border-radius:8px;font-weight:700;display:inline-block">{esc(cta_text)}</a></p>' if cta_url else ""
    return f"""<!doctype html><html><body style="margin:0;background:#f6f6f6;font-family:'Plus Jakarta Sans',Arial,sans-serif;color:#1F1A1A">
<div style="max-width:600px;margin:0 auto;padding:24px 16px">
<div style="background:#D7191F;color:#fff;padding:18px 20px;border-radius:12px 12px 0 0"><div style="font-size:12px;letter-spacing:.08em;text-transform:uppercase;opacity:.85">Cimol Bojot AA · CRK Group</div><div style="font-size:20px;font-weight:800;margin-top:4px">{esc(title)}</div></div>
<div style="background:#fff;padding:20px;border:1px solid #EBD9DA;border-top:0;border-radius:0 0 12px 12px;font-size:15px;line-height:1.5">{body_html}{cta}
<p style="color:#8a7f7f;font-size:12px;margin-top:24px">Email otomatis dari CRK Daily Tracker. Jangan balas email ini.</p></div></div></body></html>"""


def table(headers, rows):
    th = "".join(f'<th style="text-align:left;padding:6px 8px;background:#B32E26;color:#fff;font-size:13px">{esc(h)}</th>' for h in headers)
    trs = "".join("<tr>" + "".join(f'<td style="padding:6px 8px;border-bottom:1px solid #EBD9DA;font-size:13px">{esc(c)}</td>' for c in r) + "</tr>" for r in rows)
    return f'<table style="border-collapse:collapse;width:100%;margin:8px 0">{"<tr>" + th + "</tr>"}{trs}</table>'


async def send(to, subject, html_body):
    """to: str or list. Returns True when accepted by a provider (or logged in dev)."""
    tos = [t for t in ([to] if isinstance(to, str) else list(to)) if t and "@" in t]
    tos = list(dict.fromkeys(tos))
    if not tos:
        return False
    SENT.append((tos, subject, html_body))
    if ENV["RESEND_API_KEY"]:
        import httpx
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {ENV['RESEND_API_KEY']}"},
                             json={"from": ENV["EMAIL_FROM"], "to": tos, "subject": subject, "html": html_body})
            if r.status_code >= 300:
                log.error("Resend %s %s", r.status_code, r.text[:300]); return False
            return True
    if ENV["SMTP_HOST"]:
        msg = MIMEMultipart("alternative"); msg["Subject"] = subject; msg["From"] = ENV["EMAIL_FROM"]; msg["To"] = ", ".join(tos)
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        try:
            with smtplib.SMTP(ENV["SMTP_HOST"], ENV["SMTP_PORT"], timeout=20) as s:
                s.starttls()
                if ENV["SMTP_USER"]: s.login(ENV["SMTP_USER"], ENV["SMTP_PASS"])
                s.sendmail(ENV["EMAIL_FROM"], tos, msg.as_string())
            return True
        except Exception as e:
            log.error("SMTP error: %s", e); return False
    log.info("[email not configured] to=%s subject=%s", tos, subject)
    return True
