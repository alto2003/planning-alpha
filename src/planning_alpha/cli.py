"""Command line: `pa download`, `pa validate`, `pa profile`, `pa deal-example`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

from planning_alpha.config import DEFAULT_SOURCES_FILE, load_sources

log = logging.getLogger("planning_alpha")


def _download(args: argparse.Namespace) -> int:
    from planning_alpha.pipeline.download import download_snapshot

    sources = load_sources(Path(args.config))
    names = list(sources) if args.source == "all" else [args.source]
    for name in names:
        if name not in sources:
            log.error("Unknown source '%s'. Known: %s", name, ", ".join(sources))
            return 2
        result = download_snapshot(sources[name], Path(args.out))
        print(f"{name}: {result.rows:,} rows -> {result.parquet_path}")
    return 0


def _validate(args: argparse.Namespace) -> int:
    import pandera.errors

    from planning_alpha.pipeline.download import latest_snapshot
    from planning_alpha.pipeline.schemas import SCHEMAS, validate

    names = list(SCHEMAS) if args.source == "all" else [args.source]
    failed = False
    for name in names:
        path = latest_snapshot(Path(args.root), name)
        try:
            validate(name, pd.read_parquet(path))
            print(f"{name}: OK ({path})")
        except pandera.errors.SchemaErrors as exc:
            failed = True
            print(f"{name}: FAILED ({path})\n{exc.failure_cases.head(50).to_string()}")
    return 1 if failed else 0


def _profile(args: argparse.Namespace) -> int:
    from planning_alpha.pipeline.download import latest_snapshot
    from planning_alpha.pipeline.profile import run_profile

    snapshot = (
        Path(args.snapshot) if args.snapshot else latest_snapshot(Path(args.root), "planning")
    )
    outputs = run_profile(snapshot, Path(args.out))
    print(outputs.profile_md.read_text(encoding="utf-8"))
    print(f"Review files written to {Path(args.out)}")
    return 0


def _deal_example(args: argparse.Namespace) -> int:
    from planning_alpha.engine import WaterfallTerms, max_price, probability_weighted, run_waterfall
    from planning_alpha.examples import MONTHLY, QUARTERLY, SCENARIOS

    inputs = MONTHLY if args.monthly else QUARTERLY
    result = probability_weighted(inputs, SCENARIOS)
    print(f"Corrected illustrative deal ({'monthly' if args.monthly else 'quarterly'} periods)")
    print(f"{'Case':<22}{'Equity in':>12}{'Equity back':>14}{'Multiple':>10}{'IRR':>9}")
    for s in SCENARIOS:
        r = result.scenarios[s.name]
        print(
            f"{s.name + f' ({s.probability:.0%})':<22}{r.equity_in / 1e6:>11.2f}m"
            f"{r.equity_out / 1e6:>13.2f}m{r.multiple:>9.2f}x{r.irr_annual:>9.1%}"
        )
    print(
        f"{'Probability-weighted':<22}{result.equity_in / 1e6:>11.2f}m"
        f"{result.equity_out / 1e6:>13.2f}m{result.multiple:>9.2f}x{result.irr_annual:>9.1%}"
    )
    for target in (0.15, 0.17):
        price = max_price(inputs, SCENARIOS, target, scale_costs=False)
        shown = "not reachable" if price is None else f"EUR {price / 1e6:.2f}m"
        print(f"Max price for {target:.0%} (costs fixed at EUR 0.5m): {shown}")
    approval = result.scenarios["approval"]
    wf = run_waterfall(
        approval.ledger["equity_in"],
        approval.ledger["equity_out"],
        WaterfallTerms(),
        inputs.periods_per_year,
    )
    print(
        f"Approval waterfall (8% pref, full catch-up, 80/20, 10% GP co-invest): "
        f"LP {wf.lp_multiple:.2f}x / {wf.lp_irr_annual:.1%}, GP promote EUR {wf.gp_promote:,.0f}"
    )
    return 0


def _geo(args: argparse.Namespace) -> int:
    """Download each map layer; a layer that fails is reported and skipped."""
    from planning_alpha.pipeline.geo import download_layer, load_geo_layers

    layers = load_geo_layers()
    names = list(layers) if args.layer == "all" else [args.layer]
    failed = []
    for name in names:
        if name not in layers:
            log.error("Unknown layer '%s'. Known: %s", name, ", ".join(layers))
            return 2
        try:
            path = download_layer(layers[name], Path(args.out))
            print(f"{name}: {path}")
        except Exception as exc:  # one bad host must not stop the others
            log.error("%s failed: %s", name, exc)
            failed.append(name)
    if failed:
        print(f"failed: {', '.join(failed)}")
    return 1 if failed and len(failed) == len(names) else 0


def _build(args: argparse.Namespace) -> int:
    import json

    from planning_alpha.build import build_all

    manifest = build_all(
        None if args.synthetic else Path(args.root),
        Path(args.out),
        synthetic=args.synthetic,
        geo_root=Path(args.geo) if args.geo else None,
    )
    print(json.dumps(manifest, indent=2, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pa", description="Planning Alpha tools")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    d = sub.add_parser("download", help="Snapshot a public data source to Parquet")
    d.add_argument("--source", default="all", help="planning, shd or all")
    d.add_argument("--out", default="data/raw")
    d.add_argument("--config", default=str(DEFAULT_SOURCES_FILE))
    d.set_defaults(func=_download)

    v = sub.add_parser("validate", help="Check the latest snapshots against their schemas")
    v.add_argument("--root", default="data/raw")
    v.add_argument("--source", default="all")
    v.set_defaults(func=_validate)

    p = sub.add_parser("profile", help="Dublin data profile and review files")
    p.add_argument("--root", default="data/raw")
    p.add_argument("--snapshot", default=None, help="Path to a planning.parquet (default: latest)")
    p.add_argument("--out", default="data/reports")
    p.set_defaults(func=_profile)

    b = sub.add_parser("build", help="Features, models, site scores and backtest in one go")
    b.add_argument("--root", default="data/raw")
    b.add_argument("--out", default="artifacts")
    b.add_argument("--synthetic", action="store_true", help="Use made-up data (demo, tests)")
    b.add_argument("--geo", default=None, help="Map layers folder from `pa geo` (optional)")
    b.set_defaults(func=_build)

    g = sub.add_parser("geo", help="Download zoning, serviced-land and flood map layers")
    g.add_argument("--layer", default="all", help="A name from config/geo.yaml, or all")
    g.add_argument("--out", default="data/geo")
    g.set_defaults(func=_geo)

    e = sub.add_parser("deal-example", help="Print the corrected illustrative deal")
    e.add_argument("--monthly", action="store_true", help="Monthly periods, as in Excel")
    e.set_defaults(func=_deal_example)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
