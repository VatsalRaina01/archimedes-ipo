# Operator guide

Return to the [quick start](../README.md). Use only fictional settings and permitted sources.

## Working with evidence

**Unfamiliar layouts.** Working → Find a passage searches verified text and stored OCR excerpts. Each match links to a physical page. Select Cite this passage to copy the document, page and excerpt into the missing-field form. Enter the correct key, normalized value and reason after verifying the page. Search results alone never change calculations. Annual summary extraction also handles split March dates, parenthesized losses, lettered footnotes and explicitly labelled units. Unknown units, missing cells and interim dates require inspection.

**Evidence requests.** Review → Policy and exposure evidence lists 25 potential inputs with suggested owners. Download the CSV and keep only applicable rows. Fill the value and evidence columns. Record provider and date when importing a response. Supply the applicable rules separately as JSON. Synthetic records stay marked as simulation. This workflow cannot certify real authority or completeness. Never upload confidential data to this prototype.

**Local Hindi and English OCR.** With Node.js and npm available, run these commands beside app.py. Installation needs network access once. Recognition runs locally.

~~~powershell
npm.cmd ci --ignore-scripts --no-audit --no-fund
python verify_local.py --ocr
~~~

Choose Documents → Scan reader → Hindi + English before uploading the PDF. Use a fresh case when retrying an identical source. This mode reads up to 25 scanned pages, saves up to 4,000 characters per page and stops after a four-minute recognition budget. Oversized sheets taller than 1,500 PDF points get a labelled preview of the top 40%. Other pages with usable embedded text continue through the standard parser. Review omitted pages and characters manually. The local desk processes one request at a time.

**Live local briefing.** Optional. Start Ollama with a locally installed Phi model. Keep cloud models disabled and use only public or simulated cases. Before starting the desk run the following in PowerShell.

~~~powershell
python verify_local.py --model phi:latest
$env:ARCHIMEDES_OLLAMA_MODEL="phi:latest"
python app.py
~~~

In Outputs select Generate briefing. Check the displayed mode. The model receives calculated metric options over loopback and returns IDs. Invalid, slow or duplicate results fall back to a template. Amounts, policy outcomes and references stay under code control. No model is required. Leave the variable unset for the standard demonstration.

**Individual local accounts.** Optional. Stop the app first. To keep the original register separate choose a new directory and use that same location each time. Create accounts in a private terminal. The prompts do not echo passwords.

~~~powershell
$env:ARCHIMEDES_DATA="$PWD/data/team"
python accounts.py maker analyst
python accounts.py checker reviewer
python accounts.py observer viewer
python app.py
~~~

The first account activates mandatory login for this data folder. Repeat the command to reset an account and revoke previous sessions. Run python accounts.py observer disable to remove that login. Anyone with write access to the data folder has administrative control. Protect it using operating system permissions.

| Action | Analyst | Reviewer | Viewer |
| --- | --- | --- | --- |
| Read register and case details including excerpts | Yes | Yes | Yes |
| Create cases, import files, add and correct values, run briefing | Yes | No | No |
| Resolve competing observations and mark draft reviewed | No | Yes | No |
| Add comments, view original files and download exports | Yes | Yes | No |

A previous preparer cannot mark their own inputs reviewed after switching roles. For an assigned case, an analyst enters an existing reviewer login at creation. Only that pair can open the case and its revisions. Only the reviewer can download the review pack. Leaving the assignment blank creates a shared case. Keep it on loopback. A draft review acknowledges outstanding exceptions and never authorizes investment.

**Timing study.** Run python study.py --blank trials.csv for an empty log. Use anonymized IDs. For each pair, have the same analyst produce equivalent reviewed outputs on matched filings with and without the tool. Alternate order across pairs. Time from receiving documents through completed checks and corrections. Ask a separate reviewer to use the same quality checklist for both. Enter positive seconds, distinct analyst and reviewer identifiers and yes/no outcomes. Run python study.py trials.csv for a median of (manual seconds minus assisted seconds) divided by manual seconds across accepted pairs. Record all attempts and report exclusions. The tool validates entries. Independence and comparability require a real study.

## Inputs and trust boundaries

- Use public or fictional data for demonstrations. The local team exercise allows Internal, Confidential and Restricted classifications only in assigned cases. Each protects the entire case using the same two-person access list. Assigned cases disable cloud OCR and remote model calls. The prototype relies on the machine owner to secure the database and files. It does not encrypt them or redact individual cells.
- Use the final RHP for financials, dated official updates for subsequent changes, the allocation filing for anchor evidence, and authorized policy clauses for limits. Label market snapshots with their provider and retrieval time in IST. The prototype flags missing timestamps and day differences relative to intake. It cannot establish that an uploaded source was current on another appraisal date.
- Prior notes and spreadsheets guide output structure only. Upload a DOCX or XLSX as Template only. The latest mapping adds a front table or sheet using recognised field labels in reference order. Use labels like Issuer name, Upper band, Risks or Peer comparison. Values, formulas, macros and arbitrary formatting are never transplanted into the output. Broken references are counted separately. It does not import those documents as current issuer facts. External portal links alone supply no observation.
- Documents accepts PDF, exposure PPTX, evidence CSV and JSON policy configurations. File size is limited to 32 MiB including local request overhead. An evidence CSV uses field,value,evidence with an optional unit column. Use UTF-8. Use plain decimals or quote grouped values such as "1,23,456.78". Parentheses indicate a negative amount. For database exports include an issuer column on every row to check it against the case name. Without issuer labels you must check scope yourself. If status is supplied, only blank, confirmed, verified or approved is accepted. The evidence template uses request_status for historical context. Re-download older templates before responding. A status label never certifies authority. A CSV reference counts the header as row 1.
- The field list in Documents and the bundled CSVs give examples. Annual inputs include Revenue, Income, PAT, EBITDA, Borrowings, Net worth, Cash and equivalents and Operating cash flow followed by a space and FY2026 or another four-digit financial year. Amounts use INR Mn. EPS, Diluted EPS and NAV per share use INR. Application and bank exposure amounts use INR Cr.
- The rule file supplies a version, a segment and rules with clause references. The Mainboard example covers market cap, free float, bank holding, group, industry, profitability windows, issuer grade and stop-loss percentage. An SME file must declare SME and use the applicable subset. Incompatible configurations are rejected. A mismatched selected version suspends configured conclusions. Built-in previews remain conditional. A facility grade cannot establish issuer eligibility. Broad capital-market exposure cannot establish direct equity utilisation.
- Windows with the English recognition feature can use Read-Scans.ps1 locally. Tesseract with English data takes precedence on PATH. Set ARCHIMEDES_WINDOWS_OCR to off to disable the Windows fallback. Unsupported scripts, disabled OCR, missing tools and pages beyond the first 25 scanned pages require inspection. A transcription is a review aid. Never treat OCR text as a validated numerical value or policy.
- The confidence grade is an ordinal aid. A passage or OCR transcription scores 1. A structured match or supplied value scores 2. A reviewer selection or matching document scores 3. The scale does not measure statistical accuracy. Page references are physical PDF indices starting at 1. Highlights depend on a successful text match. Corrections validate the referenced page, slide or row. The reviewer must verify what it says.

## Architecture and numerical conventions

Flask routes validate intake and store immutable revision snapshots in SQLite. PDFium reads page text and renders evidence. Python parses PPTX XML and CSV, validates rule JSON and compares observations. The controls module checks consistency before Decimal arithmetic. The check engine separates source conflicts, conditional tests, missing evidence and policy breaches. Revision-specific output uses python-docx and openpyxl. Excel formula cells recalculate on opening. An adjacent column carries the application's evaluated result. Editing an exported workbook does not update the case.

Review confidence and the principal input source accompany each observation. Conflicting evidence is withheld until resolved. One crore equals ten million INR. PAT margin uses operating revenue, and a separate metric uses total income. Basic EPS, diluted EPS and PAT divided by pre-issue shares produce different multiples. Enterprise value uses the selected year's closing debt and cash equivalents and the upper band share value. Other bank balances are excluded from this calculation. Peer statistics include the positive P/E rows in the supported comparison table. Analysts should check dates, accounting basis and comparability.

A gross OFS and an employee-adjusted offer use different bases. OFS share count divided by post-issue capital cannot establish verified free float. Anchor concentration measures the largest reported lines. It does not consolidate related funds. The Excel scenario sheet shows pro rata amounts and quantities rounded down to whole lots. The application is a proposed amount, not a guaranteed allocation. The interest example uses simple interest on a 365-day basis. Compound funding structures, indicative market premiums and projected listing gains require separate evidence.

Offline briefing generation selects calculated statements from templates. Optional model integration can only select indices from those statements. It has no authority to generate amounts or change policy results. No model or external service is required for the local exercise.


## Release controls

- Identify the owner and date when supplying a non-synthetic policy. Enter local dates in IST. A second distinct version suspends decisions. A reviewer must select the latest eligible rule set in Review and give a reason. Tied effective dates also require selection. A version mismatch with separate evidence still requires resolution. Scanned policy excerpts alone cannot establish an active rule.
- Equal values retain matching sources and prefer the RHP for general issuer facts, anchor evidence for allocations and policy evidence for eligibility. Different values stay on hold until resolution. The 3/3 label is a review grade, never a document count.
- The optional field Scenario premium per share accepts signed INR. Application, annual funding rate, funding days, demand multiple, upper band and lot size drive a whole-lot allocation. Net gain deducts simple interest on the entire application. The annualised return uses net gain divided by the application, multiplied by 365 over the funding days. No prediction or indicative market price is inferred.
- The earnings comparison requires annual data. Draft filing passages require validation. A dash for non-current debt is interpreted as nil only when the reported debt bridge reconciles within 0.02 million.

## Optional deployment design

The local prototype is the tested entry point. Prepare-AWS.ps1 stages only the application code and the SAM template. The sample architecture includes an HTTP API, a web function, an SQS document worker and private object storage. The deployment includes synthetic examples. Hosted logins have separate case workspaces and equal demo capabilities. Local team mode supports analyst and reviewer assignments. The template enables Textract and would send scans to AWS. Do not use this template for confidential material. Verify service permissions, sign-in, retention, cost and failure recovery before deployment.
