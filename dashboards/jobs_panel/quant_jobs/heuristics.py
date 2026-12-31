"""Title and description classification heuristics and verdict cache."""

import re
from datetime import UTC, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from threading import Lock
from typing import TypedDict, override

from dashboards.jobs_panel.quant_jobs.models import Job

# Corporate-finance, accounting, and non-finance roles that match quant terms.
_NOT_QUANT_TITLE = re.compile(
    r"fund accounting|\bM&A\b|deal advisory|real estate|nieruchomo\w+|"
    r"rzeczoznawc\w+|appraisal|financial crime|\baml\b|"
    r"clinical data science|quantitative growth",
    re.IGNORECASE,
)
_CATEGORIES = {
    "Model validation": re.compile(
        r"model validat\w+|model risk|model review|model assurance|"
        r"model\w* governance and validation|"
        r"walidacj\w+\s+(?:\w+\s+)?model\w*|ryzyk\w*\s+model\w*",
        re.IGNORECASE,
    ),
    "Actuarial & insurance pricing": re.compile(
        r"\bactuar\w*|\baktuar\w*|\btaryfikacj\w*|reinsurance pricing|"
        r"insurance pricing|head of pricing|wycen\w*\s+produkt\w*|"
        r"wycen\w*\s+ryzyka\s+ubezpieczeniow\w*",
        re.IGNORECASE,
    ),
    "Valuation & pricing": re.compile(
        r"\bvaluations?\b|(?:derivative|quantitative) pricing|"
        r"independent price verification|\bipv\b|\bwycen\w*\s+"
        r"(?:instrument\w*|portfel\w*|derywat\w*|papier\w*|aktyw\w*)",
        re.IGNORECASE,
    ),
    "Risk modelling": re.compile(
        r"\bmodel\w*\b.*\brisk\b|\brisk\b.*\bmodel\w*\b|stress test|"
        r"\bcredit loss\b.*\b(?:model\w*|forecast\w*)\b|"
        r"\b(?:model\w*|scoring)\b.*\bifrs[ -]?9\b|"
        r"\bifrs[ -]?9\b.*\b(?:model\w*|scoring)\b|"
        r"credit scenario|loss model\w*|budow\w* model\w*|scenario engineering|"
        r"counterparty credit risk|"
        r"model\w*\s+(?:(?:monitorowan|rozwoj|rozwoju)\w*\s+)?ryzyk\w*|"
        r"model\w*\s+(?:kredytow|scoringow)\w*|test\w*\s+warunków\s+skrajnych|"
        r"data scientist.*ryzyk\w*|"
        r"market risk(?:\s*/\s*trading risk)?\s+"
        r"(?:(?:senior|junior|lead|intermediate|associate)\s+)?analyst|"
        r"analiz\w* ryzyka (?:rynkowego|finansowego)|\bmodel data analyst\b",
        re.IGNORECASE,
    ),
    "Quant research & analysis": re.compile(
        r"\bquant\b|\bquant(?:it)?ative\b|"  # spellchecker:disable-line
        r"systematic research|systematic strategist|"
        r"\balgorithmic trader\b|(?<!sales )\btrader\b|"
        r"algorithmic trading.*\b(?:analyst|researcher|trader)\b|"
        r"\b(?:analyst|researcher|trader)\b.*algorithmic trading|"
        r"microstructure researcher|kwantytatywn\w*|ilościow\w*.*ryzyk\w*",
        re.IGNORECASE,
    ),
}


_ENGINEERING_TITLE = re.compile(
    # Model developers retain their modelling category.
    r"(?<!model )\bdeveloper\b|\b(?:programist\w*|software engineering|"
    r"financial engineer(?:ing)?|murex consultant)\b|"
    r"(?:\b(?:software|python|java|c\+\+|c#|quant(?:itative)?|"
    r"backend|back-end|front[- ]?end|full[- ]stack|systems?|product|platform|data|"
    r"devops|technology|machine learning|qa|techops)|\.net)"
    r"\s+engineer\b|\b(?:it analyst|engineer, (?:execution|trading)|"
    r"c\+\+(?:\s+\d+)? specialist)\b|"
    r"\binżynier\w*\s+oprogramowania\b",
    re.IGNORECASE,
)
_ENGINEERING_DOMAIN = (
    r"\b(?:quant(?:itative)? (?:risk )?"
    r"(?:developer|development|engineer\w*|research|finance)|"
    r"market (?:microstructure|data|making|risk)|capital markets\s*[-\u2013]?\s*risk|"
    r"financial (?:risk|markets)|risk (?:developer|platform|technology)|"
    r"counterparty (?:credit )?risk|"
    r"(?:algo(?:rithmic)?|systematic|quantitative|electronic|high[- ]frequency|live|"
    r"active and ongoing|fixed[- ]income) trading|"
    r"trading (?:and compliance )?(?:systems?|platforms?|technology|"
    r"infrastructure|tools?|analytics)|"
    r"trade execution|execution technology|"
    r"order (?:execution|routing|gateways?|book|management systems?)|"
    r"portfolio (?:analytics|analysis|construction|optimization|optimisation)|"
    r"derivatives? (?:pricing|analytics|operations|trading)|"
    r"otc (?:derivatives?|product)|"
    r"(?:pricing|valuation) (?:engines?|libraries)|"
    r"(?:risk|pricing|valuation) (?:models?|modelling|modeling)|"
    r"model(?:ing|ling) platform|"
    r"dane rynkowe|danych rynkowych|wycen\w* instrument\w*|aplikacj\w* tradingow\w*|"
    r"model\w* ryzyka|analit\w* portfel\w*)\b"
)
_ENGINEERING_DOMAIN_IN_TITLE = re.compile(_ENGINEERING_DOMAIN, re.IGNORECASE)
# The part of the domain that is quantitative work. The rest of
# _ENGINEERING_DOMAIN (market data, trading systems, order gateways, OTC product
# areas) is finance-specific software engineering, not quant work.
_QUANT_TITLE_DOMAIN = re.compile(
    r"\b(?:quant(?:it)?ative\b|quant (?:risk )?"  # spellchecker:disable-line
    r"(?:developer|development|engineer\w*|research|finance)|"
    r"market microstructure|capital markets\s*[-\u2013]?\s*risk|financial risk|"
    r"market risk|"
    r"risk (?:developer|platform)|"
    r"counterparty (?:credit )?risk|"
    r"(?:algo(?:rithmic)?|systematic|quantitative|high[- ]frequency) trading|"
    r"portfolio (?:analytics|analysis|construction|optimi[sz]ation)|"
    r"derivatives? (?:pricing|analytics)|(?:pricing|valuation) (?:engines?|libraries)|"
    r"(?:risk|pricing|valuation) (?:models?|modelling|modeling)|"
    r"model(?:ing|ling) platform|"
    r"wycen\w* instrument\w*|model\w* ryzyka|analit\w* portfel\w*)\b",
    re.IGNORECASE,
)
# What a generic developer title must show in its description to count as quant
# work. Trading infrastructure alone (order gateways, market data feeds, trading
# platforms) is ordinary software engineering and does not qualify.
_QUANT_DOMAIN = (
    r"\b(?:quant(?:itative)? (?:risk )?"
    r"(?:developer|development|engineer\w*|research|finance|models?|libraries|analytics)|"
    r"market microstructure|capital markets risk|financial risk|"
    r"(?:market|counterparty(?: credit)?) risk (?:models?|engines?|calculations?|"
    r"analytics|measures?)|"
    r"(?:algo(?:rithmic)?|systematic|quantitative|high[- ]frequency) trading "
    r"(?:strategies|research|models?|signals?)|"
    r"portfolio (?:analytics|construction|optimi[sz]ation)|"
    r"derivatives? (?:pricing|analytics|valuation)|"
    r"(?:pricing|valuation) (?:engines?|libraries|models?)|"
    r"(?:risk|pricing|valuation) (?:models?|modelling|modeling)|"
    r"xva|frtb|monte carlo|stochastic|"
    r"model\w* ryzyka|analit\w* portfel\w*)\b"
)
_ENGINEERING_RESPONSIBILITIES = re.compile(
    r"\b(?:build\w*|develop(?:s|ed|ing)?|design\w*|implement\w*|maintain\w*|"
    r"evolv\w*|work on|work within|budow\w*|tworz\w*)\b[^.!?]{0,120}" + _QUANT_DOMAIN,
    re.IGNORECASE,
)
_INVESTMENT_ENGINEERING = re.compile(
    r"\b(?:design\w*|build\w*|develop(?:s|ed|ing)?)\b[^.!?]{0,100}"
    r"\b(?:research products|proprietary research|investment research|"
    r"investment professionals)\b",
    re.IGNORECASE,
)
_RISK_SOFTWARE_WORK = re.compile(
    r"\b(?:build\w*|develop(?:s|ed|ing)?|design\w*|maintain\w*|"
    r"evolv\w*|implement\w*|implementation of)\b[^.!?]{0,105}"
    r"\brisk (?:platforms?|systems?|management software|libraries)\b",
    re.IGNORECASE,
)
_MARKETS_CONTEXT = re.compile(
    r"\b(?:capital markets|counterparty risk|derivatives|margin algorithms|"
    r"(?:traded|market|commodities trade) risk)\b",
    re.IGNORECASE,
)
_TRADING_PLATFORM = re.compile(
    r"\b(?:aladdin|calypso|front arena|kondor|murex|simcorp dimension)\b",
    re.IGNORECASE,
)
_RESEARCH_TITLE = re.compile(
    r"\b(?:research (?:analyst|specialist)|(?:power|gas|energy) trader)\b",
    re.IGNORECASE,
)
_COMMODITY_MARKET_RESEARCH = re.compile(
    r"\b(?:develop|build|maintain)\w*\b[^.!?]{0,90}\bforecast(?:ing models|s)\b",
    re.IGNORECASE,
)
_FINANCIAL_RISK_TITLE = re.compile(
    r"\b(?:financial risk|market risk|credit risk|counterparty risk|traded risk|"
    r"investment risk|fund risk|risk management\s*\(fund governance|"
    r"risk (?:analytics|measurement)|risk (?:and|&) capital management|"
    r"capital adequacy|ifrs[ -]?9|irrbb|scoring|metodyk\w* kredytow\w*|"
    r"ryzyk\w* (?:kredytow\w*|rynkow\w*|finansow\w*))\b",
    re.IGNORECASE,
)
_MODEL_VALIDATION_WORK = re.compile(
    r"\b(?:independent validation of [^.!?]{0,40}(?:risk|pricing|valuation) models?|"
    r"validat(?:e|es|ing) [^.!?]{0,30}(?:risk|pricing|valuation) models?|"
    r"(?:projects|work) related to model validation|"
    r"walidacj\w*\s+(?:\w+\s+)?model\w*\s+ryzyka)\b",
    re.IGNORECASE,
)
_FINANCIAL_RISK_WORK = re.compile(
    r"\b(?:develop|oversee|validate|challenge|perform|manage)\w*\b[^.!?]{0,100}"
    r"\b(?:stress testing|valuation models?|risk models?|credit loss models?|"
    r"credit risk scorecards?)\b|"
    r"\bperform\w* impact analys\w* on rwa\b[^.!?]{0,100}\bloan loss provisions\b|"
    r"\bdevelop\w* tools for risk model[ll]?ing\b|"
    r"\b(?:creat|develop|build)\w*[^.!?]{0,100}\brisk-weighted asset calculations\b|"
    r"\bmanag\w*[^.!?]{0,40}\brisk measures\b[^.!?]{0,125}\bstress testing\b|"
    r"\bparametryzacj\w* wskaźnik\w* ostrożnościow\w*[^.!?]{0,150}"
    r"\bsilniku decyzyjnym\b|"
    r"\b(?:budow|tworz|twórz|rozw)[\w-]*\b[^.!?]{0,75}"
    r"\bmodel\w* (?:\w+\s+)?ryzyka\b",
    re.IGNORECASE,
)


class DescriptionText(HTMLParser):
    """Collect readable text from job descriptions."""

    def __init__(self) -> None:
        """Initialize the text buffer."""
        super().__init__()
        self.parts: list[str] = []

    @override
    def handle_data(self, data: str) -> None:
        """Collect text from the current node."""
        self.parts.append(data)

    @override
    def handle_endtag(self, tag: str) -> None:
        """Keep duties and qualifications in separate text blocks."""
        if tag in {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append(".")


def _description_category(title: str, description: str, *, engineering: bool) -> str:
    risk = _FINANCIAL_RISK_TITLE.search(title) or (
        engineering and re.search(r"\brisk\b", title, re.IGNORECASE)
    )
    research = _RESEARCH_TITLE.search(title)
    if not description or not (engineering or risk or research):
        return ""
    parser = DescriptionText()
    parser.feed(unescape(description))
    text = " ".join(" ".join(parser.parts).split())
    if engineering and (
        _ENGINEERING_RESPONSIBILITIES.search(text)
        or (_RISK_SOFTWARE_WORK.search(text) and _MARKETS_CONTEXT.search(text))
        or (
            _INVESTMENT_ENGINEERING.search(text)
            and re.search(
                r"\b(?:alternative data|trading|quantitative research)\b",
                text,
                re.IGNORECASE,
            )
        )
    ):
        return "Quant engineering"
    if (
        research
        and _COMMODITY_MARKET_RESEARCH.search(text)
        and re.search(
            r"\b(?:power|gas|energy|commodity|commodities) markets\b",
            text,
            re.IGNORECASE,
        )
    ):
        return "Quant research & analysis"
    if risk and _MODEL_VALIDATION_WORK.search(text):
        return "Model validation"
    if risk and _FINANCIAL_RISK_WORK.search(text):
        return "Quant engineering" if engineering else "Risk modelling"
    return ""


UNFILTERED = False
"""Keep every listing, labelled by what the heuristics made of it (review mode)."""


def set_unfiltered(*, enabled: bool) -> None:
    """Turn review mode on or off for every adapter."""
    global UNFILTERED  # noqa: PLW0603
    UNFILTERED = enabled


# What a listing's description said about it, kept between runs so that each
# board's descriptions are read once rather than every day.
VERDICT_DAYS = 30


class Verdict(TypedDict):
    """The category a description gave a listing ("" if rejected), and when."""

    category: str
    checked: str


_verdicts: dict[str, Verdict] = {}
_verdict_lock = Lock()


def set_verdicts(verdicts: dict[str, Verdict]) -> None:
    """Use these stored verdicts, and record new ones into the same mapping."""
    global _verdicts  # noqa: PLW0603
    _verdicts = verdicts


def _verdict_key(job: Job) -> str:
    return f"{job['url']}\n{job['title']}"


def _cached_verdict(job: Job) -> str | None:
    if UNFILTERED:
        return None
    with _verdict_lock:
        entry = _verdicts.get(_verdict_key(job))
    if entry is None:
        return None
    oldest = datetime.now(UTC).date() - timedelta(days=VERDICT_DAYS)
    if datetime.fromisoformat(entry["checked"]).date() < oldest:
        return None
    return entry["category"]


def _remember_verdict(job: Job, category: str) -> None:
    if UNFILTERED:
        return
    today = datetime.now(UTC).date().isoformat()
    with _verdict_lock:
        _verdicts[_verdict_key(job)] = Verdict(category=category, checked=today)


def _category(title: str, *, description: str = "") -> str:
    category = _heuristic_category(title, description=description)
    if category or not UNFILTERED:
        return category
    return "Excluded" if _NOT_QUANT_TITLE.search(title) else "Unmatched"


def _heuristic_category(title: str, *, description: str = "") -> str:
    if _NOT_QUANT_TITLE.search(title):
        return ""
    if _TRADING_PLATFORM.search(title):
        return "Markets technology"
    engineering = bool(_ENGINEERING_TITLE.search(title))
    if engineering and _QUANT_TITLE_DOMAIN.search(title):
        return "Quant engineering"
    if engineering and _ENGINEERING_DOMAIN_IN_TITLE.search(title):
        return "Markets technology"
    details = _description_category(title, description, engineering=engineering)
    if details == "Quant engineering":
        return details
    return next(
        (
            category
            for category, pattern in _CATEGORIES.items()
            if pattern.search(title)
        ),
        details,
    )


def _needs_description(title: str) -> bool:
    return any(
        pattern.search(title)
        for pattern in (_ENGINEERING_TITLE, _FINANCIAL_RISK_TITLE, _RESEARCH_TITLE)
    )
