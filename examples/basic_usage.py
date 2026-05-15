#!/usr/bin/env python3
"""Basic usage example — fetch a single case."""

import asyncio
from ecourts_scraper import fetch_case


async def main():
    # Hyderabad City Civil Court — Appeal Suit
    case = await fetch_case("TSHC010035102024")

    print(f"CNR:        {case.cnr}")
    print(f"Case:       {case.case_type} {case.case_number}")
    print(f"Status:     {case.status or 'N/A'}")
    print(f"Judge:      {case.judge or 'N/A'}")
    print(f"Petitioner: {case.petitioner or 'N/A'}")
    print(f"Respondent: {case.respondent or 'N/A'}")
    print(f"Next Date:  {case.next_hearing_date or 'N/A'}")
    print(f"Act:        {case.act or 'N/A'}")
    print(f"Sections:   {case.under_section or 'N/A'}")

    if case.case_history:
        print(f"\nHistory ({len(case.case_history)} entries):")
        for h in case.case_history[:5]:
            print(f"  {h.get('hearing_date','')} - {h.get('purpose','')}")


if __name__ == "__main__":
    asyncio.run(main())
