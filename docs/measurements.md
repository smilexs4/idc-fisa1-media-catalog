# I8 · Measurements report: time, quality, cost

Fișa 1 · Echipa 2 · status **01.12.2026**. The cost part will be updated with the full December bill
before the final presentation (13.01.2027).

## Setup

| | |
|---|---|
| Subscription | Azure for Students, region `germanywestcentral`, resource group `rg-idc-check` |
| Infrastructure | `infra/main.bicep` v1 (deployed 28.11.2026) |
| Function | Flex Consumption FC1, Python 3.14, 2048 MB instances, static FFmpeg 7.0.2 |
| Test set | 39 files: 21 normal (13 clips, 8 images) in `raw/clipuri`, `raw/afise`; 18 edge cases in `raw/edge/` |
| Reference | `testdata/manifest.csv` (expected status and fields per file) and the local run on the laptop (FFmpeg 9.1) |
| Runs | 28.11.2026: normal set at 14:44, edge set at 14:51 (after 7 min idle), one re-upload. 01.12.2026, 18:47–18:56 UTC: forced-failure test (R8). |

## Indicators against targets

| Indicator | Target | Measured | How it is measured |
|---|---|---|---|
| Upload → record in the catalog | ≤ 10 s | 1.0 s median warm, 5.8 s max | `ingest.latencyMs` in every record: write time − Event Grid event time |
| Function time per file | ≤ 2 s | 0.4 s median, 1.1 s max | `ingest.functionMs` in every record |
| Technical fields vs reference | 100 % | 126 / 126 | `scripts/catalog_local.py` against `manifest.csv` and the synthetic clips' parameters |
| Cloud result = local result | 100 % | 390 / 390 | `scripts/cosmos_check.py` |
| Files with the expected status | 39 / 39 | 39 / 39 | `manifest.csv` |
| Duplicates after reprocessing | 0 | 0 (39 → 39 records) | re-upload, count in Cosmos DB |
| Failed runs | 0 files lost | 0, apart from 4 forced in the R8 test, all redelivered | Application Insights |
| Retry after a transient failure (R8) | record written once the fault is fixed | 4 failures, record written at the 5th delivery | forced Cosmos DB error, Application Insights, Event Grid metrics |
| Cost per file | ≤ €0.001 | ≈ €0.00005 | `scripts/cost_report.py` ÷ 41 runs |
| Cost per month | ≤ €10 (budget) | €0.0019 so far | `scripts/cost_report.py`, budget `budget-idc-proiect` |

All targets are met, the retry rule (R8) included: it was tested with a forced failure on 01.12.2026 (section 3).

## 1 · Time

| Batch | Files | Upload → record, median | max | Function, median | max |
|---|---:|---:|---:|---:|---:|
| Normal set (first file cold) | 21 | 1.04 s | 5.77 s | 0.50 s | 1.06 s |
| Edge set, after 7 min idle | 18 | 5.08 s | 5.63 s | 0.27 s | 0.54 s |
| Re-upload of one clip | 1 | 0.8 s | | | |
| Laptop, same core code | 39 | | | video 255 ms · image 95 ms | 641 ms |

- Flex Consumption scales to zero when idle. The first files after a pause wait about 5 s for an
  instance to start; a warm instance catalogues a file in about 1 s.
- The function's own work (download, probe, preview, upsert) takes under half a second; the rest is
  event delivery and, after idle, the cold start.
- Uploading the 21 normal files (207 MB) with `az storage blob upload-batch` took 23 s.

## 2 · Quality

- **Status:** 39 / 39 as expected: 30 `ok`, 8 `error` (empty, truncated, renamed non-media files),
  1 `skipped`.
- **Fields:** 96 / 96 fields of the real files equal the manifest; 30 / 30 fields of the synthetic
  clips equal their generation parameters (local run).
- **Cloud vs local:** 390 / 390 technical fields identical, error messages included, although the
  cloud uses FFmpeg 7.0.2 and the laptop 9.1.
- **Previews:** 30, one per `ok` file, in `previews/`, none of them started a new run.
- **Copies:** `contentHash` finds the 5 groups of identical files stored under different names.

## 3 · Robustness

- **Reprocessing:** re-uploading a catalogued file keeps 39 records; the record keeps its `id`
  (`sha1(path)`) and gets a new event time.
- **Failures:** 0 failed requests and 0 exceptions in Application Insights from 28.11 to 01.12.2026
  (41 function runs), apart from the 4 failures forced in the retry test below.
- **Retries (R8):** Event Grid redelivers up to 10 times within 24 h when the function raises (infrastructure
  errors only; unreadable media is recorded as `error` and not retried).

### Forced-failure test, 01.12.2026

The Function's `COSMOS_CONTAINER` setting was pointed at a container that does not exist, so every run
failed on the Cosmos DB write. Then `raw/afise/sintel__poster.jpg` was re-uploaded, and after 2.5 min the
setting was restored. Times are from the upload (18:48:34 UTC):

| Time | Event | Result |
|---|---|---|
| 0 s | upload (`BlobCreated`) | |
| +7 s | 1st delivery (includes the cold start) | failed: `CosmosResourceNotFoundError` |
| +18 s | retry after 10 s | failed |
| +48 s | retry after 30 s | failed |
| +1 min 48 s | retry after 1 min | failed |
| +2 min 36 s | setting restored (the app restarts) | |
| +6 min 53 s | retry after 5 min | **succeeded**: record written, function 0.46 s |

- Event Grid metrics: 4 failed delivery attempts, 1 successful delivery. The intervals (10 s, 30 s, 1 min,
  5 min) follow Event Grid's back-off schedule.
- The record kept its `id` and got the new event id and event time; the catalog still has 39 records,
  and `scripts/cosmos_check.py` still finds 390 / 390 fields equal to the local run.
- Nothing had to be re-uploaded by hand. An outage of up to 24 h (Event Grid's limit) is recovered the
  same way.

## 4 · Cost

Actual cost of `rg-idc-check`, Azure Cost Management, 20.11–01.12.2026
(`python -I scripts/cost_report.py 2026-11-20 2026-12-01 --rg rg-idc-check --files 41`):

| Service | Meter | Cost (EUR) |
|---|---|---:|
| Storage | General Block Blob v2 Hierarchical Namespace | 0.001555 |
| Azure Cosmos DB | serverless | 0.000218 |
| Storage | Azure Data Lake Storage Gen2 Hierarchical Namespace | 0.000101 |
| Functions | Flex Consumption | 0 |
| Event Grid | Event Grid | 0 |
| Log Analytics | Log Analytics | 0 |
| Azure App Service, Bandwidth, Cosmos DB data transfer | | 0 |
| **Total** | | **0.001874** |

- **Per file:** €0.001874 / 41 runs ≈ **€0.000046**, storage of the test files included.
- **Cosmos DB:** €0.000218 at €0.278 per million RU ≈ 780 RU for the whole test, about 19 RU per run
  including the reads of the check script and Power BI.
- **Functions** and **Event Grid** stay inside the monthly free grants (100,000 GB-s + 250,000 runs;
  100,000 operations). One run uses about 1 GB-s (0.5 s × 2 GB), so about 100,000 files a month are free.
- **Logs:** 2.4 MB ingested (traces 2.0 MB, metrics 0.27 MB, performance counters 0.10 MB, requests
  0.05 MB) of the 5 GB free per month.
- **Budget:** €0.00 of €10 spent in December so far (01.12.2026).

### Estimate vs actual

List prices from the Azure Retail Prices API (EUR, `germanywestcentral`, 01.12.2026). Estimate basis:
up to 1,000 uploads and at most 1 GB stored until 13.01.2027.

| Service | Tier | Price | Estimate | Actual so far |
|---|---|---|---:|---:|
| Functions | Flex Consumption, on demand | free 100k GB-s + 250k runs / month | €0 | €0 |
| Event Grid | Standard | free 100k operations / month | €0 | €0 |
| Cosmos DB | serverless | €0.278 / 1M RU · €0.228 / GB-month | ≈ €0.01 | €0.0002 |
| ADLS Gen2 | Hot, LRS | €0.0179 / GB-month · €0.064 / 10k writes | ≈ €0.10 | €0.0017 |
| Log Analytics | pay-as-you-go | free 5 GB / month | €0 | €0 |
| Power BI | Free | — | €0 | €0 |
| **Total** | | | **≈ €0.11** | **€0.0019** |

### What the alternatives would cost

| Choice | Ours | Alternative | Alternative per month |
|---|---|---|---:|
| Cosmos DB capacity | serverless | provisioned 400 RU/s (4 × €0.0073 per hour) | ≈ €21 |
| Function instances | on demand, scale to zero | 1 always-ready 2 GB instance ($0.000005 per GB-s, USD list price) | ≈ $26 |

An always-ready instance would remove the 5 s cold start but cost more than twice the monthly budget;
5 s is within the 10 s target, so we keep on-demand instances. Because every service scales to zero,
nothing has to be stopped after a work session.

## Reproduce

```powershell
# catalog read back and compared with the local run (time, quality, robustness)
$env:COSMOS_TOKEN = az account get-access-token --scope https://cosmos.azure.com/.default --query accessToken -o tsv
python -I scripts/cosmos_check.py "https://<cosmos-idc-…>.documents.azure.com:443/" out/local_run/catalog.jsonl out/cloud_run

# cost
$env:ARM_TOKEN = az account get-access-token --query accessToken -o tsv
$env:SUBSCRIPTION_ID = az account show --query id -o tsv
python -I scripts/cost_report.py 2026-11-20 2026-12-31 --rg rg-idc-check --files 41
```

The latency figures in section 1 are from the 28.11 runs. Since the R8 test, `cosmos_check.py` reports a
maximum latency of 413 s: that is the poster's record from the forced-failure test.

Forced-failure test (R8), with the names from the deployment outputs:

```powershell
az functionapp config appsettings set -g rg-idc-check -n <func-idc-…> --settings COSMOS_CONTAINER=media-r8-missing
az storage blob upload --account-name <stidc…> -c raw -n afise/sintel__poster.jpg -f testdata/raw/afise/sintel__poster.jpg --overwrite --auth-mode login
# wait about 2.5 minutes, then restore; the record appears at the next retry
az functionapp config appsettings set -g rg-idc-check -n <func-idc-…> --settings COSMOS_CONTAINER=media
```

Failures and log volume (Log Analytics workspace of the resource group, KQL):

```kusto
AppRequests | summarize runs = count(), failed = countif(Success == false) by bin(TimeGenerated, 1d)
Usage | summarize MB = sum(Quantity) by DataType
```

## Still to do before 13.01.2027

- December cost (a full month running idle, plus the demo) with `scripts/cost_report.py`.
- Optional: a load test with a few hundred files to measure scaling and cost per file under load.
