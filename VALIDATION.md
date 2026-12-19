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

For a separate Tonbo timing check, five local Flask client runs from creation of a new case to receipt of the four exports took 3.204, 2.956, 3.173, 3.470 and 4.013 seconds. The four public inputs were already in memory. The run used default templates and included a generated briefing. The median was 3.204 seconds. These were incomplete drafts with 47 of 58 results. The timing excludes network, browser interaction, manual work, correcting missing evidence and committee review. It cannot measure analyst time saved.

## Adaptive table extraction, 18 December 2026

The PDF reader now checks column positions when reading financial summaries near the front of a filing. It can join a repeated header to a unit on the preceding page, align staggered dates, and separate interim figures from three annual columns on either side of the interim figures. The evidence view outlines the year and numeric cell. Existing footnotes survive when the text reader returns the same amount. Different values remain subject to the conflict workflow.

This is a bounded fallback for selectable text on unrotated pages 1 to 60. It requires an issuer summary, a supported scale, three consecutive annual periods and evidence of alignment from multiple rows. It rejects ambiguous headers, unrelated unit changes and missing columns. It does not convert a dash to zero. Owner-attributable PAT has a separate key and cannot fill consolidated PAT margins.

### What the tests measure

Each exact match requires the field, value, unit, physical PDF page and source digest. A separate PDF reader supplied reference text before each batch. An automated comparison checked each output. No human assessor certified the benchmark. The test creates a case with the issuer name, uploads only the PDF, requests the briefing and opens four exports. It supplies no field corrections or supplemental evidence.

| Public RHP | Local file | First pass | Retest | Open review items |
| --- | --- | ---: | ---: | ---: |
| [Vikram Solar Limited](https://static.hdfcsky.com/wp-content/uploads/2025/08/vikram-solar-rhp.pdf) | Vikram.pdf | 3/21 | 21/21 | 87 |
| [JSW Cement Limited](https://www.jswcement.in/pdf/JSW-Cement-RHP.pdf) | JSW.pdf | 3/21 | 21/21 | 79 |
| [Anthem Biosciences Limited](https://anthembio.com/wp-content/uploads/2025/08/Red-Herring-Prospectus-RHP.pdf) | Anthem.pdf | 15/21 | 21/21 | 77 |
| [Aditya Infotech Limited](https://www.adityagroup.com/assets_web/images/ipo_documents/Red_Herring_Prospectus.pdf) | Aditya.pdf | 3/21 | 21/21 | 79 |
| [Belrise Industries Limited](https://www.kotaksecurities.com/pdf/ipo/belrise-industries-limites-ipo.pdf) | Belrise.pdf | 3/21 | 21/21 | 81 |
| [Aegis Vopak Terminals Limited](https://www.icicisecurities.com/Upload/ArticleAttachments/Aegis%20Vopak%20-%20Red%20Herring%20Prospectus.pdf) | Aegis.pdf | 0/21 | 21/21 | 91 |
| [Bajaj Housing Finance Limited](https://www.bajajhousingfinance.in/documents/37350/5822264/RHP.pdf) | Bajaj.pdf | 3/21 | 21/21 | 79 |
| [Quality Power Electrical Equipments Limited](https://qualitypower.com/wp-content/uploads/2025/02/QP-RHP.pdf) | Quality.pdf | 12/21 | 21/21 | 80 |
| [Hexaware Technologies Limited](https://hexaware.com/wp-content/uploads/2025/02/Red-Herring-Prospectus.pdf) | Hexaware.pdf | 2/18 | 18/18 | 81 |
| [Schloss Bangalore Limited](https://www.theleela.com/prod/content/assets/2025-05/Red-Herring-Prospectus.pdf?VersionId=KLVtrnSAuVG.lD115MoJp3BQ6yonqbQl) | Schloss.pdf | 21/21 | 21/21 | 88 |
| [National Securities Depository Limited](https://www.icicisecurities.com/Upload/ArticleAttachments/NSDL_RHP.pdf) | NSDL.pdf | 18/21 | 21/21 | 90 |
| [Dr. Agarwal’s Health Care Limited](https://dragarwals.co.in/wp-content/uploads/2025/01/Project-Argus-RHP-Final-23012025-1.pdf) | Agarwal.pdf | 18/21 | 21/21 | 81 |
| [WeWork India Management Limited](https://wework.co.in/investors-relations/Red%20Herring%20Prospectus.pdf) | WeWork.pdf | 3/21 | 21/21 | 92 |
| [Aadhar Housing Finance Limited](https://www.sebi.gov.in/sebi_data/attachdocs/may-2024/1714644459754.pdf) | Aadhar.pdf | 3/21 | 21/21 | 86 |

The first two filings were known failures on ee9bb6b. Only six fields matched the selected page, one matched an alternative page and 35 were missing. Neither briefing completed. The other twelve documents were first tested in successive batches of four, four, two and two. Each batch used code frozen before reading those documents. The batches scored 21/84, 38/81, 36/42 and 6/42 respectively. Across those twelve filings, 101/249 matched exactly, 8 used an alternate page, 7 were held and 133 were missing. These runs used different parser revisions.

After the fixes, 291/291 selected fields across the fourteen development filings matched on replay. All fourteen briefings completed and all 56 draft files opened. A further 64 available ratios agreed with independent decimal arithmetic. These are regression checks on selected fields. No estimate of accuracy on future documents or analyst time saved follows from them. There were still 77 to 92 review items per filing, including missing evidence from other sources.

Most cases cover three identity fields and three years each of six financial fields. Hexaware has no NAV in the selected summary, so it has 18 checks. Aegis uses income, borrowings and basic NAV. NSDL and WeWork use owner-attributable profit. WeWork places its scale below the dates and Aadhar puts annual columns before interim columns. Both required parser changes. Vikram Solar shows the unit on PDF page 33 and the amounts on page 34. JSW Cement has one shared header on page 35. Its FY2025 loss must stay negative.

Download any linked PDF outside the repository and run the command below with the corresponding path. The script accepts one or more files and checks each SHA-256 against layout_checks.json. Its assertions cover source fields, available ratios and the four output files. It also checks the visual evidence endpoint when a cell is available.

```sh
python verify_layout.py ../Vikram.pdf ../JSW.pdf
```

## Unfamiliar summary layouts and reviewer routing

The fallback inspects numeric rows and reconstructs annual columns from nearby headings, scale and geometry. An issuer summary or a reference to the issuer's restated financial information anchors the search. Unclassified rows and suspected gaps in annual fields appear under Review and in the exceptions CSV. A reviewer can inspect the source page and submit a cited correction. Coverage is limited to recognised text summaries on the first 60 unrotated pages.

Across 21 predefined comparisons per public filing, Awfis matched 17, Blue Jet Healthcare matched 2, and a separate Concord Biotech holdout matched 17. All remaining selected fields were missing. Prior to these changes Awfis and Blue Jet each matched 2. The final build generated draft briefings for Awfis and Concord. Blue Jet had insufficient inputs. Each upload produced four readable draft exports. Review alerts appeared for all three. For Awfis and Blue Jet the review screen, exception CSV and source image endpoint were checked directly. The existing fourteen-filing replay also passed during development.

## Final submission replay

The updated replay matched all 396 selected fields in 19 filings by value, unit, physical PDF page and document digest. The earlier build matched 393. The reader now recognises the full row label “Revenue from contract with customers” and its plural form. Review the cited revenue basis before comparing issuers. The test opens the working spreadsheet, note, exception report and audit trail for every case.

| Filing | Earlier run | Final replay |
| --- | ---: | ---: |
| Fourteen earlier regression filings | See filing-level results above | 291/291 |
| Awfis | 17/21 | 21/21 |
| Blue Jet Healthcare | 2/21 | 21/21 |
| Concord Biotech | 17/21 | 21/21 |
| Inventurus Knowledge Solutions | 2/21 on first exposure | 21/21 |
| Jyoti CNC Automation | 15/21 on first exposure | 21/21 |

Inventurus and Jyoti were new to this test session and were tested sequentially on different revisions. Inventurus exposed serial-numbered rows and split headers. Jyoti exposed alternate CIN and profit wording. Both became development examples after the first run. The two first attempts together matched 17 of 42 selected fields. The replay characterizes regression coverage only. It does not measure full-note accuracy or analyst time saved.

Download the [Inventurus RHP](https://www.sebi.gov.in/sebi_data/attachdocs/dec-2024/1733477534705.PDF) and [Jyoti final prospectus](https://www.sebi.gov.in/sebi_data/attachdocs/jan-2024/1705060991840.pdf). Run the original PDFs through the normal upload and export workflow with the command below.

```sh
python verify_layout.py ../Inventurus.pdf ../Jyoti.pdf
```
## Frozen-build test on three new filings, 19 December 2026

Before any changes, the application at commit 699f3a9 processed two previously unused red herring prospectuses and one previously unused draft through the local upload workflow. No issuer rules, manual mappings, case edits or reviewer selections were applied. Each PDF had its own Mainboard case. The test exercised the rendered Review route, source-page image endpoint, briefing action and four exports. No bank systems were contacted.

| SEBI filing | Populated numeric inputs checked | What the reviewer saw |
| --- | ---: | --- |
| [DOMS Industries RHP](https://www.sebi.gov.in/sebi_data/attachdocs/dec-2023/1701689941844.pdf) | 22/22 | PDF page 28 separates annual results from a later six-month column. FY21 PAT and EPS retained their negative signs. Unmapped rows included EBITDA and borrowing components. |
| [India Shelter Finance RHP](https://www.sebi.gov.in/sebi_data/attachdocs/dec-2023/1702033205783.PDF) | 21/21 | On PDF page 26, two interim columns precede three annual columns. Total outstanding borrowings appeared in the unmapped-row alert. The objects excerpt stopped at “S. No.”. The Review screen and exception CSV requested a passage check. The analyst still needs to read the onward-lending row on page 25. |
| [Emcure Pharmaceuticals DRHP](https://www.sebi.gov.in/sebi_data/attachdocs/dec-2023/1703071663670.pdf) | 37/37 | FY21 operating revenue differs between PDF pages 33 and 99 (60,564.15 and 50,334.74 INR million). Review displayed both candidates, the exception CSV marked a high-priority conflict and briefing generation returned HTTP 409. The working draft and its exception record remained available for inspection. |

[Field-level audit](docs/holdout.csv) covers every populated numeric source input in these cases. The check compares the printed amount with its sign, field, period, unit and PDF page. Zero observed silent numeric discrepancies across 80 populated inputs. Withheld values, missing fields, narrative quality and downstream calculations are outside that denominator. Page numbers are one-based PDF positions. All three unmapped-row alerts were present in the rendered reviewer page and exported exception report, and each linked page returned a PNG. All 12 exports opened as spreadsheets, Word drafts or readable CSVs. Two briefing requests succeeded. One was blocked by the conflict. These observations do not measure analyst time or bank-wide policy compliance.

### Repeating the holdout

Download each linked filing, verify its SHA-256 against the field audit, start a new Mainboard case with the issuer name, and upload the PDF as Public, owner Issuer. Choose RHP for DOMS and India Shelter and Official filing for the Emcure draft. Leave inputs untouched. Compare Working against the audit, inspect Review and open the source page. Generate a briefing and download the four files under Outputs. For Emcure retain the conflicting candidates and export the current unresolved revision. For a production review, trace the reason for the difference before recording a choice.

### How the result relates to the UC2 brief

The four outputs, evidence review and conflict controls are demonstrated. The 95% mandatory-field target requires a denominator that includes all required missing fields. The 80 numeric inputs cannot establish that target. The previous Tonbo workbook and sample-note checks are described above. A banking reviewer still needs to confirm clause applicability and note quality with authorized inputs. The 60% first-draft time-saving target requires paired analyst trials. The local Flask test does not validate AWS or browser interaction by a human.

## Post-fix checks on 19 December

Replaying the three original holdouts kept the 80 original checks intact. India Shelter page 26 also matched three newly recognised annual borrowing amounts in INR million, 29,734.28 for FY2023, 20,593.95 for FY2022 and 14,807.18 for FY2021. The two interim columns were excluded. The page 25 extract now contains the 6,400 onward-lending amount. Each filing had six narrative entries, including an industry report title and a first risk. Strengths may be a heading only. These entries are partial extracts subject to review. The Emcure conflict continued to block briefing. All twelve exports opened.

Run `python verify_general.py` for 13 automated checks. Four cover mixed issuers, unconfirmed records, partially reported allocation totals and malformed worker uploads. A fixed seed draws 250 scenarios across Mainboard and SME with varying years, shares, prices, profits and revenues. It checks 500 results against separate market cap and margin calculations, including an unavailable margin at zero revenue. It also checks grouped numbers, negative values, malformed CSVs, conflicting prices, per-user paths, historical revision reads, worker attribution and the timing quality filter.

The trial report shows acceptance rates for each workflow, paired and pooled time reductions and medians by task order where recorded. No independent timing data is included. The 26-item overview is a working checklist. It does not establish the full UC2 mandatory-field score.

### Hosted verification

The Mumbai stack processed a real public DOMS upload through the queue. The test opened the cited page image, generated the briefing, parsed the workbook, note and both CSVs and verified uploader attribution. Three other logins could not see the case in their register. Requests for the case, workbook revision, evidence and job status returned 404 for each of those logins. Signing out required authentication again. This exercises ordinary app access boundaries with demo accounts, without assessing production security or concurrency under load.
