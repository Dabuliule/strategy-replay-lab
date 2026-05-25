# main-wave-selector

A-share data acquisition and stock selection toolkit.

## Install

```bash
uv sync
```

## Fetch Data

Fetch current A-share spot quotes:

```bash
uv run main-wave fetch spot
```

Fetch daily bars for one or more stocks:

```bash
uv run main-wave fetch daily --symbol 600519 --symbol 000001 --start 20240101
```

By default data is cached under `data/cache/akshare/` as Parquet files and exported under `data/raw/`.

If your local proxy breaks Eastmoney/AkShare access, bypass proxy environment variables:

```bash
uv run main-wave fetch spot --no-proxy
```

## Visualize Data

Open and run `notebooks/a_share_visualization.ipynb`. It loads the newest Parquet files under `data/raw/` and includes charts for:

- single-stock close price, MA5, MA20, and volume/amount
- daily return distribution
- normalized multi-stock performance comparison
- spot quote top movers and top amount tables

## Output Schema

Spot quote columns are normalized to:

- `symbol`
- `name`
- `price`
- `change_pct`
- `change`
- `volume`
- `amount`
- `turnover_rate`
- `pe`
- `pb`

Daily bar columns are normalized to:

- `date`
- `symbol`
- `open`
- `close`
- `high`
- `low`
- `volume`
- `amount`
- `amplitude`
- `change_pct`
- `change`
- `turnover_rate`
