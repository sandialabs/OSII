# OSII documentation

OSII turns documents and datasets into a library you can browse, search,
enrich, and ask questions about. Originals stay unchanged, and results retain
links to their evidence.

<div class="om-intro" markdown="1">
<div markdown="1">

**Interactive guide · Proposed architecture**

## Which lesson appears at both agencies?

Follow three field reports from a highlighted passage to a cited brief.
Select a report to see which findings it supports.

[Explore the five operations →](concepts/five-operations.md){ .md-button .md-button--primary }

</div>
<div class="om-intro-art" aria-hidden="true">
<svg viewBox="0 0 218 176" fill="none" stroke-linejoin="round" stroke-linecap="round">
  <g stroke="#318253" stroke-width="1.6">
    <rect x="28" y="10" width="110" height="128" rx="7" fill="#d0efda" transform="rotate(-10 83 74)"/>
    <rect x="37" y="12" width="110" height="128" rx="7" fill="#e4f6ea" transform="rotate(-4 92 76)"/>
    <rect x="47" y="17" width="110" height="128" rx="7" fill="#fff"/>
    <path d="M60 35h39" stroke-width="4"/>
    <path d="M60 49h76M60 57h60M60 81h63M60 89h40M60 106h19M60 114h16" stroke="#80b396"/>
    <path d="M59 68h77" stroke="#a9e7b7" stroke-width="10" stroke-linecap="butt"/>
    <path d="M60 68h70"/>
  </g>
  <path d="M142 68h38v20m-5-5 5 5 5-5" stroke="#bf611f" stroke-width="2"/>
  <g stroke="#7853bc" stroke-width="1.5">
    <rect x="86" y="95" width="122" height="72" fill="#fff" rx="6"/>
    <path d="M86 110v-9q0-6 6-6h110q6 0 6 6v9Z" fill="#e9defb"/>
    <path d="M86 129h122M86 148h122M119 110v57M159 110v57" stroke="#cab9ed"/>
    <path d="M96 120h12m20 0h20m20 0h29M96 139h12m20 0h20m20 0h17M96 157h12m20 0h12m20 0h37" stroke-width="2.2"/>
  </g>
</svg>
</div>
</div>

## How OSII works today

<div class="osii-map" role="group" aria-label="How OSII uses a document today">
  <div class="om-flow">
    <div class="om-node om-data"><strong>Original file</strong> Field report B</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-action"><strong>Extraction</strong> Read the source</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-data"><strong>Document evidence</strong> Text and page numbers</div>
  </div>
  <div class="om-split" aria-hidden="true"><span class="om-arrow"></span> <span class="om-arrow"></span> <span class="om-arrow"></span></div>
  <div class="om-options">
    <div>
      <div class="om-node om-action"><strong>Enrichment</strong> Identify organizations</div>
      <div class="om-arrow" aria-hidden="true"></div>
      <div class="om-node om-product"><strong>Entity list</strong> City Transit <span class="om-path">Saved artifacts</span></div>
    </div>
    <div>
      <div class="om-node om-action"><strong>Synthesis</strong> Explain the evidence</div>
      <div class="om-arrow" aria-hidden="true"></div>
      <div class="om-node om-product"><strong>Cited summary</strong> Carry spare batteries [B, p. 2]. <span class="om-path">Read summaries</span></div>
    </div>
    <div>
      <div class="om-node om-action"><strong>Embedding</strong> Encode passages as vectors</div>
      <div class="om-arrow" aria-hidden="true"></div>
      <div class="om-node om-infra"><strong>Vector index</strong> Rebuildable from text <span class="om-path">Search by meaning</span></div>
    </div>
  </div>
</div>

Choose any of the three paths after extraction. You can read the text and
search by keyword without running any of them.

Explore [how OSII works today](concepts/architecture.md) or
[trace three field reports through five operations](concepts/five-operations.md).

Use [Analysis](reference/processor-api/analysis.md) to compare saved evidence and count recurring values.

## Get started

1. [Start OSII](operations/runbook-development.md).
2. Under **Add & Process**, open **Intake & Setup**. Check the current library
   and its root folder. Choose **Change library** for a different folder or drive.
3. In **Simple**, choose **Review library files** or **Choose files or folder**.
   Connect one model for **Chat & writing** or **AI-powered search**, or clear
   **Use models** to read text without a model. Choose **Process**.
4. Follow progress in **Queue**. Use **Services** to check a reader or model.
5. Browse **Files**, search the library, or group documents in **Collections**.

Use the [single-file tutorial](tutorials/single-file.md) for a small CLI example.
The [Python notebooks](tutorials/python-demonstrations.md) are a separate optional
download.

## Find a guide

| You want to… | Read… |
| --- | --- |
| Understand the data and component boundaries | [Architecture](concepts/architecture.md) |
| Configure chat, embeddings, or reranking | [Model endpoints](operations/model-endpoints.md) |
| Inspect extraction versions and OCR | [Extraction versions](reference/extraction-versions.md) |
| Generate a cited wiki | [Wiki tutorial](tutorials/llm-wiki.md) |
| Add a processor | [Extend OSII](extending/index.md) |
| Add a dashboard workflow | [Frontend extensions](extending/frontend-tools.md) |
| Inspect library rows and related records | [Data Viewer and SQL explorer](reference/database-query.md) |
| Call Core from another application | [REST API](reference/api/index.md) |
| Contribute a change | [Contributor guide](contributing/developer-guide.md) |

For large folders or network shares, use the [inventory guide](operations/large-volumes.md)
and [shared-drive setup](operations/shared-drives.md). Keep runtime databases on local disk.
