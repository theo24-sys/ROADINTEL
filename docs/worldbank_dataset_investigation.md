# World Bank Kenya Road Traffic Crashes: investigation

**Status:** Metadata investigation completed from the publicly visible World Bank catalog. Source-file inspection and source-column mapping are blocked pending licensed access and a verifiable data dictionary.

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
| Collection description | All tweets from `@Ma3Route` from August 2012 to July 2023; the catalog says querying stopped after Twitter rebranded to X |
| Data origin | Crowdsourced Ma3Route reports, geolocated for road traffic crash analysis |

These are the catalog's descriptions, not evidence that the file is a complete or representative record of all crashes in Kenya.

## Source file, format, and schema

The catalog page exposes links for PDF documentation and DDI/XML and JSON **metadata** exports. It does not expose a source data filename or a source-data format in the publicly visible record. Attempts to retrieve the metadata export endpoints in this environment returned HTTP 502 errors, so the variable-level metadata could not be verified. The metadata export formats must not be mistaken for formats of the crash microdata.

The accessible study description says the data contain crash time and location, but it does not provide the exact source column names or a complete variable dictionary in the public page view. The catalog's **Get Microdata** link redirects to a login page stating that users must log in to request access to licensed datasets. No source dataset file was downloaded or redistributed for this investigation.

Accordingly, ROADINTEL does **not** guess source identifiers, field names, severity fields, date encodings, coordinates, or file type. A source-specific adapter that claims to map the actual file cannot yet be implemented safely. Once the licensed file and its official data dictionary are available to the project owner, verify the filename, format, variables, missing-value codes, coordinate reference, timestamp semantics, and identifiers before adding mappings.

## Access and licensing

The visible catalog route indicates that access to the licensed microdata is request-based and requires login. The accessible page did not expose a specific license name, full license text, or permission to redistribute the data. Treat redistribution rights as **unverified**; do not commit, publish, or redistribute the source file unless the catalog's actual terms and any grant of access explicitly allow it.

The project-level MIT license applies only to ROADINTEL code. It does not grant rights to the World Bank or Ma3Route data.

The catalog lists the following citation requirements:

1. Milusheva, S. (2024). *Road Traffic Crashes 2012-2023* [Dataset]. World Bank, Development Data Group. [https://doi.org/10.48529/ZJMW-PJ61](https://doi.org/10.48529/ZJMW-PJ61)
2. Milusheva, S., Marty, R., Bedoya, G., Williams, S., Resor, E., et al. (2021). “Applying machine learning and geolocation techniques to social media data (Twitter) to develop a resource for urban planning.” *PLOS ONE*, 16(2), e0244317. [https://doi.org/10.1371/journal.pone.0244317](https://doi.org/10.1371/journal.pone.0244317)

## Integration decision

- Do not add a World Bank adapter with guessed columns.
- Do not label the existing synthetic fixture as World Bank data.
- The shared CSV pipeline now supports provenance fields and record counts, independently of any source adapter.
- Resume the adapter work when the official source file format, variable names, and applicable access/license terms can be verified.

## Sources

- [World Bank Microdata Library catalog record 6249](https://microdata.worldbank.org/index.php/catalog/6249)
- [World Bank Microdata Library terms of use](https://microdata.worldbank.org/terms-of-use)
- [Dataset DOI](https://doi.org/10.48529/ZJMW-PJ61)
- [Related PLOS ONE paper](https://doi.org/10.1371/journal.pone.0244317)
