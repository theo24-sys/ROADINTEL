# HDX Kenya Road Accidents database: source investigation

**Status:** The public workbook format was inspected. ROADINTEL stages only annual counts of accepted workbook rows; it does not treat them as crash counts or retain the source workbook.

## Catalog and access

| Item | Verified detail |
|---|---|
| Dataset | [Kenya Road Accidents database on HDX](https://data.humdata.org/dataset/kenya-road-accidents-database) |
| HDX dataset identifier | `8288bf4a-1ec3-454d-a201-3b7e4c623063` |
| Source attribution in HDX metadata | National Transport and Safety Authority (NTSA) |
| License in HDX metadata | CC BY; verify the current record and applicable terms before redistribution |
| Catalog status | Archived |
| Period reported in catalog metadata | 2016-04-01 to 2016-06-30 |
| Resource | [kenya-accidents-database.xlsx](https://data.humdata.org/dataset/8288bf4a-1ec3-454d-a201-3b7e4c623063/resource/bcd9ef77-cf9f-4dc0-b3f8-75ad238fb433/download/kenya-accidents-database.xlsx) |
| Verified format | XLSX workbook |

The public HDX record exposes a downloadable resource and marks the dataset open under CC BY. This is separate from the pending, request-based World Bank Microdata Library dataset. A public license label does not remove privacy concerns in the workbook.

## Inspected workbook schema and coverage

The workbook contains two worksheets:

| Worksheet | Data rows | Parsed date range | Headers |
|---|---:|---|---|
| `2016` | 378 | 2016-04-01 to 2016-06-25 | `TIME 24 HOURS`, `BASE/SUB BASE`, `COUNTY`, `ROAD`, `PLACE`, `BRIEF ACCIDENT DETAILS`, `GENDER`, `AGE`, `CAUSE CODE`, `VICTIM`, `NO.`, `Date DD/MM/YYYY` |
| `2017` | 740 | 2017-02-22 to 2017-11-06 | `TIME 24 HOURS`, `BASE/SUB BASE`, `COUNTY`, `ROAD`, `PLACE`, `MV INVOLVED`, `BRIEF ACCIDENT DETAILS`, `NAME OF VICTIM`, `GENDER`, `AGE`, `CAUSE CODE`, `VICTIM`, `NO.`, `Date DD/MM/YYYY` |

This conflicts with the catalog period, which ends in June 2016. The workbook therefore must not be described as a clean 2016-Q2-only extract. The workbook has no latitude/longitude columns and no column is documented as a stable source-record identifier. No codebook was found for `CAUSE CODE`, `VICTIM`, or `NO.`; ROADINTEL does not infer their meanings, severity, or whether a row represents a whole crash or a person involved in one. In particular, the undocumented `NO.` column is not treated as an identifier.

The 2016 and 2017 sheets do not use exactly the same columns. The adapter maps only the verified `COUNTY` and `Date DD/MM/YYYY` headers, and then emits counts by year. It does not create timestamps, coordinates, crash IDs, or severity values.

The inspected resource was 123,875 bytes with SHA-256 `de6b75a3fbc69a460cb427182f44ed750da6df0077ec476148ba9741aeb990ae`. A live run of the adapter accepted 1,115 of 1,118 nonblank source rows and rejected 3 rows during required-field/date validation. The accepted annual row counts were 376 for 2016 and 739 for 2017. These are counts of source rows, not crashes or casualties.

## Privacy and processing decision

The workbook contains a `NAME OF VICTIM` column and free-text `BRIEF ACCIDENT DETAILS`; it also includes event-level time, location, and demographic columns. ROADINTEL therefore:

- does not copy the source workbook to its raw-output directory;
- records the source file's SHA-256 and provenance in the run manifest;
- writes only annual counts of accepted source rows, not row-level records;
- excludes names, narrative, time, place, road, demographics, victim categories, and undefined codes from staged output; and
- records invalid rows by worksheet, row number, and validation reason only, never by raw cell contents.

The result is a source-coverage profile, **not** a count of crashes, fatalities, or victims. Annual aggregation is not sufficient for crash hotspot analysis. Keep the downloaded workbook private and out of Git; check the current HDX license and applicable privacy rules before any separate redistribution or reuse.

Run the local adapter:

```powershell
.\.venv\Scripts\python.exe -m roadintel.cli hdx-kenya-accidents path\to\kenya-accidents-database.xlsx
```

If the file acquisition time is known, it can be included as an ISO-8601 timestamp with timezone using `--acquired-at-utc`. Otherwise, the manifest leaves acquisition time null and records the local ingestion time separately.

## Other supplied sources reviewed

- [Citizen Digital: black spots identified by NTSA](https://citizen.digital/article/over-270-black-spots-identified-as-ntsa-explains-rising-road-deaths-n391479) and [Sharebarabara: reported road deaths and KNBS figures](https://sharebarabara.co.ke/news/kenya-s-road-deaths-near-4-000-in-nine-months-as-ntsa-calls-for-national-disaster-declaration-9s55p) are secondary reporting. Their quantitative claims are not loaded as data.
- The official [KNBS 2026 Economic Survey page](https://www.knbs.or.ke/reports/2026-economic-survey/) links the report and chapter workbooks, including Transportation and Storage. The specific road-safety table and its reuse terms have not been independently verified here.
- The official [KNBS 2026 Statistical Abstract page](https://www.knbs.or.ke/reports/2026-statistical-abstract/) provides a PDF, but the PDF could not be inspected in this environment. No numeric claim from the articles is represented as verified KNBS data.

Use the official KNBS publication tables as the primary reference before incorporating any figures. News reports are context only.
