"""Run the existing digest directly, without an HTTP server."""
import argparse
import asyncio
import logging

from backend.config import get_settings
from backend.database import SessionLocal, init_db
from backend.routers.digest import run_digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send", action="store_true", help="Send email and record sent offers")
    args = parser.parse_args()
    settings = get_settings()

    if not settings.groq_only or not settings.groq_api_key or settings.jina_api_key:
        parser.error("Set GROQ_ONLY=true and a free-tier GROQ_API_KEY. Leave JINA_API_KEY empty.")
    if not settings.database_url.startswith(("postgresql://", "postgresql+psycopg2://")):
        parser.error("Set DATABASE_URL to a persistent PostgreSQL database to keep sent history.")
    if args.send and not all((settings.resend_api_key, settings.digest_recipient_email, settings.digest_from_email)):
        parser.error("Set the free Resend key, sender and recipient before enabling email.")

    logging.basicConfig(level=logging.WARNING)
    init_db()
    with SessionLocal() as db:
        result = asyncio.run(run_digest(dry_run=not args.send, db=db))

    print(f"Found: {result.jobs_found} | Scored: {result.jobs_scored} | Emailed: {result.jobs_emailed}")
    if result.email_error or result.email_delivery in {"bounced", "failed", "complained"}:
        print("Email failed. Check the Resend dashboard for the delivery details.")
        return 1
    if result.email_delivery:
        print(f"Email status: {result.email_delivery}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
