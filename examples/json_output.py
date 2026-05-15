#!/usr/bin/env python3
"""JSON output example — export case data as JSON."""

import asyncio
import json
from ecourts_scraper import fetch_case


async def main():
    case = await fetch_case("TSHC010035102024")
    data = case.to_dict()
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
