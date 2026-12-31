"""Employer career-board adapters for Quant Jobs Watch."""

from __future__ import annotations

from collections.abc import Callable

from dashboards.jobs_panel.quant_jobs.adapters import (
    ats,
    banks,
    consulting_boards,
    funds_trading,
    http,
)
from dashboards.jobs_panel.quant_jobs.adapters.http import (
    SOURCE_ERRORS,
    BudgetExceededError,
    ContextPool,
    board_budget,
    is_transient,
)
from dashboards.jobs_panel.quant_jobs.models import Job

ADAPTERS: dict[str, Callable[[], list[Job]]] = {
    "UBS": banks._ubs,
    "Point72": funds_trading._point72,
    "HSBC": banks._hsbc,
    "BNY": banks._bny,
    "ING Hubs": banks._ing,
    "Citi": banks._citi,
    "JPMorgan": banks._jpmorgan,
    "Goldman Sachs": banks._goldman,
    "Qube Research": funds_trading._qube,
    "State Street": banks._state_street,
    "Commerzbank": banks._commerzbank,
    "Arini": funds_trading._arini,
    "Balyasny": funds_trading._balyasny,
    "Luxoft": consulting_boards._luxoft,
    "ALTEN": consulting_boards._alten,
    "SimCorp": banks._simcorp,
    "Nasdaq": banks._nasdaq,
    "Nordea": banks._nordea,
    "Standard Chartered": banks._standard_chartered,
    "Erste Bank Polska": banks._erste,
    "Raiffeisen Bank International": banks._raiffeisen,
    "StratsLab": funds_trading._stratslab,
    "Cantor Fitzgerald": funds_trading._cantor,
    "mBank": banks._mbank,
    "PKO Bank Polski": banks._pko,
    "Credit Agricole": banks._credit_agricole,
    "LSEG": banks._lseg,
    "Axpo": funds_trading._axpo,
    "KPMG": consulting_boards._kpmg,
    "EY": consulting_boards._ey,
    "PZU": banks._pzu,
    "Allianz": banks._allianz,
    "AXA XL": banks._axa,
    "Belvedere Recruitment": funds_trading._belvedere,
    "Yard Corporate": funds_trading._yard,
    "ITDS": consulting_boards._itds,
    "Hays": consulting_boards._hays,
    "Squarepoint Capital": funds_trading._squarepoint,
    "XTB": funds_trading._xtb,
    "ENGIE": funds_trading._engie,
    "Verita HR": consulting_boards._verita,
    "Grafton Recruitment": consulting_boards._grafton,
    "Capgemini": consulting_boards._capgemini,
    "CompatibL": consulting_boards._compatibl,
    "Crisil": consulting_boards._crisil,
    "Revolut": banks._revolut,
    "Mindbox Group": consulting_boards._mindbox,
    "SNI Consulting": consulting_boards._sni,
    "SGB-Bank": banks._sgb,
    "Franklin Templeton": banks._franklin_templeton,
    "BFF Banking Group": banks._bff,
    "Universal Investment": banks._universal_investment,
    "Nest Bank": banks._nest_bank,
    "ERGO Technology & Services": banks._ergo_technology_services,
    "S&P Global": banks._sp_global,
    "Aon": banks._aon,
    "IG Group": funds_trading._ig_group,
    "PwC": consulting_boards._pwc,
    "OANDA": funds_trading._oanda,
    "Innocap": funds_trading._innocap,
    "StoneX": funds_trading._stonex,
    "Respect Energy": funds_trading._respect_energy,
    "Management Solutions": consulting_boards._management_solutions,
    "MKM Consulting": consulting_boards._mkm_consulting,
    "MET Group": funds_trading._met_group,
    "CMC Markets": funds_trading._cmc_markets,
    "Deloitte": consulting_boards._deloitte,
    "Bream Trading": funds_trading._bream_trading,
    "Vistulo": funds_trading._vistulo,
    "Capco": consulting_boards._capco,
    "SEB": lambda: ats._lever("SEB", "seb"),
    "Globaldev Group": consulting_boards._globaldev,
    "finQbit": funds_trading._finqbit,
    "Aviva": banks._aviva,
    "Pexapark": funds_trading._pexapark,
    "Nationale-Nederlanden": banks._nn,
    "Warta": banks._warta,
    "JustJoin.it": consulting_boards._justjoin,
    "JobHunt.pl": consulting_boards._jobhunt,
    "Bank Pekao": banks._pekao,
    "Bank Millennium": banks._millennium,
    "Alior Bank": lambda: ats._pracuj("Alior Bank", "alior bank", "alior"),
    "VeloBank": lambda: ats._pracuj("VeloBank", "velobank", "velobank"),
    "Toyota Bank Polska": lambda: ats._pracuj(
        "Toyota Bank Polska", "toyota bank polska", "toyota bank"
    ),
    "SMARTT RE": lambda: ats._pracuj("SMARTT RE", "smartt re", "smartt re"),
    "IPOPEMA Securities": lambda: ats._pracuj(
        "IPOPEMA Securities", "ipopema securities", "ipopema"
    ),
    "ENEQUANT": lambda: ats._pracuj("ENEQUANT", "enequant", "enequant"),
    "E.ON Polska": lambda: ats._pracuj("E.ON Polska", "e.on polska", "e.on polska"),
    "Veolia Energy Contracting": lambda: ats._pracuj(
        "Veolia Energy Contracting", "veolia energy contracting", "veolia energy"
    ),
    "Tauron Nowa Energia": lambda: ats._pracuj(
        "Tauron Nowa Energia", "tauron nowa energia", "tauron nowa energia"
    ),
    "BNP Paribas Bank Polska": lambda: ats._pracuj(
        "BNP Paribas Bank Polska", "bnp paribas bank polska", "bnp paribas bank"
    ),
    "Michael Page": consulting_boards._michael_page,
    "GTS": lambda: ats._icims("GTS", "https://careers-gtsx.icims.com"),
    "Euroclear": lambda: ats._oracle(
        "Euroclear", "https://don.fa.em2.oraclecloud.com", "CX_1003"
    ),
}

__all__ = [
    "ADAPTERS",
    "SOURCE_ERRORS",
    "BudgetExceededError",
    "ContextPool",
    "ats",
    "banks",
    "board_budget",
    "consulting_boards",
    "funds_trading",
    "http",
    "is_transient",
]
