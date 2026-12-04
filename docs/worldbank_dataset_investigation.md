# World Bank Kenya Road Traffic Crashes: investigation

**Status:** The user reports that the licensed-file request is approved and confirmed that the approved scope covers ROADINTEL code and aggregated portfolio outputs. Source files are locally available. This report does not grant access or redistribution rights.

## Verified catalog metadata

| Item | Catalog value |
|---|---|
| Title | Road Traffic Crashes 2012-2023, derived from crowdsourced reports from Ma3Route |
| Catalog record | [World Bank Microdata Library, record 6249](https://microdata.worldbank.org/index.php/catalog/6249) |
| Reference ID | `KEN_2012-2023_RTC_v01_M` |
| Dataset DOI | [10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61) |
| Producer / primary investigator | Sveta Milusheva / World Bank |
| Country | Kenya |
| Geographic coverage | Primarily Nairobi, Kenya |
| Unit of analysis | Road traffic crashes |
| Collection period | 2012-08-01 to 2023-07-12 |
| Data origin | Crowdsourced Ma3Route reports, geolocated for road-traffic analysis |

These are catalog descriptions, not evidence that the records are complete or representative of all crashes in Kenya.

The supplied PDF documents the source as tweets/reports submitted to Ma3Route and published through `@Ma3Route`. Tweets were queried using the Twitter API; querying stopped after Twitter rebranded to X. Locations were geocoded from text references to landmarks and roads, then reports within 500 metres and four hours were clustered into individual crash records.

The PDF distinguishes the source variants:

- **Manual coding:** crashes manually coded and geolocated from July 2017 through July 2018 (`manualcode`).
- **Algorithm coding:** crashes automatically coded and geolocated from August 2012 through July 2023 (`algorithmcode`). The documentation warns that the algorithm can misclassify whether a tweet reports a crash and can geolocate it incorrectly; consult the cited paper for accuracy.

## Supplied files and verified schema

The user supplied two CSVs:

- `ma3route_crashes_manualcode.csv`
- `ma3route_crashes_algorithmcode.csv`

Both have the same header:

```text
crash_id,crash_datetime,crash_date,latitude,longitude,n_crash_reports,contains_fatality_words,contains_pedestrian_words,contains_matatu_words,contains_motorcycle_words
```

Aggregate-only local profiling found ISO-like `crash_datetime` values and `YYYY-MM-DD` `crash_date` values. The observed years are 2017-2018 in the `manualcode` file and 2012-2023 in the `algorithmcode` file. This is coverage observed in these files, not proof of completeness or catalog coverage. Each file is handled independently; the adapter does not compare or link their identifiers.

| Source column | Safe handling | Unresolved semantics |
|---|---|---|
| `crash_id` | Documented as a unique crash ID; check non-empty values and duplicates in memory; never write identifiers | The file documentation does not specify ID-generation or cross-file identity rules |
| `crash_datetime` | Date/time of the first tweet reporting the crash; parse and compare its calendar date to `crash_date` without timezone conversion | Timezone and whether timestamp denotes the underlying event time or first report time beyond the stated proxy |
| `crash_date` | Date of the first tweet reporting the crash; parse and use only for annual source-row coverage | It is a report-derived date, not necessarily independently verified event time |
| `latitude`, `longitude` | Documented crash location, geocoded from tweet text; validate finite values within numeric latitude/longitude ranges; never write coordinates | Coordinate reference system and accuracy are not specified; algorithm locations may be erroneous |
| `n_crash_reports` | Documented as number of tweets reporting the clustered crash; not transformed | Reports were grouped using a 500 m / 4 hour rule; does not establish independent witness or incident accuracy |
| `contains_fatality_words` | 1/0 for whether a tweet contains `dead`, `died`, `body`, `killed`, or `fatal`; not a verified fatality/severity label | The documentation notes keyword presence, not a confirmed outcome |
| `contains_pedestrian_words` | 1/0 for whether a tweet contains `pedestrian`; not a verified road-user classification | Tweet text may not establish participant involvement |
| `contains_matatu_words` | 1/0 for whether a tweet contains `matatu`; not a verified vehicle classification | The flag records keyword presence |
| `contains_motorcycle_words` | 1/0 for whether a tweet contains `boda`, `motorcycle`, or `motor cycle`; not a verified vehicle classification | The flag records keyword presence |

The PDF provides the variable meanings above. It does not specify timestamp timezone or coordinate reference system. The adapter avoids timezone conversion, geographic joins, and interpretations beyond documented meanings.

## Access and licensing

The user-provided request-status page shows **Approved**. The user confirmed that the approved research scope includes ROADINTEL code and aggregate portfolio outputs. The Microdata Library agreement still controls actual use: data is not to be redistributed, should only produce aggregate information, must not be used to investigate or identify people or organizations, and must not be linked to other datasets where that could identify people or organizations. Any broader use or output outside the approved application requires prior written consent.

The adapter follows a conservative boundary: no raw-file copies, row-level staging, database loader, row-level rejection file, or joins with OSM, weather, indicators, or external data. It writes annual source-row counts and aggregate validation counts only. Those counts are not verified crash, victim, fatality, or unique-incident totals. Do not commit the licensed CSV files. The project MIT license applies only to ROADINTEL code.

## Integration and citation

The catalog requests citation of both the dataset and related paper:

1. Milusheva, S. (2024). *Road Traffic Crashes 2012-2023* [Dataset]. World Bank, Development Data Group. [https://doi.org/10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61)
2. Milusheva, S., Marty, R., Bedoya, G., Williams, S., Resor, E., et al. (2021). “Applying machine learning and geolocation techniques to social media data (Twitter) to develop a resource for urban planning.” *PLOS ONE*, 16(2), e0244317. [https://doi.org/10.1371/journal.pone.0244317](https://doi.org/10.1371/journal.pone.0244317)

ROADINTEL's command `worldbank-kenya-crash-coverage` creates one aggregate coverage run per source file. It does not map records to the canonical event schema or enable hotspot analysis. The local portfolio dashboard displays only the separate annual source-row coverage, not event-level data. The source's crowdsourced origin and documented algorithm errors must be considered in any future study; revisit event-level analysis only if the applicable terms explicitly permit it and completeness, coverage, exposure, and evaluation are established.

## Sources

- [World Bank Microdata Library catalog record 6249](https://microdata.worldbank.org/index.php/catalog/6249)
- [World Bank Microdata Library terms of use](https://microdata.worldbank.org/terms-of-use)
- [Dataset DOI](https://doi.org/10.48529/ZJMW-PJ61)
- [Related PLOS ONE paper](https://doi.org/10.1371/journal.pone.0244317)
