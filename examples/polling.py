#!/usr/bin/env python3
"""Polling example — detect changes across multiple cases."""

import asyncio
import json
from ecourts_scraper import run_poll, CaseUpdate


CASES = [
    {
        "cnr": "TSHC010035102024",
        "label": "K. Ramesh vs Seemita Jain",
        "court_level": "district",
    },
    # Add more cases here:
    # {
    #     "cnr": "DELHC00012342024",
    #     "label": "Another case",
    #     "court_level": "high",
    # },
]


async def main():
    print(f"Checking {len(CASES)} case(s)...\n")

    updates = await run_poll(CASES)

    if updates:
        print(f"\n{'='*60}")
        print(f"  {len(updates)} UPDATE(S) DETECTED")
        print(f"{'='*60}")
        for u in updates:
            print(f"\n  [{u.update_type}] {u.title}")
            print(f"     CNR: {u.cnr}")
            if u.old_value:
                print(f"     Old: {u.old_value}")
            if u.new_value:
                print(f"     New: {u.new_value}")
    else:
        print("No changes detected.")


if __name__ == "__main__":
    asyncio.run(main())
