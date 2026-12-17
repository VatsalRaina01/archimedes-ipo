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

## Tonbo reference run • 17 December 2026

This development case is separate from the 93 regression entries above. The publicly accessible code does not include or fetch the source documents. Supply authorised local copies as described in the README.

| Stage | Reproducible evidence |
| --- | --- |
| Four public filings | 99 stored entries and 47 populated results out of 58. Eleven need more evidence, including transaction assumptions and limits. |
| Field checks | 11 selected amounts with unit and PDF page, six passage locations, 43 anchor lines and seven valuation or concentration results checked by verify_tonbo.py. |
| Simulated change | A fictional snapshot disagrees with the upper price. The system holds 19 dependent calculations. A recorded selection restores the cited price. The simulated group breach remains. |
| Export check | The exercise adds fictional exposure, policy and application assumptions. All 64 results in this exercise use those inputs where applicable. All four revision exports opened. |
| Cross-engine comparison | LibreOffice Calc recalculated both XLSX files. The 47 filing-only formulas and all 64 exercise formulas in the Calculations sheet agreed with application values within half a unit at four decimal places. The populations overlap. This tests consistency and does not establish independent financial accuracy. |
| Browser check | Five tabs tested in Chrome at 390, 768, 1024 and 1360 pixels. The evidence images opened. |
| Controls | 43 edge and calculation tests and 10 access and workflow tests. Coverage includes policy rollback, concurrent edits, assigned access, source precedence, negative premiums and layout isolation. |

For three local uploads per issuer through the Flask test client, median elapsed times were 3.95 s for Ather Energy, 3.05 s for Swiggy and 3.10 s for Ola Electric. Inputs were already in memory. This excludes analyst work. These layouts informed development.

Known limitations include unverified passages in unfamiliar formats, incomplete identity grouping across funds, source quality in dense scans and inputs that require authorised confirmation. Template mapping creates an ordered summary using a recognised field list. It does not replicate arbitrary Word or Excel styling. The OCR test is a clean fixture. Independent scoring across all mandatory fields and paired analyst trials are still needed.

## Additional filing tests and export checks

Use authorised local copies of the [Meesho RHP](https://www.morganstanley.com/content/dam/msdotcom/en/indiaofferdocuments/pdfs/Meesho_Limited_RHP.pdf) and [LG Electronics India RHP](https://www.morganstanley.com/content/dam/msdotcom/en/indiaofferdocuments/pdfs/LG_Electronics_India_Limited_Red_Herring_Prospectus.pdf). Both tests check the PDF digest. Neither PDF is included.

```sh
python verify_meesho.py ../Meesho_RHP.pdf
python verify_lg.py ../LG_RHP.pdf
```

| Filing | Initial selected matches | After parser changes |
| --- | ---: | --- |
| Meesho, 689 pages | 0 of 65 | 65 matched with units and pages, including half-years and annual losses |
| LG Electronics India, 502 pages | 10 of 60 | 59 matched. One revenue comparison is held for review |

The test cases were transcribed before running the parser. Both documents then informed the fixes. LG physical page 23 includes discontinued operations in FY2023 revenue. Page 110 uses a different basis. The test requires both amounts and citations to survive and the related margin to stay blank. We test five-column comparative layouts with explicit dates and units. A single merged Nil cell is insufficient to fill five periods. Do not extrapolate these results to unknown filings.

### What the Tonbo replay verifies

The revision with simulated assumptions has 121 workbook input rows, 64 calculation rows and 19 policy rows. The replay checks source IDs, row references, formula dependencies, values in the Word tables and the group breach. It checks nine populated content groups out of ten from section 5 of the brief. The tenth group reserves the decision for the committee. This local checklist measures content presence. It does not certify narrative quality or final approval. Legal, conflict and deviation assessments remain pending without reviewer input.

The replay shows 28 follow-ups, including one high-priority simulated breach. Duplicate passage reminders were removed. The optional timer collects paired first-draft observations. No measured analyst productivity claim is available yet.

## Layout stress test and first-draft timing

The original public build c19fffd was replayed on ten additional public offer documents. Each had 21 preselected checks. These cover issuer, CIN, face value and three years of six financial measures. We checked total income where the summary did not provide revenue. A separate PDF reader supplied the reference excerpts. No human reviewer certified this benchmark.

- Before changes, 31 of 210 entries matched the selected page, value and unit. Six other correct values came from alternate pages. Five of ten briefings completed.
- After adapting the parser, the same ten filings matched all 210 selected entries. All ten briefings and 40 draft downloads completed. These are development results. The ten cases still carried 76 to 90 review items each using only one filing.
- Two further filings tested the unchanged parser. Vikram Solar matched three selected pages and one alternative citation. JSW Cement matched three selected pages. Across both, 35 of 42 entries were missing. A split summary with units on the preceding page and a shared fiscal date header both require review. Neither automatic briefing completed. A scripted test added the 35 missing entries with page references and reasons. Both briefings and all eight draft downloads then completed. The test preserved the source revision and recorded additions in the audit trail.

For a separate Tonbo timing check, five local Flask client runs from creation of a new case to receipt of the four exports took 3.204, 2.956, 3.173, 3.470 and 4.013 seconds. The four public inputs were already in memory. The run used default templates and included a generated briefing. The median was 3.204 seconds. These were incomplete drafts with 47 of 58 results. The timing excludes network, browser interaction, manual work, correcting missing evidence and committee review. It cannot measure analyst time saved.

See the [Vikram Solar RHP, PDF pages 33–34 and 188](https://static.hdfcsky.com/wp-content/uploads/2025/08/vikram-solar-rhp.pdf) and [JSW Cement RHP, PDF page 35](https://www.jswcement.in/pdf/JSW-Cement-RHP.pdf). Use the original source and reviewer workflow to fill missing entries. Always check the source period, units and financial basis.
