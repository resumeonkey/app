"""Conservative, deterministic identity for fresh offers (no network or LLM)."""
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


# Drop only known tracking parameters. Unknown query keys may identify the job.
_TRACKING_PARAMETERS = {"gclid", "fbclid", "gh_src"}
_UNKNOWN_COMPANIES = {"unknown", "unknown employer", "unknown company", "confidential",
                      "confidential company", "confidential employer", "not disclosed",
                      "undisclosed", "n/a", "none", "anonymous", "not specified"}
_REQ_LABEL = re.compile(
    r"\b(?:requisition|req)\s*(?:(?:id|number|no\.?)\s*[:#=]?\s*|[:#=]\s*)"
    r"([A-Za-z0-9][A-Za-z0-9_-]{2,})\b", re.I
)


def _url_key(url):
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return url or ""
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMETERS]
    # Keep fragments because some career sites route vacancies through URL hashes.
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path,
                       urlencode(query), parts.fragment))


def _company_key(company):
    return " ".join(unicodedata.normalize("NFKC", company or "").casefold().split())


def _requisition_key(job):
    company = _company_key(job.get("company"))
    if not company or company in _UNKNOWN_COMPANIES:
        return None
    raw = str(job.get("requisition_id") or "").strip()
    # A posting's source-local ID and its employer-issued requisition number are
    # not interchangeable. Only use explicitly labelled requisition numbers.
    values = {raw.casefold()} if raw else {
        m.group(1).casefold()
        for field in ("title", "snippet")
        for m in _REQ_LABEL.finditer(job.get(field) or "")
    }
    values = {v for v in values if re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,}", v)
              and any(c.isdigit() for c in v)}
    if len(values) == 1:
        return company, values.pop()
    return None


def deduplicate_jobs(jobs):
    """Keep the first listing from ordered sources; never match only title/location."""
    urls, requisitions, unique = set(), set(), []
    for job in jobs:
        url = _url_key(job.get("url"))
        req = _requisition_key(job)
        duplicate = (url and url in urls) or (req and req in requisitions)
        # Do not let discarded rows introduce new identity keys. If a repost
        # conflicts with the retained listing, its requisition or URL cannot
        # safely suppress a later, genuinely distinct vacancy.
        if duplicate:
            continue
        unique.append(job)
        if url:
            urls.add(url)
        if req:
            requisitions.add(req)
    return unique
