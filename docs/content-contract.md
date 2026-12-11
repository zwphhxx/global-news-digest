# ContentItem V1

The reader build projects existing editions and reports to individual article files. It also writes the complete legacy archives. The originals and their media and editorial additions are retained.

| Field | Representation |
| --- | --- |
| `contentId` | Stable site-wide ID. News retains its story ID after `news--`. Company retains its established article or event ID after `company--`. Voice uses its persisted entry ID. |
| `kind` | `news`, `voice` or `company`. |
| `title`, `summary` | Reader-facing editorial text. |
| `importance` | Existing `S`, `A`, `B`, `C` or null if ungraded. |
| `format` | Independent editorial format such as `brief`, `report`, `explainer`, `statement`, `trend` or `discussion`. |
| `sources` | Objects containing `label`, `url` and optional editorial `role`. |
| `media` | Null, or an object with `cover` carrying the original attribution, license, nature and known dimensions. |
| `bodyRef` | Site-relative `articles/<contentId>/item.json`, with a `CONTENT_BODY_V1` object containing `item`, the resolved native `body` and lightweight `edition` metadata. |
| `revision` | Null or revision metadata. Corrections preserve the before and after values, evidence and revision time when recorded. |
| `legacyLocator` | `issueId`, plus either `storyId` or the original one-based `section`. |
| `eventId` | One specific event. Publisher-provided event IDs are scoped to their column. Cross-column matches are reviewed against shared documentary URL, subject, action and date, or supplied as matching structured event evidence. |
| `updateId`, `topicId` | Optional material update identifier and long-running subject identifier. |
| Times | `eventAt`, `sourcePublishedAt`, `collectedAt`, `sitePublishedAt` and `windowEnd` retain their individual meanings. Unknown values are omitted and known dates retain their precision. |

The index `legacy-index.json` resolves `news/<issue>/<story>`, `voice/<issue>/<section>` and `company/<issue>/<section>`. The initial voice mapping is tracked at `content/identity/voice-content-ids.json`. The collector stores each new story's ID and old section number after editorial selection. Legacy deliveries between snapshot and collector cutover can resolve by original position until their rows are pinned. Keep those source positions fixed and append their mappings when switching the collector. Later display order, revisions and cover updates preserve the stored identifiers.

`content/identity/events.json` documents reviewed joins. Different facts, viewpoints and original posts each keep a separate `contentId`. Items with only a common publisher, corporate name, topic or similar title stay separate. The build reports potentially shared sources with unresolved event identity for review.

## Frozen compatibility audit

Baseline `4cee7796a133c8bb40487ca73885adb079d42118` contained 40 baseline news issues, 76 tracked news issues, 16 Voices issues including 53 article sections, and one company issue with four article sections. All 53 Voices sections have source links. The news corpus has no repeated story IDs.

| Historical exception | Reason |
| --- | --- |
| 40 preserved baseline editions | Predate the input contract. All omit the end marker, six omit an early manifest field, some lack modern evidence/feature metadata, and one historical window overlaps another. The complete baseline has a pinned digest. |
| 23 tracked editions | Twenty-two precede consistent end markers, and three of those also predate supporting evidence requirements. The 22:56 issue on 8 December reports one cross-window item without the corresponding story flag. All use individually pinned hashes. |

New frozen issues pass the same strict validator in cloud and Mac submissions, staging, and the production build. Strict rules include a matching end marker, time zone and edition ID, valid counts and IDs, direct source link structure, and evidence with distinct feature sections for S and A. The full archive comparison rejects overlapping windows, reused story IDs and a changed issue reusing the same ID. Legacy exceptions apply to the reviewed bytes in the production archive only. A payload cannot select the historical profile.

## Reader indexes

`home-index.json` uses `HOME_INDEX_V1` with `asOf`, `items` and `topicCounts`. Cards arrive in display order, with additional perspectives on the same event in `related`. Editorial priority and importance determine eligibility. Historical section promotions are pinned to the documented entries in `content/identity/homepage-legacy.json`. A source count alone does not qualify a report. The index has no fixed number of places.

`search-index.json` uses `SEARCH_INDEX_V1` to identify the `news`, `voice` and `company` search shards. Each shard uses `CONTENT_ITEMS_V1`. Item fields include aliases where recorded and a condensed `searchText` with source names, company codes, contextual terms and body text. Results can be scored together while unavailable shards are reported independently.
