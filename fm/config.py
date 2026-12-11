"""Static configuration: leagues, seasons, paths, model defaults."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "football.db"
REPORTS_DIR = ROOT / "reports"

FOOTBALL_DATA_URL = "https://www.football-data.co.uk/mmz4281/{season}/{code}.csv"

# football-data.co.uk division codes
LEAGUES = {
    "eredivisie": "N1",
    "premier_league": "E0",
    "la_liga": "SP1",
    "bundesliga": "D1",
    "serie_a": "I1",
    "ligue_1": "F1",
    "primeira_liga": "P1",
}


def season_codes(first: int = 2012, last: int = 2026) -> list[str]:
    """Season codes like '1213' for 2012/13 ... '2627' for 2026/27."""
    return [f"{y % 100:02d}{(y + 1) % 100:02d}" for y in range(first, last + 1)]


@dataclass
class ModelConfig:
    """Hyper-parameters of the team-strength goal model."""

    xi: float = 0.0035            # time decay per day (half-life = ln2/xi ~ 200 days)
    window_days: int = 3 * 365    # ignore matches older than this
    prior_sd: float = 0.35        # ridge prior on attack/defence ratings
    promoted_att: float = -0.20   # prior centre for promoted teams (log scale)
    promoted_def: float = 0.15    # (+ = concedes more). Both estimated on 2013-2020 promoted teams
    xg_weight: float = 0.0        # 0 = goals only, 1 = xG/proxy only
    max_goals: int = 10           # score matrix is (max_goals+1)^2
    gh_nodes: int = 7             # Gauss-Hermite nodes per dim for parameter uncertainty
    fit_rho: bool = True          # Dixon-Coles low-score correction
    fit_draw_inflation: bool = True  # league-level diagonal inflation (draw adjustment)
    stretch: float = 1.0          # stretches team ratings at prediction time (>1 counters ridge shrinkage)
    stretch_mode: str = "all"     # "all": every rating; "supremacy": only the home-minus-away strength gap,
                                  # so the expected total (log lambda_h + log lambda_a) is unchanged
    draw_boost: float = 0.0       # extra draw weight at prediction time: every draw scoreline x (1 + draw_boost),
                                  # then renormalised; acts on top of the fitted rho/delta

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class BettingConfig:
    min_edge: float = 0.05        # EV per unit staked required to bet
    min_odds: float = 1.30
    max_odds: float = 6.00
    min_line_distance: float = 0.5  # |line - expected goals| for totals markets
    max_picks_per_day: int = 5
    one_pick_per_match: bool = True
    kelly_fraction: float = 0.25
    kelly_cap: float = 0.05       # max share of bankroll per bet
    markets: tuple = ("1x2", "ou25", "ah")
    extra: dict = field(default_factory=dict)
