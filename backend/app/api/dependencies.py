from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from app.core.config import Settings
from app.data.service import DataService
from app.market import LocalMarketData, add_indicators
from app.research import ResearchRepository
from app.strategies import BacktestService, registry
from app.trading import TradingJournal
from app.training import TrainingService


@dataclass
class AppServices:
    settings: Settings
    research: ResearchRepository = field(init=False)
    market: LocalMarketData = field(init=False)
    journal: TradingJournal = field(init=False)
    backtests: BacktestService = field(init=False)
    training: TrainingService = field(init=False)
    data: DataService = field(init=False)
    _daily_cache: dict[str, pd.DataFrame] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.research = ResearchRepository(self.settings.research_db)
        self.market = LocalMarketData(self.settings.daily_root, self.settings.spot_root)
        self.journal = TradingJournal(self.settings.journal_db)
        self.backtests = BacktestService(
            self.settings,
            registry,
            self.research,
            market=self.market,
        )
        self.training = TrainingService(self.backtests, self.research, self.market)
        self.data = DataService(self.settings, self.research)
        positions = self.journal.positions()
        if not positions.empty:
            for symbol in positions["symbol"].astype(str):
                self.data.watch_minute_symbol(symbol)

    def load_daily(self, symbol: str) -> pd.DataFrame:
        code = str(symbol).zfill(6)
        if code not in self._daily_cache:
            self._daily_cache[code] = add_indicators(self.market.load_daily(code))
        return self._daily_cache[code]
