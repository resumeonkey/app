"""
Deterministic hard filters and rubrics for the three digest lists.

The LLM only extracts *facts* about a posting (see digest_pipeline); every point
awarded and every discard decision is computed here so results are reproducible
and the rubric can be tuned without touching prompts.
"""
import re
from datetime import datetime, timezone
from typing import Any

from backend.config import get_settings

CANADA = "canada"
CHILE = "chile"
REMOTE = "remote"
LIST_KEYS = (CANADA, CHILE, REMOTE)


# ── small coercion helpers ────────────────────────────────────────────────────

def _b(x: Any) -> bool:
    if isinstance(x, str):
        return x.strip().lower() in ("true", "yes", "si", "sí", "1")
    return bool(x)


def _i(x: Any, lo: int, hi: int, default: int = 0) -> int:
    try:
        return max(lo, min(hi, int(round(float(x)))))
    except (TypeError, ValueError):
        return default


def _s(x: Any) -> str:
    return str(x).strip().lower() if x is not None else ""


# ── posting age ───────────────────────────────────────────────────────────────

_UNIT_DAYS = {"second": 0, "minute": 0, "hour": 0, "day": 1, "week": 7, "month": 30, "year": 365,
              "segundo": 0, "minuto": 0, "hora": 0, "dia": 1, "día": 1, "semana": 7, "mes": 30, "año": 365}
_AGE_RE = re.compile(r"(\d+)\s*\+?\s*(second|minute|hour|day|week|month|year|segundo|minuto|hora|d[ií]a|semana|mes|a[ñn]o)s?", re.I)


def parse_days(value: Any, now: datetime | None = None) -> int | None:
    """Days since a posting date. Accepts '3 days ago', 'hace 2 semanas', ISO dates, epoch seconds/ms."""
    if value is None or value == "":
        return None
    now = now or datetime.now(timezone.utc)
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e11:
            ts /= 1000.0
        return max(0, int((now.timestamp() - ts) // 86400))
    text = str(value).strip()
    low = text.lower()
    if low in ("today", "just now", "hoy", "now") or "just posted" in low:
        return 0
    if low in ("yesterday", "ayer"):
        return 1
    m = _AGE_RE.search(low)
    if m:
        unit = m.group(2).lower().replace("í", "i").replace("ñ", "n")
        for k, d in _UNIT_DAYS.items():
            if unit.startswith(k.replace("í", "i").replace("ñ", "n")):
                return int(m.group(1)) * d
    if re.fullmatch(r"\d{9,13}", low):
        return parse_days(int(low), now)
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d", "%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            dt = datetime.strptime(text.replace("Z", "+0000"), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(0, (now - dt).days)
        except ValueError:
            continue
    return None


# ── location helpers ──────────────────────────────────────────────────────────

_QC_NAMES = re.compile(r"\b(quebec|québec|montreal|montréal|laval|gatineau|sherbrooke|longueuil|brossard|lévis|levis|trois-rivi[eè]res)\b", re.I)
_QC_CODE = re.compile(r"\bQC\b")
_CA_NAMES = re.compile(
    r"\b(canada|ontario|british columbia|alberta|manitoba|saskatchewan|nova scotia|new brunswick|newfoundland|"
    r"toronto|vancouver|calgary|ottawa|edmonton|winnipeg|halifax|mississauga|kitchener|waterloo|burnaby|"
    r"brampton|markham|richmond hill|surrey|hamilton|regina|saskatoon|oakville|vaughan|newmarket|fredericton|moncton)\b", re.I)
_CA_CODES = re.compile(r"\b(ON|BC|AB|MB|SK|NS|NB|NL|PE)\b")
_FOREIGN = re.compile(
    r"\b(india|united states|usa|u\.s\.|united kingdom|uk|mexico|méxico|brazil|brasil|philippines|germany|france|spain|"
    r"españa|poland|romania|portugal|argentina|colombia|australia|singapore|ireland|netherlands|israel|china|japan|"
    r"pakistan|nigeria|kenya|egypt|ukraine)\b", re.I)


# Places missing from _CA_NAMES that the digest must recognise ("St. John's" has no province code on most ATS boards,
# and Metro Vancouver suburbs were not all listed).
_CA_EXTRA = re.compile(
    r"(\bst\.?\s*john[\u2019']?s\b|\bsaint john[\u2019']s\b|\bcoquitlam\b|\bport moody\b|\bnew westminster\b|\bmaple ridge\b|"
    r"\bpitt meadows\b|\bwhite rock\b|\btsawwassen\b|\bmetro vancouver\b|\bgreater vancouver\b|\bmount pearl\b)", re.I)


_VANCOUVER_WA = re.compile(r"\bvancouver\b[^,]*,\s*(?:WA\b|washington\b)", re.I)


def _is_vancouver_wa(loc: str) -> bool:
    return bool(_VANCOUVER_WA.search(loc or "")) and not re.search(r"\b(?:BC|B\.C\.|british columbia|canada)\b", loc or "", re.I)


def is_canadian_location(loc: str) -> bool:
    if _is_vancouver_wa(loc):
        return False
    return bool(_CA_NAMES.search(loc) or _CA_CODES.search(loc) or _CA_EXTRA.search(loc)
                or _QC_NAMES.search(loc) or _QC_CODE.search(loc))


# Cities that share the same base practicality for the user (configured 2026-11-29). Richmond/Delta/Langley exist
# outside BC, so they only count with a BC marker in the same location string.
_METRO_VAN_NAMES = re.compile(
    r"\b(vancouver|burnaby|surrey|coquitlam|port moody|new westminster|maple ridge|pitt meadows|white rock|tsawwassen|"
    r"metro vancouver|greater vancouver)\b", re.I)
_METRO_VAN_AMBIGUOUS = re.compile(r"\b(richmond|delta|langley)\b", re.I)
_BC_MARK = re.compile(r"\b(bc|b\.c\.|british columbia)\b", re.I)
_PRIORITY_CITIES = (
    ("Saskatoon", re.compile(r"\bsaskatoon\b", re.I)),
    ("Regina", re.compile(r"\bregina\b", re.I)),
    ("St. John's", re.compile(r"(\bst\.?\s*john[\u2019']?s\b|\bsaint john[\u2019']s\b)", re.I)),
    ("Calgary", re.compile(r"\bcalgary\b", re.I)),
    ("Edmonton", re.compile(r"\bedmonton\b", re.I)),
)


def priority_city(loc: str) -> str | None:
    """Name of the configured priority city (Metro Vancouver, Saskatoon, Regina, St. John's, Calgary, Edmonton) or None."""
    loc = loc or ""
    if _is_vancouver_wa(loc):
        return None
    if _METRO_VAN_NAMES.search(loc) or (_METRO_VAN_AMBIGUOUS.search(loc) and _BC_MARK.search(loc)):
        return "Metro Vancouver"
    for name, rx in _PRIORITY_CITIES:
        if rx.search(loc):
            return name
    return None


def is_quebec_only(loc: str) -> bool:
    has_qc = bool(_QC_NAMES.search(loc) or _QC_CODE.search(loc))
    non_qc = _CA_NAMES.sub(lambda m: "" if m.group(0).lower() == "canada" else m.group(0), loc)
    other = bool(_CA_CODES.search(loc) or _CA_NAMES.search(non_qc))
    return has_qc and not other


def _has_foreign_only(loc: str) -> bool:
    return bool(_FOREIGN.search(loc)) and not is_canadian_location(loc)


_RM_TOKENS = re.compile(
    r"\b(santiago|las condes|providencia|ñuñoa|nunoa|vitacura|lo barnechea|maip[uú]|la florida|huechuraba|"
    r"[ñn]u[ñn]oa|san miguel|independencia|recoleta|quilicura|la reina|pe[ñn]alol[eé]n|macul|estaci[oó]n central|"
    r"regi[oó]n metropolitana|rm|el bosque|puente alto|san bernardo|renca|cerrillos|lo prado|pudahuel)\b", re.I)


_CL_OTHER_CITY = re.compile(
    r"\b(valpara[ií]so|vi[ñn]a del mar|concepci[oó]n|antofagasta|temuco|la serena|rancagua|puerto montt|iquique|talca|"
    r"arica|copiap[oó]|osorno|valdivia|punta arenas|chill[aá]n|curic[oó]|calama|coquimbo)\b", re.I)


def in_metropolitan_region(loc: str) -> bool:
    return bool(_RM_TOKENS.search(loc))


# ── title helpers ─────────────────────────────────────────────────────────────

def normalize(text: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _keywords() -> list[str]:
    return [normalize(k) for k in get_settings().digest_title_keywords.split(",") if k.strip()]


def title_keyword_hits(title: str) -> int:
    """How many of the configured keywords appear in the title (accent-insensitive)."""
    t = " " + normalize(title) + " "
    hits = 0
    for kw in _keywords():
        pat = r"(?<![a-z0-9])" + re.escape(kw) + (r"(?![a-z0-9])" if len(kw) <= 3 else "")
        if re.search(pat, t):
            hits += 1
    return hits


_SENIOR_TITLE = re.compile(r"(?<![a-z])(senior|sr|lead|staff|principal|manager|director|head)(?![a-z])")
_NOC_22222 = re.compile(r"(?<![a-z])(qa|quality assurance|quality analyst|quality engineer|software quality|tester|testing|test analyst|uat)(?![a-z])")
_NOC_22221 = re.compile(r"(help ?desk|service desk|technical support|tech support|application support|it support|desktop support|"
                        r"support (analyst|engineer|specialist|technician)|soporte (tecnico|de aplicaciones)|tier [123]|l[123] support)")
_NOC_22220 = re.compile(r"(system(s)? administrator|sysadmin|network (administrator|technician|engineer|analyst)|noc (analyst|technician)|"
                        r"web (technician|administrator)|infrastructure technician)")
_IMPLEMENTATION = re.compile(r"(implementation|implementacion|onboarding|solutions? (consultant|engineer|architect|analyst|specialist)|"
                             r"deployment|integration (specialist|consultant|analyst)|business (systems )?analyst|systems analyst|"
                             r"functional (analyst|consultant)|technical consultant)")


def visa_from_title(title: str) -> tuple[int, str]:
    """Visa component 0-2 from fixed title rules (company size is not checked)."""
    t = normalize(title)
    if _SENIOR_TITLE.search(t):
        return 0, "senior"
    if _NOC_22222.search(t):
        return 2, "NOC 22222"
    if _NOC_22221.search(t):
        return 2, "NOC 22221"
    if _NOC_22220.search(t):
        return 2, "NOC 22220"
    if _IMPLEMENTATION.search(t):
        return 1, "implementación TEER 1"
    return 0, "sin vía clara"


def title_prefilter(job: dict) -> str | None:
    return None if title_keyword_hits(job.get("title", "")) else "titulo_sin_palabras_clave"


# ── language / title heuristics ───────────────────────────────────────────────

_FR_TITLE = re.compile(
    r"\b(analyste|développeur|developpeur|conseiller|conseill[eè]re|ingénieur|ingenieur|chargé|chargée|responsable|"
    r"spécialiste|specialiste|gestionnaire|technicien|technicienne|soutien|automatisés|automatises|manuels|"
    r"et|pour|avec|chez|stagiaire|étudiant|poste|offre)\b", re.I)
_FR_WORDS = set("le la les des du de et pour avec vous nous est une un dans sur au aux sont être notre votre nos vos ce cette ces qui que".split())


def looks_french(title: str, text: str = "") -> bool:
    if len(_FR_TITLE.findall(title or "")) >= 2 or re.search(r"\b(analyste|développeur|conseiller|ingénieur)\b", title or "", re.I):
        return True
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ']+", (text or "")[:700].lower())
    if len(words) >= 40:
        return sum(1 for w in words if w in _FR_WORDS) / len(words) > 0.18
    return False


_FRENCH_REQUIRED = re.compile(
    r"(english\s*(and|&|/)\s*french|french\s*(and|&|/)\s*english|french\s+(is\s+)?(required|mandatory|essential)|"
    r"fluent\s+in\s+french|(bilingual|bilingue)\s*\(?\s*(english|french|anglais|fran[cç]ais)[\s/&-]+(french|english|fran[cç]ais|anglais))", re.I)

# Titles that are the candidate's target roles: the model's fit score can never fall below this floor for them,
# so one bad extraction cannot drop an obviously relevant offer. The model can still score above it.
_TARGET_ROLE_TITLE = re.compile(
    r"(product owner|product manager|\bqa\b|\btester\b|\buat\b|"
    r"implementation|implementaci[oó]n|onboarding|solutions? (consultant|engineer|analyst)|functional analyst|"
    r"analista funcional|business analyst|analista de negocio|systems analyst|analista de sistemas)", re.I)
TARGET_ROLE_FIT_FLOOR = 3


# Role families the Canada list now discovers. The TITLE only identifies the family (discovery + admission);
# fit comes from the posting's duties, so these titles get no fit floor in the Canada list.
_CANADA_FAMILY = re.compile(
    r"(business systems? analyst|it business analyst|business analyst it|\bhris\b|hr information systems? analyst|hr systems? analyst)")


def apply_fit_floor(job: dict, f: dict, list_key: str | None = None) -> None:
    """Raise fit / fit_base to the floor when the title is a target role (modifies the extracted facts in place)."""
    title = normalize(job.get("title", ""))
    if list_key == CANADA and _CANADA_FAMILY.search(title):
        return
    if not _TARGET_ROLE_TITLE.search(title):
        return
    for key in ("fit", "fit_base"):
        if key in f:
            f[key] = max(_i(f.get(key), 0, 4), TARGET_ROLE_FIT_FLOOR)


_TOO_SENIOR = re.compile(r"\b(director|head of|head,|vp|vice[- ]president|principal)\b", re.I)
_NOT_TECH = re.compile(
    r"(voice (record|actor|over)|grabaci[oó]n de voz|data label|labell?ing|annotation|annotator|survey|encuesta|"
    r"transcri|micro-?task|paid per task|per task|captcha|mystery shopper|clickworker)", re.I)
_SCAM = re.compile(r"(telegram|whatsapp|western union|wire transfer|registration fee|processing fee|pay (a |the )?fee|"
                   r"bank (account|details)|send (us )?(your )?(bank|ssn|passport)|purchase (your )?(own )?equipment)", re.I)
# Only recruiting / staffing firms are "agencia". IT consultancies and outsourcing firms are "consultora".
_AGENCY = re.compile(
    r"(randstad|manpower|adecco|hays|michael page|robert half|page personnel|experis|kelly services|"
    r"talent|reclutamiento|selecci[oó]n|headhunter|consultora de rrhh|staffing|recruit|people ?connect|gesti[oó]n de talento|"
    r"head ?hunting|cazatalentos|placement)", re.I)
_CONSULTANCY = re.compile(
    r"(deloitte|accenture|amaris|pwc|pricewaterhouse|kpmg|ernst|\bey\b|\bibm\b|capgemini|bairesdev|globant|stefanini|\btcs\b|tata consultancy|"
    r"\bhcl|infosys|wipro|cognizant|softserve|endava|epam|thoughtworks|sii group|technology solutions|everis|ntt data|indra|sonda|tcit|"
    r"consulting|consultor[ií]a|consultora|outsourcing|mantu|quadbridge|ateko|agilistik)", re.I)
# Recruiting / staffing agencies known by name. This fixed list wins over the model and over
# _CONSULTANCY, so a company here is always "agencia" however it is described elsewhere.
_KNOWN_AGENCY = re.compile(
    r"(\bwiti\b|bc tecnolog|astra[ -]?north|q2\b|it ?talent|kibernum|coders|get ?manfred|ti ?zone|"
    r"nisum staffing|modern talent|pacifico talent)", re.I)


def employer_kind(company: str, llm_kind: Any = None, llm_flag: Any = False) -> str | None:
    """'agencia' only for recruiting/staffing firms; 'consultora' for IT/business consultancies and outsourcing; else None."""
    name = company or ""
    if _KNOWN_AGENCY.search(name):
        return "agencia"
    if _AGENCY.search(name) and not _CONSULTANCY.search(name):
        return "agencia"
    if _CONSULTANCY.search(name):
        return "consultora"
    kind = _s(llm_kind)
    if kind in ("agency", "agencia"):
        return "agencia"
    if kind in ("consultancy", "consultora"):
        return "consultora"
    return "agencia" if _b(llm_flag) and not kind else None


def is_agency(company: str, flag: Any = False) -> bool:
    return employer_kind(company, None, flag) == "agencia"


# ── text verification and the 6/10 cap ─────────────────────────────────────────

_NO_TEXT_MARKERS = ("just a moment", "performing security verification", "captcha", "enable javascript", "access denied",
                    "sign in to view", "join now to see", "authwall", "skip to main content", "verify you are human")
MIN_VERIFIED_TEXT_CHARS = 300
NO_TEXT_MAX_SCORE = 6
UNVERIFIED_FIT_CAP = 2   # Canada rank_score: Ajuste ceiling while the description is not verified


def has_verified_text(job: dict) -> bool:
    """True when we hold real posting text (not just a listing line, a login wall or a bot check)."""
    text = re.sub(r"\s+", " ", job.get("snippet") or "").strip()
    if len(text) < MIN_VERIFIED_TEXT_CHARS:
        return False
    return not any(m in text[:1500].lower() for m in _NO_TEXT_MARKERS)


def cap_without_text(job: dict, total: int, parts: list[str]) -> tuple[int, bool]:
    """Without verified text the score cannot exceed 6/10; the reason says so."""
    ok = has_verified_text(job)
    if not ok:
        parts.append("⚠ sin texto verificado (máx. 6)")
        total = min(total, NO_TEXT_MAX_SCORE)
    return total, ok


# ── stricter "Ajuste": platforms outside the profile, growth/marketing PM, 7+ years PM ──

PROFILE_PLATFORMS = "Salesforce, Dynamics 365, Nokia BSCS, SmartBackOffice, Jira"
_FOREIGN_PLATFORM = re.compile(
    r"(oracle|netsuite|net suite|\bSAP\b|workday|servicenow|keela|raisely|peoplesoft|successfactors|guidewire|veeva|kronos|\bUKG\b|coupa|\bariba\b)", re.I)
_PM_TITLE = re.compile(r"(product manager|gerente de producto|jefe de producto)", re.I)
_PM_GROWTH = re.compile(r"(growth|marketing)", re.I)
# QA automation is outside the profile (functional / UAT tester, not SDET). Cap it.
_AUTOMATION_TITLE = re.compile(r"(automatizador|automation|\bsdet\b|test automation|qa automation)", re.I)
_AUTOMATION_TOOL = re.compile(r"(selenium|cypress|appium|playwright|\btosca\b|katalon|robot framework|webdriver|karate\b)", re.I)
FIT_CAP = 2
FIT_CAP_TOTAL = 5  # a role you do not fit cannot be recommended on location/English alone


def apply_fit_cap(job: dict, f: dict) -> None:
    """Cap Ajuste at 2/4 (modifies the facts in place and records why in f['_fit_cap'])."""
    title = job.get("title", "")
    reason = None
    text = f"{title} {job.get('snippet') or ''}"
    # The model's flag is only trusted when the posting itself names such a platform at least twice
    # (a single mention is usually a competitor/integration, e.g. SysAid vs ServiceNow).
    if _FOREIGN_PLATFORM.search(title) or (_b(f.get("central_platform_missing")) and len(_FOREIGN_PLATFORM.findall(text)) >= 2):
        reason = "plataforma central que no manejas"
    elif _AUTOMATION_TITLE.search(title) or _AUTOMATION_TOOL.search(text):
        reason = "automatización (tu perfil es QA funcional/UAT)"
    elif _PM_TITLE.search(title) and _PM_GROWTH.search(title):
        reason = "Product Manager de growth/marketing"
    else:
        try:
            years = int(f.get("min_years_required"))
        except (TypeError, ValueError):
            years = 0
        if _PM_TITLE.search(title) and years >= 7:
            reason = f"Product Manager con {years}+ años"
    if not reason:
        return
    for key in ("fit", "fit_base"):
        if key in f:
            f[key] = min(_i(f.get(key), 0, 4), FIT_CAP)
    f["_fit_cap"] = reason


# ── facts the LLM must return, per list (documented for the prompt) ───────────

def _modality(f: dict) -> str:
    m = _s(f.get("modality"))
    return m if m in ("remote", "hybrid", "onsite") else "unknown"


# ── CANADA ────────────────────────────────────────────────────────────────────

# ── CANADA: posting text helpers ──────────────────────────────────────────────

OFFICIAL_SOURCES = ("greenhouse", "ashby", "lever")   # company ATS boards: a listed posting is still open


def date_status(job: dict) -> str:
    """verified = a publish date we trust; updated_only = only a last-edited date; undated = no date at all."""
    if job.get("posted_kind") == "updated":
        return "updated_only"
    return "undated" if job.get("days_posted") is None else "verified"


def _plain(text: str) -> str:
    import html as _html
    t = _html.unescape(text or "")
    if "&" in t and re.search(r"&(?:#\d+|[a-z]+);", t):   # Greenhouse `content` is HTML-escaped twice
        t = _html.unescape(t)
    t = re.sub(r"</?(?:li|p|br|div|ul|ol|h\d|tr|td)[^>]*>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t\r\f\v]+", " ", t)


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?;])\s+|\n+|\s*[•●·]\s*", _plain(text)) if x.strip()]


_OPTIONAL_MARK = re.compile(r"\b(asset|preferred|prefer|nice to have|desirable|bonus|a plus|advantage|considered|an asset)\b", re.I)
_REQUIRED_MARK = re.compile(r"\b(required|requires?|must|mandatory|necessary|essential|minimum|need(?:ed)? to)\b", re.I)

_LICENCE = re.compile(r"(driver[’']?s?[’']?\s*licen[cs]e|driving licen[cs]e|class\s*5\s*licen[cs]e|clean driving (?:record|abstract))", re.I)
_LICENCE_QUALIFIER = re.compile(r"\b(valid|current|class\s*\d|clean driving)\b", re.I)


def driver_license_status(text: str) -> str | None:
    """'required' (obligatoria), 'preferred' (asset / deseable) or None. Sentence-level: an optional marker in the
    same sentence wins; an unqualified mention without required/valid wording is not treated as mandatory."""
    seen_optional = False
    for sent in _sentences(text):
        if not _LICENCE.search(sent):
            continue
        if _OPTIONAL_MARK.search(sent):
            seen_optional = True
        elif _REQUIRED_MARK.search(sent) or _LICENCE_QUALIFIER.search(sent):
            return "required"
    return "preferred" if seen_optional else None


_DEGREE = re.compile(r"(bachelor|undergraduate degree|university degree|\bb\.?\s?sc\b|degree in|licenciatura)", re.I)
_EQUIVALENT = re.compile(r"(equivalent|in lieu of|or related experience|or comparable|combination of (?:education|experience))", re.I)


def degree_status(text: str) -> str | None:
    """'equiv_ok' (equivalent experience expressly accepted), 'required', 'preferred', 'mentioned' or None."""
    seen = set()
    for sent in _sentences(text):
        if not _DEGREE.search(sent):
            continue
        if _EQUIVALENT.search(sent):
            seen.add("equiv_ok")
        elif _OPTIONAL_MARK.search(sent):
            seen.add("preferred")
        elif _REQUIRED_MARK.search(sent):
            seen.add("required")
        else:
            seen.add("mentioned")
    for status in ("equiv_ok", "required", "preferred", "mentioned"):
        if status in seen:
            return status
    return None


_LLM_DEGREE = {"required": "required", "required_or_equivalent": "equiv_ok", "preferred": "preferred", "none": "none"}


def canada_degree(job: dict, f: dict) -> str:
    """required | equiv_ok | preferred | none. Posting text decides when it is explicit; otherwise the model's fact."""
    status = degree_status(job.get("snippet") or "") if has_verified_text(job) else None
    if status in ("required", "equiv_ok", "preferred"):
        return status
    llm = _LLM_DEGREE.get(_s(f.get("degree_requirement")))
    if llm:
        return llm
    return "required" if _b(f.get("bachelor_no_equiv")) else "none"


DEGREE_PENALTY = 3
DEGREE_GAP_TEXT = ("Exige título universitario (obligatorio). El perfil no acredita un grado completado: "
                   "Ingeniería Industrial en curso (prevista 2027) y diplomas con equivalencia WES.")

_LOGISTICS = (
    ("presencial / oficina", re.compile(r"(\bon-?site\b|\bin[- ]office\b|\bin[- ]person\b|\b\d\s*days?\b[^.\n]{0,30}\b(?:office|on-?site)\b)", re.I)),
    ("reubicación", re.compile(r"\brelocat(?:e|ion)\b", re.I)),
    ("viajes", re.compile(r"(\btravel(?:l?ing)?\b[^.\n]{0,40}\d+\s*%|\d+\s*%[^.\n]{0,20}\btravel)", re.I)),
    ("turnos / guardias", re.compile(r"\b(shift work|rotating shifts?|evenings?|weekends?|on-?call|night shifts?|after[- ]hours)\b", re.I)),
    ("residencia exigida", re.compile(r"\bmust (?:currently )?(?:live|reside|be (?:located|based))\b", re.I)),
)


def canada_logistics(job: dict) -> list[dict]:
    """Explicit logistics written in the posting (kept visible; they do not change the base priority of a city)."""
    out: list[dict] = []
    if not has_verified_text(job):
        return out
    seen = set()
    for sent in _sentences(job.get("snippet") or ""):
        for kind, rx in _LOGISTICS:
            if kind not in seen and rx.search(sent):
                seen.add(kind)
                out.append({"tipo": kind, "texto": sent[:140]})
    return out


_NEGATION = re.compile(r"\b(no|not|cannot|unable|without)\b|n[\u2019']t\b", re.I)
# (pattern, label, is_positive). A positive statement is ignored in a sentence that contains a negation.
_PATHWAY_STATEMENTS = (
    (re.compile(r"(\bLMIA\b|visa sponsorship (?:is )?(?:available|offered|provided)|will sponsor|immigration (?:support|assistance)|relocation and immigration)", re.I),
     "El aviso menciona apoyo migratorio / LMIA (declaración del aviso, no verificada)", True),
    (re.compile(r"(\bno (?:visa )?sponsorship|(?:do(?:es)?\s+not|don[\u2019']t|cannot|can[\u2019']t|will not|won[\u2019']t|not (?:able|willing) to|unable to)\s+"
                r"(?:offer|provide|support)\b[^.\n]{0,30}?(?:sponsorship|visa|immigration|work permit)|"
                r"(?:cannot|can[\u2019']t|will not|won[\u2019']t|unable to|not able to)\s+sponsor|without (?:visa )?sponsorship)", re.I),
     "El aviso NO ofrece patrocinio", False),
    (re.compile(r"(must be (?:legally )?(?:authori[sz]ed|eligible|entitled) to work in canada|legally (?:authori[sz]ed|entitled) to work|work authori[sz]ation (?:is )?required|right to work in canada)", re.I),
     "El aviso exige autorización vigente para trabajar en Canadá", False),
    (re.compile(r"(canadian citizens?(?: or| and|/)? permanent residents?|permanent residents? only|citizens? only)", re.I),
     "El aviso limita a ciudadanos / residentes permanentes", False),
    (re.compile(r"(open work permit|\bPGWP\b|\bCPTPP\b|\bCUSMA\b|\bCCFTA\b)", re.I),
     "El aviso menciona un permiso o tratado concreto", False),
)


def _pathway_statements(text: str) -> list[str]:
    found: list[str] = []
    for sent in _sentences(text):
        negated = bool(_NEGATION.search(sent))
        for rx, label, positive in _PATHWAY_STATEMENTS:
            if label not in found and rx.search(sent) and not (positive and negated):
                found.append(label)
    return found


def canada_pathway(job: dict, f: dict) -> dict:
    """Possible immigration pathway shown APART from the ranking. A compatible title alone does not prove a NOC
    nor employer backing: `possible` is an inference from the title, `confirmed` only what the posting itself says."""
    _, note = visa_from_title(job.get("title", ""))
    if note.startswith("NOC"):
        possible = f"{note} (inferida del título)"
    elif note.startswith("implementaci"):
        possible = "TEER 1 / implementación (inferida del título)"
    elif note == "senior":
        possible = None
    else:
        possible = None
    confirmed: list[str] = []
    to_verify = ["Funciones reales del cargo frente al NOC", "Respaldo del empleador (LMIA / tratado / permiso)"]
    if has_verified_text(job):
        confirmed = _pathway_statements(job.get("snippet") or "")
    else:
        to_verify.append("Aviso sin texto verificado: no se puede confirmar nada")
    if note == "senior":
        to_verify.insert(0, "Título sénior: no se infiere ninguna vía")
    return {"possible": possible, "status": "por verificar", "confirmed": confirmed, "to_verify": to_verify}


# ── CANADA: filters and scoring ───────────────────────────────────────────────

def prefilter_canada(job: dict) -> str | None:
    s = get_settings()
    kw = title_prefilter(job)
    if kw and _CANADA_FAMILY.search(normalize(job.get("title", ""))):
        kw = None   # Business Systems Analyst / IT Business Analyst / HRIS: admitted by family, fit decided by the duties
    if kw:
        return kw
    if _TOO_SENIOR.search(job.get("title", "")):
        return "titulo_demasiado_senior"
    # Main list: published within digest_canada_max_age_days. Without a trusted publish date only official open
    # postings go on (they are shown apart as "fecha no publicada"); anything else cannot be verified.
    status = date_status(job)
    if status == "verified":
        if job.get("days_posted") > s.digest_canada_max_age_days:
            return f"mas_de_{s.digest_canada_max_age_days}_dias"
    elif job.get("source") not in OFFICIAL_SOURCES:
        return "sin_fecha_verificable"
    loc = job.get("location", "")
    if _has_foreign_only(loc):
        return "fuera_de_canada"
    if looks_french(job.get("title", ""), job.get("snippet", "")):
        return "frances_requerido"
    return None


def postfilter_canada(job: dict, f: dict) -> str | None:
    if not _b(f.get("is_job", True)):
        return "no_es_oferta"
    if _i(f.get("fit"), 0, 4) < get_settings().digest_min_fit:
        return "encaje_bajo"
    if _b(f.get("french_required")) or _s(f.get("posting_language")) in ("fr", "french", "francés"):
        return "frances_requerido"
    if not is_canadian_location(job.get("location", "")) and not _b(f.get("remote_canada")):
        return "fuera_de_canada"
    # A valid driver's licence is an exclusion when mandatory. Explicit "asset/preferred" wording in the text wins
    # over the model; the model is used only when the text says nothing.
    licence = driver_license_status(job.get("snippet") or "")
    if licence is None:
        licence = "required" if _s(f.get("driver_license")) == "required" else None
    if licence == "required":
        return "licencia_conducir_obligatoria"
    return None


def _canada_practicality(job: dict, f: dict) -> tuple[int, str]:
    loc = job.get("location", "")
    if _b(f.get("remote_canada")) or (re.search(r"\bremote\b", loc, re.I) and is_canadian_location(loc)):
        return 2, "remoto Canadá"
    city = priority_city(loc)
    if city:
        return 2, f"{city}, ciudad prioritaria"
    if re.search(r"\btoronto\b", loc, re.I):
        return 2, "Toronto (regla anterior, sin cambio)"
    if is_quebec_only(loc):
        return 0, "Quebec"
    if is_canadian_location(loc):
        return 1, "otra ciudad"
    return 0, "ubicación incierta"


def _canada_totals(job: dict, f: dict, raw_legacy: int, raw_rank: int, parts_legacy: list[str], parts_rank: list[str]):
    """Apply the same caps (no verified text <= 6; foreign-platform/automation/growth-PM total <= 5) to both scales."""
    out = []
    for raw, parts in ((raw_legacy, parts_legacy), (raw_rank, parts_rank)):
        total = max(0, min(10, raw))
        total, verified = cap_without_text(job, total, parts)
        if f.get("_fit_cap") and total > FIT_CAP_TOTAL:
            total = FIT_CAP_TOTAL
            parts.append(f"tope total {FIT_CAP_TOTAL}/10 por encaje")
        out.append((total, verified))
    return out


def score_canada(job: dict, f: dict) -> dict:
    """Two explicit scales, both 0-10 with the SAME caps:
      * `score`      = the contract existing consumers read (calibration, DigestSent, saved jobs): the original formula
                       Ajuste + Dif + Visa(inferred from the title) + Prac + penalties, with its caps.
      * `rank_score` = the Canada job ranking: Ajuste + Dif + Prac + penalties. The immigration contribution inferred
                       from the title does NOT enter; it is shown apart in `pathway`.
    The digest orders, applies `min_score` and trims the Canada list by `rank_score`.

    `rank_score` also uses a PROVISIONAL Ajuste: without a verified description (same criterion as «sin texto verificado»,
    `has_verified_text`) the Ajuste that ranks is capped at 2/4. It is applied here, after `apply_fit_floor` has run, so the
    title floor cannot restore it. `score` keeps the model's Ajuste (contract for existing consumers)."""
    fit = _i(f.get("fit"), 0, 4)
    has_text = has_verified_text(job)
    rank_fit = fit if has_text else min(fit, UNVERIFIED_FIT_CAP)
    provisional = rank_fit < fit
    sp = _s(f.get("spanish"))
    domain = _b(f.get("domain_match"))
    diff = 2 if sp in ("required", "asset") else (1 if domain else 0)
    diff_note = {"required": "español requerido", "asset": "español asset"}.get(sp, "dominio afín" if domain else "sin diferenciador")
    visa, visa_note = visa_from_title(job.get("title", ""))
    prac, prac_note = _canada_practicality(job, f)
    pen, pen_notes = 0, []
    degree = canada_degree(job, f)
    degree_gap = None
    if degree == "required":
        pen -= DEGREE_PENALTY
        pen_notes.append(f"Título universitario obligatorio −{DEGREE_PENALTY}")
        degree_gap = DEGREE_GAP_TEXT
    elif degree == "equiv_ok":
        pen_notes.append("Título universitario: acepta experiencia equivalente (sin penalización)")
    elif degree == "preferred":
        pen_notes.append("Título universitario deseable (sin penalización)")
    if is_quebec_only(job.get("location", "")):
        pen -= 2
        pen_notes.append("Quebec −2")
    cap_note = f" (tope: {f['_fit_cap']})" if f.get("_fit_cap") else ""
    dif_part = f"Dif {diff}/2 ({diff_note})"
    rank_fit_part = (f"Ajuste provisional {rank_fit}/4: descripción no verificada" if provisional else f"Ajuste {fit}/4{cap_note}")
    parts_legacy = [f"Ajuste {fit}/4{cap_note}", dif_part, f"Visa {visa}/2 ({visa_note})", f"Prac {prac}/2 ({prac_note})"] + pen_notes
    parts_rank = [rank_fit_part, dif_part, f"Prac {prac}/2 ({prac_note})"] + pen_notes
    (total, _), (rank, verified) = _canada_totals(job, f, fit + diff + visa + prac + pen, rank_fit + diff + prac + pen,
                                                  parts_legacy, parts_rank)
    return {"score": total, "rank_score": rank,
            "components": {"ajuste": rank_fit, "ajuste_sin_tope": fit, "ajuste_provisional": provisional, "diferenciador": diff,
                          "practicidad": prac, "penalizacion": pen, "visa": visa},
            "reason": " | ".join(parts_rank), "reason_legacy": " | ".join(parts_legacy), "text_verified": verified,
            "pathway": canada_pathway(job, f), "degree": degree, "degree_gap": degree_gap,
            "logistics": canada_logistics(job), "date_status": date_status(job)}


# ── CHILE ─────────────────────────────────────────────────────────────────────

def _chile_salary_net_clp(f: dict) -> int | None:
    s = get_settings()
    amount = f.get("salary_monthly")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return None
    if amount <= 0:
        return None
    cur = _s(f.get("salary_currency")) or "clp"
    clp = amount * s.usd_clp_rate if cur in ("usd", "us$", "dolar", "dólar") else amount
    if _s(f.get("salary_basis")) in ("gross", "bruto"):
        clp *= s.gross_to_net_factor
    return int(clp)


def prefilter_chile(job: dict) -> str | None:
    s = get_settings()
    kw = title_prefilter(job)
    if kw:
        return kw
    days = job.get("days_posted")
    if days is not None and days > s.digest_max_age_days:
        return "mas_de_21_dias"
    return None


def postfilter_chile(job: dict, f: dict) -> str | None:
    s = get_settings()
    if not _b(f.get("is_job", True)):
        return "no_es_oferta"
    if _i(f.get("fit_base"), 0, 4) < s.digest_min_fit:
        return "encaje_bajo"
    loc = job.get("location", "")
    rm_fact = f.get("in_metropolitan_region")
    rm_known = in_metropolitan_region(loc) or _b(rm_fact) or "santiago" in (job.get("url") or "").lower()
    outside = (rm_fact is False or _s(rm_fact) == "false" or bool(_CL_OTHER_CITY.search(loc))) and not rm_known
    if _modality(f) == "onsite" and outside:
        return "presencial_fuera_de_RM"
    net = _chile_salary_net_clp(f)
    if net is not None and net < s.chile_min_salary_clp:
        return "sueldo_bajo_minimo"
    return None


_ENGLISH_EXPLICIT = re.compile(
    r"\b(english|ingl[eé]s|biling\w+|international\w*|internacional\w*|extranjer\w*|foreign clients|clientes (globales|regionales|del exterior))\b", re.I)


def score_chile(job: dict, f: dict) -> dict:
    s = get_settings()
    base = _i(f.get("fit_base"), 0, 4)
    bonus = 1 if _b(f.get("domain_bonus")) else 0
    fit = min(4, base + bonus)
    unmet = _b(f.get("requires_unmet_experience"))
    if unmet:
        fit = min(fit, 2)
    verified = has_verified_text(job)
    if verified and _ENGLISH_EXPLICIT.search(f"{job.get('title', '')} {job.get('snippet', '')}"):
        eng, eng_note = 2, "el aviso lo menciona"
    else:
        eng, eng_note = 0, ("sin mención en el aviso" if verified else "sin texto")
    net = _chile_salary_net_clp(f)
    if net is None:
        sal, sal_note = 1, "no publicado"
    elif net >= s.chile_good_salary_clp:
        sal, sal_note = 2, f"${net:,.0f} líquido".replace(",", ".")
    else:
        sal, sal_note = 0, f"${net:,.0f} líquido".replace(",", ".")
    mod = _modality(f)
    loc = job.get("location", "")
    rm = in_metropolitan_region(loc) or _b(f.get("in_metropolitan_region")) or "santiago" in (job.get("url") or "").lower()
    if mod == "remote":
        mp, mn = 2, "remoto"
    elif mod == "hybrid":
        mp, mn = (2, "híbrido Santiago") if (rm or not loc) else (1, "híbrido fuera de Santiago")
    elif mod == "onsite":
        mp, mn = (1, "presencial Santiago") if rm else (0, "presencial")
    else:
        mp, mn = 1, "modalidad no indicada"
    total = max(0, min(10, fit + eng + sal + mp))
    fit_note = f.get("_fit_cap") and f"tope: {f['_fit_cap']}" or ("exige experiencia que no tienes" if unmet else ("dominio extra" if bonus else ""))
    parts = [f"Ajuste {fit}/4" + (f" ({fit_note})" if fit_note else ""), f"Inglés {eng}/2 ({eng_note})", f"Sueldo {sal}/2 ({sal_note})", f"Modalidad {mp}/2 ({mn})"]
    total, verified = cap_without_text(job, total, parts)
    if f.get("_fit_cap") and total > FIT_CAP_TOTAL:
        total = FIT_CAP_TOTAL
        parts.append(f"tope total {FIT_CAP_TOTAL}/10 por encaje")
    kind = employer_kind(job.get("company", ""), f.get("employer_kind"), f.get("agency"))
    return {"score": total, "components": {"ajuste": fit, "ingles": eng, "sueldo": sal, "modalidad": mp},
            "reason": " | ".join(parts), "agency": kind == "agencia", "employer_kind": kind, "text_verified": verified}


# ── REMOTE INTERNATIONAL ──────────────────────────────────────────────────────

def prefilter_remote(job: dict) -> str | None:
    s = get_settings()
    kw = title_prefilter(job)
    if kw:
        return kw
    days = job.get("days_posted")
    if days is not None and days > s.digest_max_age_days:
        return "mas_de_21_dias"
    if _TOO_SENIOR.search(job.get("title", "")):
        return "titulo_demasiado_senior"
    blob = f"{job.get('title', '')} {job.get('snippet', '')}"
    if _FRENCH_REQUIRED.search(blob):
        return "frances_requerido"
    if _NOT_TECH.search(blob):
        return "no_es_rol_tecnologico"
    if _SCAM.search(blob):
        return "posible_estafa"
    return None


_PERIOD_TO_MONTH = {"year": 1 / 12, "annual": 1 / 12, "month": 1.0, "week": 52 / 12, "day": 21.0, "hour": 160.0}


def _usd_rate(currency: str) -> float | None:
    s = get_settings()
    return {"usd": 1.0, "cad": s.cad_usd_rate, "eur": s.eur_usd_rate, "gbp": s.gbp_usd_rate,
            "clp": 1.0 / s.usd_clp_rate}.get((currency or "").lower())


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _remote_pay_monthly_usd(f: dict) -> float | None:
    """
    Monthly USD pay computed by code from what the posting states: pay_min / pay_max (as written), pay_currency, pay_period.
    A range is valued at its midpoint. Falls back to a model-supplied pay_usd_monthly only when no raw amount is present.
    """
    lo, hi = _num(f.get("pay_min")), _num(f.get("pay_max"))
    amount = (lo + hi) / 2 if lo and hi else (lo or hi)
    if amount:
        rate = _usd_rate(_s(f.get("pay_currency")))
        factor = _PERIOD_TO_MONTH.get(_s(f.get("pay_period")))
        if rate and factor:
            return round(amount * rate * factor, 2)
        return None                       # unknown currency or period: treated as unpublished, never guessed
    return _num(f.get("pay_usd_monthly"))


_COUNTRY_LABEL = {"canada": "Canadá", "chile": "Chile"}


def _eligible_countries(f: dict) -> list[str]:
    raw = f.get("eligible_for") or []
    if isinstance(raw, str):
        raw = [raw]
    return [c for c in dict.fromkeys(_s(x) for x in raw) if c in _COUNTRY_LABEL]


# A "remote" posting located in one specific country usually requires living there. It is kept only when the posting text
# itself says it accepts Chile / Canada / Latin America / anywhere.
_OTHER_COUNTRY = re.compile(
    r"\b(colombia|argentina|brazil|brasil|mexico|peru|uruguay|ecuador|bolivia|paraguay|venezuela|costa rica|panama|guatemala|"
    r"dominican|el salvador|honduras|nicaragua|cuba|puerto rico|united states|usa|u\.s\.|united kingdom|uk|ireland|spain|portugal|"
    r"germany|france|italy|netherlands|poland|romania|india|philippines|pakistan|nigeria|kenya|south africa|australia|new zealand|"
    r"singapore|japan|china|turkey|ukraine)\b", re.I)
_LINKEDIN_COUNTRY_HOST = re.compile(r"^https?://([a-z]{2})\.linkedin\.com", re.I)
_ACCEPTS_US = re.compile(r"(latam|latin america|latinoam|am[eé]ricas|chile|canad|worldwide|anywhere|global|north america|south america|sudam)", re.I)


def located_in_other_country(job: dict) -> bool:
    """True when the offer sits in a single country that is neither Canada nor Chile and the posting never says it accepts them."""
    location = normalize(job.get("location", ""))
    host = _LINKEDIN_COUNTRY_HOST.match(job.get("url", "") or "")
    foreign_host = bool(host) and host.group(1).lower() not in ("ca", "cl", "www")
    foreign_loc = bool(_OTHER_COUNTRY.search(location)) and not re.search(r"canad|chile|latam|latin america|worldwide|anywhere|remote", location)
    if not (foreign_host or foreign_loc):
        return False
    return not _ACCEPTS_US.search(f"{job.get('title', '')} {job.get('snippet', '')}")


def postfilter_remote(job: dict, f: dict) -> str | None:
    s = get_settings()
    if not _b(f.get("is_job", True)):
        return "no_es_oferta"
    if located_in_other_country(job):
        return "ubicada_en_otro_pais"
    if _s(f.get("eligibility")) == "ambiguous" and not has_verified_text(job):
        return "sin_texto_y_elegibilidad_ambigua"
    if _i(f.get("fit"), 0, 4) < s.digest_min_fit:
        return "encaje_bajo"
    if _modality(f) in ("hybrid", "onsite"):
        return "no_es_100_remoto"
    if _s(f.get("eligibility")) == "restricted" or (_s(f.get("eligibility")) == "explicit" and not _eligible_countries(f)):
        return "exige_residencia_no_elegible"
    if _b(f.get("french_required")) or _s(f.get("posting_language")) in ("fr", "french", "francés"):
        return "frances_requerido"
    if _b(f.get("not_tech_role")):
        return "no_es_rol_tecnologico"
    if _b(f.get("scam_signals")) or f.get("company_verifiable") is False or _s(f.get("company_verifiable")) == "false":
        return "empresa_no_verificable_o_estafa"
    pay = _remote_pay_monthly_usd(f)
    if pay is not None and pay < s.remote_min_usd:
        return "pago_bajo_minimo"
    return None


def score_remote(job: dict, f: dict) -> dict:
    s = get_settings()
    fit = _i(f.get("fit"), 0, 4)
    el = _s(f.get("eligibility"))
    elig, elig_note = (2, "LATAM/Chile/Canadá/worldwide explícito") if el == "explicit" else (1, "ambiguo")
    pay = _remote_pay_monthly_usd(f)
    if pay is None:
        pp, pn = 1, "no publicado"
    elif pay >= s.remote_good_usd:
        pp, pn = 2, f"USD {pay:,.0f}/mes"
    else:
        pp, pn = 0, f"USD {pay:,.0f}/mes"
    langs = _s(f.get("languages_required"))
    domain = _b(f.get("domain_match"))
    diff = 2 if langs == "en_es" else (1 if domain else 0)
    diff_note = "inglés y español requeridos" if langs == "en_es" else ("dominio afín" if domain else "sin diferenciador")
    total = max(0, min(10, fit + elig + pp + diff))
    cap_note = f" (tope: {f['_fit_cap']})" if f.get("_fit_cap") else ""
    parts = [f"Ajuste {fit}/4{cap_note}", f"Elegibilidad {elig}/2 ({elig_note})", f"Pago {pp}/2 ({pn})", f"Dif {diff}/2 ({diff_note})"]
    total, verified = cap_without_text(job, total, parts)
    if f.get("_fit_cap") and total > FIT_CAP_TOTAL:
        total = FIT_CAP_TOTAL
        parts.append(f"tope total {FIT_CAP_TOTAL}/10 por encaje")
    countries = [_COUNTRY_LABEL[c] for c in _eligible_countries(f)]
    applies_to = countries if countries else ["Canadá o Chile (por confirmar)"]
    return {"score": total, "components": {"ajuste": fit, "elegibilidad": elig, "pago": pp, "diferenciador": diff},
            "reason": " | ".join(parts), "applies_to": applies_to, "text_verified": verified}


# ── dispatch ──────────────────────────────────────────────────────────────────

PREFILTERS = {CANADA: prefilter_canada, CHILE: prefilter_chile, REMOTE: prefilter_remote}
POSTFILTERS = {CANADA: postfilter_canada, CHILE: postfilter_chile, REMOTE: postfilter_remote}
SCORERS = {CANADA: score_canada, CHILE: score_chile, REMOTE: score_remote}
