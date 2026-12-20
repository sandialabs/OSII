# Genesis data-card field automation in OSII

## Counting method

A **field** here means a unique leaf path; repeated list entries count as one
field path. The latest examples in `data-cards-main/template/latest/examples`
contain:

- **69–77 required/populated leaf paths** in the capability-specific minimal examples.
- **332 leaf paths** in `genesis_datacard_valid_complete.yaml`.
- **342 distinct leaf paths** across all latest examples.

Not all 332/342 fields are required for one card. Many are optional,
capability-dependent, repeated, or mutually exclusive agent variants.

## Initial generator coverage

This implementation emits approximately **40 schema field paths** when all
corresponding OSII inputs are available. List-valued fields may produce many
values while still counting as one path. It targets the minimal discoverability
card and supplements it with dataset scale, interoperability, and provenance.

| Data-card field or group | Automation | OSII source |
|---|---|---|
| `supports_*` capability flags | Deterministic/configured | Generator feature set; unsupported policy capabilities remain `No` |
| `discoverability.datacard.template_version` | Configured | Processor request `config.template_version` |
| Data-card filename, version, language | Deterministic/configured | Scope name, generator version, `config.language` |
| Data-card ID | Deterministic | `ScopeInput.scope_type` + `scope_id` |
| Creation method and dates | Deterministic | Generator identity and UTC generation date |
| Change log | Deterministic | Generator version and UTC generation date |
| Data-card creator software | Deterministic | Processor descriptor name/version |
| Dataset name | Direct | `ScopeInput.metadata.name`, `title`, or `display_name`; fallback `scope_id` |
| Project | Configured | `config.project`, default `OSII` |
| Dataset version | Direct/defaulted | Scope metadata `version`/`dataset_version`; fallback `1.0` |
| Primary identifier | Direct | `ScopeInput.scope_id` |
| Dataset summary | Direct/calculated | Scope `description`/`summary`; fallback document/media summary |
| Keywords | Direct | Scope or document metadata `keywords`, `tags`, `science_domain` |
| Product type | Deterministic | OSII scope represented as `Data` |
| Release status/workflow | Safe default | `Draft` / `In Preparation`; no approval is inferred |
| Authors | Direct, conservative | Document metadata `author`; unstructured names are not split speculatively |
| Current location | Deterministic | `osii://<scope_type>/<scope_id>` |
| Access policy | Safe default | Active OSII deployment; marked restricted pending human policy confirmation |
| Dataset record count/unit | Calculated | Number of `ScopeInput.documents`; unit `documents` |
| Uncompressed bytes | Calculated when complete | Per-document metadata `size_bytes`, `byte_size`, `uncompressed_bytes`, or `file_size` |
| Formats | Calculated | `DocumentInput.media_type`; fallback filename extension |
| Modalities | Calculated | Media-type family: text, image, audio, video, or document |
| Encoding | Calculated | Single format or `mixed` |
| Collection date range | Calculated | Scope creation/update dates and document metadata `date` |
| Source-data name | Direct | `DocumentInput.filename` |
| Source-data identifier | Direct | `DocumentInput.file_id`; fallback filename |
| Source-data relationship | Deterministic | Each member is represented as a source of the generated dataset card |
| Processing steps | Direct/deterministic | OSII bounded-scope ingestion plus recorded processor metadata |
| Generation software environment | Deterministic | Processor API and generator descriptor/version |
| Output checksum | Calculated | SHA-256 of generated YAML, stored in artifact metadata |

## Document/collection inputs consumed

The processor receives only bounded Processor API values supplied by Core:

- `ScopeInput.scope_type`, `scope_id`, and `metadata`
- `ScopeInput.documents[]`
- each document's `file_id`, `filename`, `media_type`, and `metadata`
- nested OSII `document_metadata` fields such as `title`, `author`, `date`,
  `agency`, and `document_type`
- recorded processor/provenance labels when present

It does **not** mount, browse, or modify the OSII library or source files.

## Human-required fields

The generator intentionally does not infer these from text:

- sensitivity, classification, CUI, UCNI, or source markings
- PII/PHI and other privacy declarations
- export-control and foreign-national-access status
- rights release, public-release approval, licenses, and contractual rights
- official publisher, contacts, sponsors, and stewardship commitments
- permitted/prohibited use and access authorization policy
- AI training, inference, and evaluation permissions
- IRB and formal compliance declarations

These require authoritative configured records or human review before the
corresponding capability may be asserted.


## LLM-wiki enrichment input

The generator can consume prior artifacts from the readable or concept/entity
LLM-wiki enrichers when OSII Core or another trusted orchestrator supplies them
under `ScopeInput.metadata.enrichment_artifacts`. Persisted wrappers containing
`data` and bare standard-artifact dictionaries are both accepted. The processor
does not browse the OSII store.

| LLM-wiki artifact | Data-card use | Safety rule |
|---|---|---|
| `wiki_markdown.title` | Dataset name fallback | Reviewed scope name wins |
| `wiki_markdown` `Overview` section | Dataset-summary fallback | Reviewed scope description wins |
| Grounded concept-table names | Keywords | Only the known concept-table schema is accepted |
| `wiki_markdown` `Caveats` section | Dataset limitations | Stored as content-derived metadata |
| Medium/high-confidence organization entities | Research-organization candidates | No ROR ID or official role is invented |
| Wiki citations and source IDs | Source tracking | Original document provenance remains authoritative |

Source priority is: reviewed scope metadata, document metadata, LLM-wiki
suggestions, and finally deterministic fallback values. LLM-wiki artifacts are
never used to infer sensitivity, privacy, export control, release approval,
licensing, access authorization, or AI-use permissions.

## Data-quality refinement rules

- Dataset titles use reviewed scope metadata first, then a single document's
  structured title, then its filename, and only then an LLM-wiki title.
- Organization entities are treated as candidates. Product/system names are
  filtered, and legal-name/alias variants are deduplicated conservatively.
- Wiki caveat bullets are cleaned, deduplicated, and joined as readable
  sentences for the scalar Genesis `limitations` field.
- Core propagates recorded `size_bytes`; `uncompressed_bytes` is emitted only
  when every selected member has a valid recorded size.

## Scope-aware document and collection cards

Core supplies explicit `scope_type`, `scope_id`, member IDs, and member count to
all data-card requests. For collection scopes it also supplies the canonical,
reviewed collection name, description, kind, creation date, and update date.

- Object cards use reviewed document metadata or the source filename and describe
  one member.
- Collection cards use canonical collection metadata and aggregate all current
  members' counts, sizes, formats, dates, wiki concepts, and provenance.
- Wiki prerequisites must match the same scope and exact current membership.
- Explicit scope identity and membership are retained in product provenance;
  they are not added as unsupported fields to the Genesis schema payload.

## LLM-wiki document-title resolution

For a single object card, high-confidence `document`, `manual`, `report`, or
`publication` entities from the Concept/Entity Wiki can supply the dataset name
when reviewed document metadata is absent. Candidates repeated across wiki
batches rank ahead of one-off references; descriptive titles rank ahead of short
identifiers, and revision labels are ignored. The selected name also determines
the generated data-card YAML filename.

Title priority is: reviewed scope/document title, high-confidence wiki document
title for an object, source filename, generated wiki title, then scope ID.
Canonical collection names are never replaced by member-document entities.
