"""CLI entry point: python3 -m src.watching --config watch.yaml"""

import argparse
import asyncio
import signal
import sys
from pathlib import Path

import yaml

from src.utils import get_logger, setup_logging
from src.watching.alerts import build_dispatcher
from src.watching.models import WatchTarget
from src.watching.scheduler import DEFAULT_INTERVAL, WatchScheduler
from src.watching.state import StateStore


def load_watch_config(path: str) -> dict:
    config_file = Path(path)
    if not config_file.exists():
        print(f"Config file not found: {path}")
        print("Copy watch.yaml.example to watch.yaml and add your event URLs.")
        sys.exit(1)

    with open(config_file, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def build_targets(config: dict) -> list:
    targets = []
    for entry in config.get("targets", []):
        if isinstance(entry, str):
            targets.append(WatchTarget(url=entry))
        else:
            targets.append(
                WatchTarget(
                    url=entry["url"],
                    name=entry.get("name"),
                    provider=entry.get("provider"),
                    sale_datetime=entry.get("sale_datetime"),
                    interval=entry.get("interval"),
                    alerts=entry.get("alerts"),
                )
            )
    if not targets:
        print("No targets configured. Add at least one entry under 'targets:'")
        sys.exit(1)
    return targets


async def run_once(scheduler: WatchScheduler) -> int:
    snapshots = await scheduler.poll_all_once()
    print("\n" + "=" * 72)
    print(f"{'TARGET':40} {'STATUS':14} {'VIA':8} SIGNALS")
    print("-" * 72)
    for target, snap in zip(scheduler.targets, snapshots):
        signals = ", ".join(snap.signals[:3]) or "-"
        name = target.display_name()[:38]
        print(f"{name:40} {snap.status.value:14} {str(snap.via or '-'):8} {signals[:60]}")
    print("=" * 72)
    await scheduler.chain.browser.close()
    return 0


async def run_forever(scheduler: WatchScheduler) -> int:
    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, scheduler.stop)
        except NotImplementedError:
            pass  # Windows
    await scheduler.run()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Multi-provider ticket watcher")
    parser.add_argument("--config", default="watch.yaml", help="YAML config file")
    parser.add_argument("--once", action="store_true", help="Poll all targets once and exit")
    parser.add_argument("--interval", type=float, default=None, help="Override poll interval (seconds)")
    parser.add_argument("--verbose", action="store_true", help="Debug logging")
    args = parser.parse_args()

    config = load_watch_config(args.config)
    targets = build_targets(config)

    log_level = "DEBUG" if args.verbose else (config.get("log_level") or "INFO")
    setup_logging(log_level, log_file="data/watcher.log")
    logger = get_logger()

    alerts_cfg = config.get("alerts", {})
    behavior = config.get("behavior", {}) or {}
    interval = args.interval or config.get("watch_interval", DEFAULT_INTERVAL)

    dispatcher = build_dispatcher(alerts_cfg)
    state = StateStore(config.get("state_file", "data/watcher_state.json"))
    scheduler = WatchScheduler(
        targets=targets,
        dispatcher=dispatcher,
        state=state,
        interval=float(interval),
        jitter=float(config.get("jitter", 0.25)),
        realert_minutes=float(config.get("realert_minutes", 10)),
        fetch_chain=_build_chain(behavior),
    )

    logger.info(f"Watcher starting: {len(targets)} target(s), config={args.config}")
    if args.once:
        return asyncio.run(run_once(scheduler))
    return asyncio.run(run_forever(scheduler))


def _build_chain(behavior: dict):
    from src.watching.fetcher import FetchChain

    return FetchChain(
        host_gap_seconds=float(behavior.get("host_gap_seconds", 15)),
        use_browser_fallback=bool(behavior.get("browser_fallback", True)),
        browser_engine=str(behavior.get("browser_engine", "auto")),
    )


if __name__ == "__main__":
    sys.exit(main())
