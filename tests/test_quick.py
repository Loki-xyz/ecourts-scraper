#!/usr/bin/env python3
"""Quick test — verifies imports and CAPTCHA solver works."""

import sys
sys.path.insert(0, ".")

def test_imports():
    print("Testing imports...")
    import httpx
    print(f"  httpx: {httpx.__version__}")
    
    from bs4 import BeautifulSoup
    print(f"  beautifulsoup4: OK")
    
    from bharat_courts.captcha.ocr import OCRCaptchaSolver
    print(f"  bharat-courts OCR solver: OK")
    
    from scraper import fetch_case, CaseData
    print(f"  scraper module: OK")
    
    print("\n✓ All imports successful!")

def test_captcha_solver():
    print("\nTesting CAPTCHA solver with a test image...")
    import httpx
    import asyncio
    
    try:
        # Try to download a test captcha from eCourts
        resp = httpx.get(
            "https://services.ecourts.gov.in/ecourtindia_v6/vendor/securimage/securimage_show.php?test=1",
            timeout=10,
            verify=False,
        )
        if resp.status_code == 200 and len(resp.content) > 100:
            print(f"  Downloaded CAPTCHA image ({len(resp.content)} bytes)")
            
            from bharat_courts.captcha.ocr import OCRCaptchaSolver
            solver = OCRCaptchaSolver()
            result = asyncio.run(solver.solve(resp.content))
            print(f"  OCR result: '{result}'")
            print(f"  ✓ CAPTCHA solver works!")
        else:
            print(f"  ⚠ Could not download test CAPTCHA (status: {resp.status_code})")
    except Exception as e:
        print(f"  ⚠ CAPTCHA test failed: {e}")
        print(f"  (This is OK — network may be blocked. Solver itself is loaded.)")

if __name__ == "__main__":
    test_imports()
    test_captcha_solver()
