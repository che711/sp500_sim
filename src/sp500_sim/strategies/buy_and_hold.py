import pandas as pd


class BuyAndHold:
    """Купить в первый же день и держать."""

    title = "Купить и держать"

    def target(self, hist: pd.DataFrame) -> float:
        return 1.0

    def targets(self, hist: pd.DataFrame) -> pd.Series:
        return pd.Series(1.0, index=hist.index)
