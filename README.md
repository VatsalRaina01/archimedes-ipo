# Archimedes · IPO review desk

**AUreka 2026 · Use Case 2 · Team Archimedes**

Archimedes turns IPO filings into an Excel working, a draft investment committee note, an exception report and an audit trail. A reviewer can follow a number back to the source page, resolve conflicting evidence and see which calculations changed.

## Start here for the prototype review

- **With a reviewer account**, open the [AWS demo](https://qarg6kgzf5.execute-api.ap-south-1.amazonaws.com/) and sign in with the individual application login supplied privately. You do not need an AWS account.
- **Without a reviewer account**, [run the same exercise locally](#run-locally). The sample documents are included. No sign-in or API key is needed.
- **To see the workflow before setup**, open the narrated three-minute MP4 in the HackerEarth additional file. The same archive contains a revision 8 review pack.

Choose **Start synthetic review exercise**. Select ₹240 and cite page 1 of the offer PDF. The market cap returns to ₹2,400 crore while group exposure remains ₹4 crore above the simulated limit. [Follow the review steps](#try-a-review-in-three-minutes).

![A fictional issuer with a group exposure exception and source-linked valuation](docs/overview.png)

## What a reviewer can verify

On 19 December the unchanged application processed three fresh public IPO filings. All 80 populated numeric inputs matched their cited pages. Emcure disclosed two different FY21 operating-revenue figures. The desk showed both and blocked briefing until review. The initial India Shelter excerpt stopped at a table heading. The updated reader captures the onward-lending row, general corporate purposes and total. On replay it also recovered three annual borrowing amounts. Open **Review → Check passage** and inspect the source before accepting a narrative. See the [field-level evidence](docs/holdout.csv) and [frozen-build results](VALIDATION.md#frozen-build-test-on-three-new-filings-19-december-2026).

The current [regression replay](VALIDATION.md#final-submission-replay) matched 396 selected fields across 19 development filings. The Overview checklist counts available offer terms, latest-year figures and narrative sections. Expand it to see missing and disputed fields. Availability alone cannot establish accuracy.

### Test a new dataset

Use one issuer per case. Include an optional `issuer` column to check each row against the case name. Without that column, verify the scope manually. Explicitly rejected or pending status values stop the import. Upload a UTF-8 CSV export with field, value and evidence columns. An optional unit and fiscal year make the basis explicit. This example uses alternative column names accepted by the same importer.

```csv
Metric,Amount,Fiscal Year,Units,Source
Revenue,"1,240.50",2025,INR Cr,Annual report page 45
PAT,(120.50),2025,INR lakh,Annual report page 45
Upper band,240,,INR,Price announcement
Post issue shares,100000000,,shares,Capital structure
```

The example should show INR 12,405 million in revenue, a loss of INR 12.05 million and INR 2,400 crore in market capitalisation. Unknown columns and fields require mapping before import. Avoid combining issuers or supplying an arbitrary database dump. Use public or fictional data on the hosted site.

## Run locally

Use **Python 3.11** and open a terminal in the extracted folder containing `app.py`. Internet access is needed to install dependencies. The exercise runs locally without cloud services, an external AI model or OCR.

If starting from GitHub, first run

```sh
git clone https://github.com/VatsalRaina01/archimedes-ipo.git
cd archimedes-ipo
```

**Windows PowerShell** with Python 3.11 on PATH

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

**macOS or Linux**

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). The first launch prepares a sample case. Choose the exercise below to create a separate case with conflicting prices. Stop the server with Ctrl+C. For the verification commands below, use the same virtual environment's Python executable in place of `python`.

## Try a review in three minutes

1. Choose **Start synthetic review exercise**. Two sources disagree on the upper price. Dependent calculations stay pending until a reviewer selects a value.
2. In **Review**, open page 1 of [the sample offer](samples/Synthetic_Offer.pdf). Select **₹240**, enter the reason and save. The other figure, ₹235, comes from a conflicting snapshot.
3. In **Overview**, check the ₹2,400 crore market cap and 32× earnings multiple. The simulated group exposure of ₹48 crore breaches the fictional ₹44 crore limit. Resolving the price leaves that exception open.
4. In **Working**, search for `PAT FY2026`, inspect the page image and compare the 12.5% operating-revenue margin with the 12% total-income margin. Click a revenue bar in **Overview** to open the corresponding source observation. Expand the 12 anchor allocations in **Working** to check the top five lines' 63% share.
5. In **Outputs**, generate the briefing and review the changes between revisions. Download the **Excel working**, **Word draft**, **exception CSV** and **audit CSV** for the same revision. Marking a draft reviewed acknowledges disclosed exceptions. It cannot authorize a trade.

![Two sources give different prices and the reviewer must record a reason](docs/review.png)

## Reproduce the Tonbo reference case

Use four permitted public documents stored outside your checkout. Run the following command with your own local file paths in the indicated order. No files are downloaded and the replay uses a temporary case register.

```sh
python verify_tonbo.py "RHP.pdf" "Anchor letter.pdf" "NSE issue information.pdf" "Post-anchor parameters.pdf"
```

For the interactive walkthrough, open a Mainboard case for Tonbo Imaging India Limited. Upload those four sources in Documents as RHP, Anchor filing and two Official filings. Open Working → Earnings basis to compare reported EPS with profit per pre-issue share. The [validation report](VALIDATION.md) separates the filing-only run from the simulated conflict and policy test.

## Review quality and first-draft timing

Open [the offline trial timer](docs/trial.html) from a local copy of this repository. Use anonymous IDs. Work with two unfamiliar, comparable filings per pair and a separate reviewer. Start before opening the sources and stop when the working, draft and exceptions are ready. The second person checks both drafts against the same checklist. Record the decision, download the CSV after each pair, and run `python study.py path/to/archimedes-trials.csv`. Retain failed trials and reasons. The timer alternates which method goes first within one session. The team should keep timing logs outside the repository.

In Excel, select a document ID in Inputs to open the corresponding Sources row. Policy lists the cited inputs, rules and reviewer notes. The Word note uses the same document IDs. See [validation](VALIDATION.md) for scope and known limitations.

## How it works

| Stage | Implementation |
| --- | --- |
| Evidence | PDFium reads embedded text and renders pages. CSV, policy JSON and supported exposure PPTX files have separate import paths. Each source has a SHA-256 digest. |
| Working | Python Decimal calculations use explicit periods and units. Conflicts withhold affected values. Excel contains formulas alongside the application's results. |
| Review | Flask and SQLite store versioned case snapshots. The optional local team mode separates analyst, reviewer and viewer permissions. |
| Briefing | Templates work offline. Optional local Ollama or AWS Bedrock can select precomputed statements. Invalid selections fall back to templates. |
| Exports | python-docx and openpyxl produce the draft and working. CSV reports preserve exceptions and review decisions. |

## Verification

```sh
python verify_demo.py
python verify_edges.py
python verify_team.py
python verify_general.py
```

The smoke test checks the demo and a second issuer. The three test suites cover **79 tests** across edge cases (56), team controls (10) and general validation (13). The general suite includes 250 seeded financial scenarios. The [validation guide](VALIDATION.md) includes reproducible checks for 93 selected figures across three real filings. This is a known-layout regression set. Unfamiliar layouts still need review.

Run `python verify_layout.py ../Vikram.pdf ../JSW.pdf` to test the split-page and shared-heading examples. The [table tests](VALIDATION.md#adaptive-table-extraction-18-december-2026) cover 291 selected fields across fourteen filings. The guide separates first attempts from retests. The app never loads the reference file.

See the [operator guide](docs/guide.md) for input formats, evidence requests, individual logins, optional offline Hindi and English OCR, local model setup and the timing study.

## Scope and data handling

The example issuer, policy thresholds, exposure figures and scenarios are fictional. The public repository excludes organizer materials, real filings, private configurations, credentials and user databases. Upload only public or synthetic material you are permitted to use.

The default local data folder is `data/`. Before committing changes from a fresh clone, keep working files outside the checkout with `ARCHIMEDES_DATA` or add the data folder and environment files to your local Git exclusions.

The default server binds to loopback and uses a single local identity. Keep it off public interfaces. Local team mode supports assigned analyst and reviewer pairs for new private cases. A blank assignment creates a shared case. The AWS demo separates reviewer workspaces by username. Use the individual login provided privately. This prototype provides decision support and leaves all investment decisions to authorized people.

For hosting, follow the [AWS deployment and reviewer smoke test](docs/aws.md). The [final replay](VALIDATION.md#final-submission-replay) reports first-pass and post-fix results.
