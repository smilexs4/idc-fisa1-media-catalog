# Automated ingestion & cataloguing of media files

*Preluarea și catalogarea automată a fișierelor media* · Project sheet 1 (Fișa 1)
Cloud Data Engineering (IDC) · Master Tehnologii Multimedia, year II · UTCN · 2026–2027
Coordinator: Conf. Dr. ing. Bogdan Orza

**Team: Echipa 2** — Sabo Loredana · Szekely Gian · Benedek Laszlo

Every image or video uploaded to the `raw/` zone of the data lake is validated, described and
catalogued automatically: an Azure Function reads its technical metadata, writes a preview to
`previews/` and stores one record per file in Azure Cosmos DB. A Power BI report shows the
catalog by type, resolution and duration.

---

## Architecture

```mermaid
flowchart LR
  U[upload] --> RAW[(ADLS Gen2<br/>raw/)]
  RAW -- BlobCreated --> EG[Event Grid<br/>system topic]
  EG --> F[Azure Function<br/>Flex Consumption · Python 3.14<br/>catalog_new_file]
  CSV[(raw/catalog/filme.csv)] -. film metadata .-> F
  F --> PREV[(ADLS Gen2<br/>previews/)]
  F --> COS[(Cosmos DB for NoSQL<br/>catalog / media)]
  F -. logs .-> AI[Application Insights]
  COS --> PBI[Power BI report]
```

| Part | Azure resource | Role |
|---|---|---|
| Data lake | Storage account, hierarchical namespace (ADLS Gen2) | `raw/` uploads (S1 clips, S2 images, S3 `catalog/filme.csv`), `previews/`, `app-package` |
| Trigger | Event Grid system topic + subscription `raw-blob-created` | `BlobCreated` events from `raw/` only, 10 delivery attempts in 24 h |
| Processing | Function App, Flex Consumption, Python 3.14 | `catalog_new_file`: validate, read metadata (ffprobe / Pillow), preview, upsert |
| Catalog (I1) | Cosmos DB for NoSQL, serverless, `catalog` / `media`, partition key `/id` | one document per file, `id = sha1(path)` |
| Logs | Log Analytics + Application Insights | runs, failures, timings |
| Report (I7) | Power BI (SaaS) | report on Cosmos DB, Entra ID sign-in, cloud refresh |

**No keys in code.** The Function uses its system-assigned managed identity:
*Storage Blob Data Owner* on the storage account and *Cosmos DB Built-in Data Contributor* on the
Cosmos DB account. People get the same kind of data roles through `operatorPrincipalId`.
Power BI reads Cosmos DB with the user's Entra ID sign-in, not an account key.

All resources carry the course tags `curs`, `echipa`, `fisa`.

## Repository layout

| Path | What |
|---|---|
| `infra/main.bicep` | the whole Azure infrastructure (one template, two passes) |
| `infra/team.bicepparam` | team label and teammates' ids for the role assignments |
| `function_app/` | the Function: `function_app.py` (Azure wrapper), `catalog_core.py` (all logic, no Azure code), `host.json`, `requirements.txt` |
| `function_app/bin/` | static Linux `ffmpeg` / `ffprobe` (not in the source; see deployment step 3) |
| `scripts/build_testdata.py` | builds `testdata/` from the downloaded files in `res/` |
| `scripts/catalog_local.py` | runs the catalog core locally on `testdata/` and scores it against `manifest.csv` |
| `scripts/export_report_csv.py` | flat CSV of a catalog run, for a Power BI prototype |
| `scripts/get_ffmpeg_linux.py` | downloads the Linux FFmpeg build (MD5-checked) into `function_app/bin/` |
| `scripts/pack_function.py` | zips `function_app/` for deployment |
| `scripts/cosmos_check.py` | reads the catalog back from Cosmos DB and compares it with the local run |
| `scripts/cost_report.py` | actual cost per service from Azure Cost Management, and the cost per file |
| `docs/measurements.md` | the measurements report (I8): time, quality, cost, against the targets |
| `testdata/` | 40 test files + `manifest.csv` (expected result per file) + attribution README |
| `powerbi/catalog_report.pbix` | the Power BI report |
| `presentation/` | slide deck sources and screenshots |
| `out/` | generated: local run, cloud run, deployment zip |

## Prerequisites

- **Azure for Students** subscription. Our subscription only allows the regions
  `francecentral`, `spaincentral`, `belgiumcentral`, `germanywestcentral`, `switzerlandnorth`
  (policy *Allowed resource deployment regions*); we use `germanywestcentral`.
- **Azure CLI** with Bicep (`az bicep install`), signed in with `az login`.
- **Python 3.14** with Pillow (`pip install pillow`) for the local scripts.
- **FFmpeg** on the local machine (`winget install Gyan.FFmpeg`) for the local run.
- **Power BI Desktop** for the report.

## Deployment

All commands are PowerShell, run from the project folder. Replace `rg-idc-proiect-f1e2` with your
resource group; the test environment used so far is `rg-idc-check`.

**1. Resource providers** (once per subscription)

```powershell
foreach ($ns in 'Microsoft.EventGrid','Microsoft.Web','Microsoft.DocumentDB','Microsoft.Insights','Microsoft.OperationalInsights') { az provider register -n $ns --wait }
```

**2. Infrastructure, pass 1** (everything except the Event Grid subscription)

```powershell
$rg = 'rg-idc-proiect-f1e2'
$me = az ad signed-in-user show --query id -o tsv
az group create -n $rg -l germanywestcentral --tags curs=IDC echipa=E2 fisa=1
az deployment group create -g $rg -n pass1 -f infra/main.bicep -p infra/team.bicepparam -p operatorPrincipalId=$me deployEventSubscription=false
```

`infra/team.bicepparam` holds the team label and the teammates' Entra ID object ids (see *Working as a team*).

The outputs list the generated names (`stidc…`, `func-idc-…`, `cosmos-idc-…`).

**3. Function code** (Linux FFmpeg, zip, remote build)

```powershell
python -I scripts/get_ffmpeg_linux.py function_app/bin
python -I scripts/pack_function.py function_app out/deploy/function_app.zip
az functionapp deployment source config-zip -g $rg -n <func-idc-…> --src out/deploy/function_app.zip --build-remote true
```

**4. Infrastructure, pass 2** (the Event Grid subscription needs the deployed function)

```powershell
az deployment group create -g $rg -n pass2 -f infra/main.bicep -p infra/team.bicepparam -p operatorPrincipalId=$me deployEventSubscription=true
```

**5. Upload** (the film catalog first, then the media)

```powershell
az storage blob upload --auth-mode login --account-name <stidc…> -c raw -n catalog/filme.csv -f testdata/raw/catalog/filme.csv --overwrite
az storage blob upload-batch --auth-mode login --account-name <stidc…> -d raw --destination-path afise -s testdata/raw/afise --overwrite
az storage blob upload-batch --auth-mode login --account-name <stidc…> -d raw --destination-path clipuri -s testdata/raw/clipuri --overwrite
az storage blob upload-batch --auth-mode login --account-name <stidc…> -d raw --destination-path edge -s testdata/edge --overwrite
```

**Clean-up**

```powershell
az group delete -n $rg --yes
```

## Test data

`scripts/build_testdata.py` builds 40 files (271 MB) from `res/`; it never changes `res/`:
CC BY open-movie clips and posters (Sintel, Big Buck Bunny, Elephants Dream), the team's own
iPhone photos and clips, synthetic clips generated with FFmpeg (HEVC, 4K, 60 fps, portrait,
no audio), and 18 edge cases (broken files, odd names, other containers, a copy under a new name).
`testdata/manifest.csv` gives the expected status and reference values for each file;
for the synthetic clips the reference is exactly what FFmpeg was asked to generate.

Naming rule: `<film_id>__<variant>.<ext>`. The part before `__` is looked up in `filme.csv`;
no match gives a record without film metadata (`filmMatch`), not an error.

```powershell
python -I scripts/build_testdata.py --res res --out testdata --ffmpeg-bin "<folder with ffmpeg.exe>" --clean
```

## Running the tests

**Local** (no Azure):

```powershell
python -I scripts/catalog_local.py --testdata testdata --out out/local_run --ffmpeg-bin "<folder with ffmpeg.exe>"
```

**Cloud** (after the upload):

```powershell
$env:COSMOS_TOKEN = az account get-access-token --scope https://cosmos.azure.com/.default --query accessToken -o tsv
python -I scripts/cosmos_check.py "https://<cosmos-idc-…>.documents.azure.com:443/" out/local_run/catalog.jsonl out/cloud_run
```

## Results (28.11 and 01.12.2026)

| Measurement | Local (laptop) | Azure |
|---|---|---|
| Files with the expected status | 39/39 | 39/39 (30 ok · 8 error · 1 skipped) |
| Synthetic clips: fields equal to the generation parameters | 30/30 | — |
| Real files: fields equal to the manifest | 96/96 | — |
| Technical fields equal between local and cloud | — | 390/390, error messages identical |
| Records after reprocessing a file | 39 → 39 | 39 → 39 (same id, new event time) |
| Time per file | median 255 ms video, 95 ms image | function median 0.4 s |
| Upload → record in the catalog | — | ~1 s warm, ~5 s after scale-to-zero |
| Failed runs | — | 0, apart from 4 forced in the retry test |
| Retry after a failure (R8) | — | Cosmos DB write broken for 2.5 min: 4 failed runs, Event Grid retried after 10 s, 30 s, 1 min, 5 min; record written, still 39 records |
| Power BI refresh from Cosmos DB | — | 3 s, completed |
| Actual cost, 20.11–01.12.2026 | — | €0.0019 for the resource group, ≈ €0.00005 per file |

Every indicator with its target and how it is measured: [`docs/measurements.md`](docs/measurements.md).

The cloud uses FFmpeg 7.0.2 (static Linux build), the laptop FFmpeg 9.1; the results are identical.

## Design decisions

- **One record per blob path**, `id = sha1(path)`: reprocessing overwrites the record (upsert), never duplicates it.
  A copy under another name is a second record; `contentHash` (SHA-256) shows the copies.
- **Every container FFmpeg can read** is accepted (MP4, MOV, MKV, OGG, AVI); the container is recorded.
- **Display size**: video rotation (phones store portrait as landscape + rotation) and EXIF orientation are applied.
- **iPhone MPO** images are catalogued as JPEG (`formatDetail` keeps `MPO`).
- **Variable frame rate** is flagged when the average differs from the nominal rate by more than 0.001 fps.
- **Unreadable media is not an exception**: it gets `status: error` with the reason and is not retried.
  Infrastructure failures (download, upload, Cosmos DB) raise, so Event Grid redelivers the event.
- **Previews** go to `previews/<path>.jpg` (max 320 px), outside `raw/`, so they never trigger a new run.
- **Privacy**: from EXIF only camera make, model and date are stored, never GPS.
- **Report groupings** (`resolutionClass`, `orientation`, `durationBucket`) are computed when the file is catalogued.

## Obstacles and fixes

| Problem | Cause | Fix |
|---|---|---|
| The course's Bicep example deploys to `westeurope` | Azure for Students allows only 5 regions | read the policy first, deploy to `germanywestcentral` |
| Build script crashed on `afiș` | the Windows console uses cp1252 | the scripts print UTF-8 |
| iPhone clips not flagged as variable frame rate | 29.992 vs 30 fps is under a 0.01 threshold | threshold 0.001 |
| `COUNTROWS ( catalog )` fails in Power BI | `CATALOG` is a reserved word in DAX | quote the table: `'catalog'` |
| Log queries failed on `kind`, later on `last` | reserved words in KQL | renamed the columns |
| Cosmos DB v2 connector returns flattened columns (`technical.width`) | the connector flattens nested documents | one Power Query step strips the prefixes, so the report kept its columns |
| First file after idle waits ~5 s | Flex Consumption scales to zero | accepted; one always-ready 2 GB instance would cost ≈ $26 a month |
| Cost query returned HTTP 429 | Cost Management allows only a few queries per minute | `cost_report.py` waits and retries |

Handled in advance, not observed: the empty `CreateFile` event Data Lake storage can send before a
write (the Function ignores it) and the execute permission a zip made on Windows loses (the
Function copies FFmpeg to `/tmp` and sets it).

## Cost control

Monthly budget `budget-idc-proiect` of €10 on the subscription (credit: €90), email alerts at
50 %, 80 %, 100 % of actual cost and 100 % of forecast cost. Budgets only warn.

Measured: the whole test (39 files, reprocessing, Power BI refreshes) cost **€0.0019** from
20.11 to 01.12.2026, about **€0.00005 per file**. Functions, Event Grid and Log Analytics stay
inside their monthly free amounts; only storage and Cosmos DB requests cost anything. Every
service is serverless or consumption-based and scales to zero, so nothing has to be stopped
after a work session. The estimate until 13.01.2027 is about €0.11; details and the cost of
the alternatives (provisioned Cosmos DB, always-ready instances) are in
[`docs/measurements.md`](docs/measurements.md).

## Working as a team

| What | Where | Access |
|---|---|---|
| Code, infrastructure, scripts, report, deck sources | this Git repository (private on GitHub) | collaborators |
| Azure resources | the resource group in the deployer's Azure for Students subscription | `teamPrincipalIds` in `infra/team.bicepparam`: each teammate gets **Owner on the resource group** (redeploying the template creates role assignments, which Contributor cannot do), **Storage Blob Data Contributor** and **Cosmos DB Built-in Data Contributor** |
| Power BI report | `powerbi/catalog_report.pbix` | open in Power BI Desktop, sign in with your own UTCN account (needs the Cosmos DB role above). Free licenses cannot share workspaces |
| Test media (`res/`, test clips and photos) | Teams / OneDrive | too large for Git, and partly our own recordings |
| Slide deck | Claude artifact owned by Benedek Laszlo | shared from the deck's Share menu |

Everyone in the team is in the UTCN Entra ID tenant, so no guest invitations are needed. To add a person,
look up their object id and add it to `teamPrincipalIds`, then redeploy pass 1:

```powershell
az ad user show --id <first.x.last@student.utcluj.ro> --query id -o tsv
```

All resources run on the deployer's student credit, and the budget alerts go to the deployer. For experiments,
each teammate can deploy the same template in their own subscription.

Kept out of Git (`.gitignore`): the course material from the teacher, the semigroup sheet (other students'
e-mail addresses), the test media, the Linux FFmpeg binaries, generated output except the result summaries,
and the full screenshots with account details (the cropped copies are kept).

## Licenses

Test media: see `testdata/README.md` (Blender Foundation open movies under CC BY 2.5 / 3.0,
a Wikimedia Commons image under CC BY-SA 3.0, the team's own recordings).
`function_app/bin/` contains the static FFmpeg build from johnvansickle.com (GPLv3).
