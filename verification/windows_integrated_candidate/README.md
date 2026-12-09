# Windows candidate pins

The product pin is refreshed with the script, never by hand: `python verification/windows_integrated_candidate/refresh_product_pin.py`
(`--check` verifies without writing and exits non-zero on a stale pin, a missing file, or a file listed twice).
