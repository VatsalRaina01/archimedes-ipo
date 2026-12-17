# Validation guide

All tests use isolated storage. Run the three default checks in [README](README.md) before trying external documents. The prepared demo includes a conflicting price and an independent group exposure breach. Both are intentional.

## Optional issuer regressions

Download the exact issuer PDFs linked below and keep them outside the checkout. Each test checks the source digest. These documents are excluded from Git and the default automated run.

| Filing | Selected values checked | Coverage |
| --- | ---: | --- |
| [Ather Energy, April 2025](https://media.atherenergy.com/Red-Herring-Prospectus-Apr-22-2025.pdf) | 19 | Annual and interim amounts, losses, citations and exports |
| [Swiggy, October 2024](https://www.swiggy.com/corporate/wp-content/uploads/2024/10/Swiggy-Limited-RHP-Final-Filing-Version-October-28-2024.pdf) | 35 | Quarterly separation, mixed offer, unpriced shares, negative earnings and source pages |
| [Ola Electric, July 2024](https://cdn.olaelectric.com/sites/evdp/pages/investor/ola_electric_mobility_limited_rhp_unsigned.pdf) | 39 | Split annual headings, footnotes, balance sheet totals, losses and cash flow |

```sh
python verify_ather.py ../Ather_RHP.pdf
python verify_swiggy.py ../Swiggy_RHP.pdf
python verify_ola.py ../Ola_RHP.pdf
```

All 93 selected values matched expected amounts, units and physical page references in the local public-build test. These layouts informed parser development. Accuracy on independently selected filings, overall field coverage and analyst time savings remain unmeasured.

## Other checks

- The Chrome walkthrough resolved the price conflict, displayed the concentration breach, opened a PDF evidence image and retrieved all four outputs. All five tabs fit the 390-pixel viewport in that run.
- The optional Hindi OCR test uses a clean four-line image-only fixture. The result matched after whitespace normalization in a local run. Dense newspaper scans can lose digits. Inspect the original page before using any transcription.
- Tests for invalid model selections use simulated responses. The optional live local test requires a running model. No AWS account or live cloud deployment is required for these checks.
- Excel recalculates formulas on opening. Use the adjacent application values to investigate differences. A changed workbook does not write back to the case.
