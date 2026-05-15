#!/usr/bin/env python3
"""eCourts Case Poller — track multiple CNR numbers and detect changes.

Reads cases from cases.json, polls eCourts periodically, saves snapshots,
and reports any detected changes.

Usage:
    .venv/bin/python poll.py                      # one-shot check
    .venv/bin/python poll.py --interval 300       # poll every 5 minutes
    .venv/bin/python poll.py --once               # same as no flags
    .venv/bin/python poll.py --cases my_cases.json  # custom cases file
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ecourts_scraper.scraper import fetch_case, CaseData

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("poller")

SNAPSHOTS_DIR = Path(__file__).parent / "snapshots"
CASES_FILE = Path(__file__).parent / "cases.json"


# ---------------------------------------------------------------------------
# Snapshot management
# ---------------------------------------------------------------------------

def load_cases(path: Path) -> list[dict]:
    """Load cases from JSON file."""
    with open(path) as f:
        data = json.load(f)
    return data.get("cases", [])


def snapshot_path(cnr: str) -> Path:
    return SNAPSHOTS_DIR / f"{cnr.upper()}.json"


def load_snapshot(cnr: str) -> dict | None:
    path = snapshot_path(cnr)
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return None


def save_snapshot(cnr: str, case: CaseData) -> None:
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    data = case.to_dict()
    data["_snapshot_hash"] = case.snapshot_hash()
    data["_saved_at"] = datetime.now().isoformat()
    with open(snapshot_path(cnr), "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Diff detection
# ---------------------------------------------------------------------------

from dataclasses import dataclass, field


@dataclass
class CaseUpdate:
    cnr: str
    update_type: str  # hearing_scheduled, order_passed, status_change, next_date_changed
    title: str
    description: str
    old_value: str = ""
    new_value: str = ""
    detected_at: str = ""

    def __post_init__(self):
        if not self.detected_at:
            self.detected_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        return {
            "cnr": self.cnr,
            "update_type": self.update_type,
            "title": self.title,
            "description": self.description,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "detected_at": self.detected_at,
        }


def detect_changes(cnr: str, old: dict | None, new: CaseData) -> list[CaseUpdate]:
    """Compare old snapshot with new data and return list of changes."""
    updates: list[CaseUpdate] = []

    if old is None:
        updates.append(CaseUpdate(
            cnr=cnr,
            update_type="first_fetch",
            title="Case tracking started",
            description=f"Now tracking CNR {cnr}. Status: {new.status or 'unknown'}",
        ))
        return updates

    # Status change
    old_status = old.get("status", "")
    new_status = new.status
    if new_status and old_status and new_status != old_status:
        updates.append(CaseUpdate(
            cnr=cnr,
            update_type="status_change",
            title=f"Case status changed: {old_status} → {new_status}",
            description=f"Case {new.case_type} {new.case_number} status changed from {old_status} to {new_status}",
            old_value=old_status,
            new_value=new_status,
        ))

    # Next hearing date change
    old_date = old.get("next_hearing_date", "")
    new_date = new.next_hearing_date
    if new_date and new_date != old_date:
        if old_date:
            updates.append(CaseUpdate(
                cnr=cnr,
                update_type="next_date_changed",
                title=f"Next hearing date changed: {old_date} → {new_date}",
                description=f"Next hearing moved from {old_date} to {new_date}",
                old_value=old_date,
                new_value=new_date,
            ))
        else:
            updates.append(CaseUpdate(
                cnr=cnr,
                update_type="hearing_scheduled",
                title=f"Next hearing: {new_date}",
                description=f"Hearing scheduled for {new_date}",
                new_value=new_date,
            ))

    # New orders
    old_orders = old.get("orders", [])
    new_orders = new.orders or []
    if len(new_orders) > len(old_orders):
        new_count = len(new_orders) - len(old_orders)
        for order in new_orders[:new_count]:
            updates.append(CaseUpdate(
                cnr=cnr,
                update_type="order_passed",
                title=f"New order: {order.get('date', 'N/A')}",
                description=f"New court order passed. Type: {order.get('type', 'N/A')}",
                new_value=json.dumps(order),
            ))

    # Judge change
    old_judge = old.get("judge", "")
    new_judge = new.judge
    if new_judge and old_judge and new_judge != old_judge:
        updates.append(CaseUpdate(
            cnr=cnr,
            update_type="judge_changed",
            title=f"Judge changed: {old_judge} → {new_judge}",
            description=f"Case judge changed from {old_judge} to {new_judge}",
            old_value=old_judge,
            new_value=new_judge,
        ))

    # Check snapshot hash for any other changes
    old_hash = old.get("_snapshot_hash", "")
    if old_hash and old_hash != new.snapshot_hash() and not updates:
        updates.append(CaseUpdate(
            cnr=cnr,
            update_type="data_changed",
            title="Case data updated",
            description="Case data has changed (unspecified field)",
            old_value=old_hash,
            new_value=new.snapshot_hash(),
        ))

    return updates


# ---------------------------------------------------------------------------
# Poller
# ---------------------------------------------------------------------------

async def check_one_case(case_config: dict) -> tuple[str, CaseData | None, list[CaseUpdate]]:
    """Check a single case and return updates."""
    cnr = case_config["cnr"].upper()
    court = case_config.get("court_level", "district")
    label = case_config.get("label", cnr)

    try:
        old_snapshot = load_snapshot(cnr)
        new_data = await fetch_case(cnr, court)
        updates = detect_changes(cnr, old_snapshot, new_data)
        save_snapshot(cnr, new_data)
        return cnr, new_data, updates
    except Exception as e:
        log.error(f"Failed to check {label} ({cnr}): {e}")
        return cnr, None, []


async def run_poll(cases: list[dict]) -> list[CaseUpdate]:
    """Poll all cases and return all updates."""
    all_updates: list[CaseUpdate] = []
    results = []

    for i, case in enumerate(cases):
        cnr = case["cnr"].upper()
        label = case.get("label", cnr)
        log.info(f"[{i+1}/{len(cases)}] Checking {label} ({cnr})...")

        cnr, data, updates = await check_one_case(case)

        if data:
            log.info(f"  ✓ Status: {data.status or 'N/A'}, Next: {data.next_hearing_date or 'N/A'}")
        else:
            log.warning(f"  ✗ Failed to fetch")

        if updates:
            for u in updates:
                log.info(f"  📋 {u.title}")
            all_updates.extend(updates)
        else:
            log.info(f"  — No changes")

        # Rate limit: wait between requests
        if i < len(cases) - 1:
            await asyncio.sleep(5)

    return all_updates


async def poll_loop(cases: list[dict], interval: int) -> None:
    """Continuously poll at given interval."""
    log.info(f"Starting poll loop. Interval: {interval}s, Cases: {len(cases)}")
    log.info(f"Snapshots dir: {SNAPSHOTS_DIR}")

    cycle = 0
    while True:
        cycle += 1
        log.info(f"\n{'='*50} Poll cycle #{cycle} {'='*50}")

        updates = await run_poll(cases)

        if updates:
            log.info(f"\n📋 {len(updates)} update(s) detected:")
            for u in updates:
                log.info(f"  • [{u.update_type}] {u.cnr}: {u.title}")

            # Save updates log
            updates_file = SNAPSHOTS_DIR / "updates_log.jsonl"
            with open(updates_file, "a") as f:
                for u in updates:
                    f.write(json.dumps(u.to_dict(), ensure_ascii=False) + "\n")
        else:
            log.info("\nNo changes detected across all cases.")

        log.info(f"\nNext poll in {interval}s...")
        await asyncio.sleep(interval)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="eCourts case poller")
    parser.add_argument("--cases", type=Path, default=CASES_FILE, help="Cases JSON file")
    parser.add_argument("--interval", type=int, default=0, help="Poll interval in seconds (0 = one-shot)")
    parser.add_argument("--once", action="store_true", help="Run once and exit")
    args = parser.parse_args()

    if not args.cases.exists():
        log.error(f"Cases file not found: {args.cases}")
        sys.exit(1)

    cases = load_cases(args.cases)
    if not cases:
        log.error("No cases found in config file")
        sys.exit(1)

    log.info(f"Loaded {len(cases)} case(s) from {args.cases}")

    if args.once or args.interval <= 0:
        updates = asyncio.run(run_poll(cases))
        if updates:
            print(f"\n{'='*60}")
            print(f"  {len(updates)} UPDATE(S) DETECTED")
            print(f"{'='*60}")
            for u in updates:
                print(f"\n  📋 {u.title}")
                print(f"     CNR: {u.cnr}")
                print(f"     Type: {u.update_type}")
                if u.old_value:
                    print(f"     Old: {u.old_value}")
                if u.new_value:
                    print(f"     New: {u.new_value}")
            print(f"\n{'='*60}\n")

            # Save updates
            SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
            updates_file = SNAPSHOTS_DIR / "updates_log.jsonl"
            with open(updates_file, "a") as f:
                for u in updates:
                    f.write(json.dumps(u.to_dict(), ensure_ascii=False) + "\n")
            print(f"Updates saved to {updates_file}")
        else:
            print("\n✓ All cases checked. No changes detected.\n")
    else:
        asyncio.run(poll_loop(cases, args.interval))


if __name__ == "__main__":
    main()
