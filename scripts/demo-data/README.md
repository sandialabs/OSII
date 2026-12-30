# Try one OSII tool at a time

## Run one processor without starting OSII

From the repository root, try either command in Terminal or PowerShell:

```sh
uv run --package osii python osii-core/services/local-extractor/demo.py
uv run --package osii python osii-core/services/local-enricher/demo.py
```

The [reader](../../osii-core/services/local-extractor/demo.py) prints the
NIST PDF’s embedded properties and a line from each page. The
[word counter](../../osii-core/services/local-enricher/demo.py) reads a
single sentence. Look for **21 characters, 4 words, keywords cloud and rain**.
Change the sentence and run it again.

Next, open a processor folder and follow the command at the top of its
README. Try [OCR with word boxes](../../osii-core/services/local-tesseract/README.md),
[combining CSVs](../../osii-processor-modules/tabular-dataset-processors/README.md)
or [comparing the two wikis](../../osii-processor-modules/llm-wiki-enrichers/README.md).

The first run may download Python dependencies. The demos themselves need no
dashboard, library or model. Model examples use labeled sample replies by
default. Only use `--live` where documented and after checking which input
will go to your configured model.

## A separate demo library in the dashboard

1. Create a new folder outside your normal document tree. Copy
   **nist-cloud-computing.pdf** and **purcell.pdf** from this folder into it.
   For optional datasets, run the following from the repository root,
   replacing the destination with that new folder. Use a fresh destination:
   the importer can replace sample files of the same name.

   ```sh
   uv run --no-project --python 3.12 --with "scikit-learn>=1.5,<2" python scripts/import_example_data.py --destination "PATH_TO_DEMO_FOLDER"
   ```

2. Start OSII with `make dev` (Windows: `.\scripts\osii.ps1 dev`).
   Open **Libraries → Add library**, choose the demo folder, then **Add and open**.
   Check the current library before processing. The shortcut `make demo`
   or `.\scripts\osii.ps1 demo` instead copies samples into your configured
   source; it does **not** isolate them. It installs NIST, Iris and Wine, not Purcell.
3. In **Intake & Setup**, start with just the NIST PDF, clear **Use models**
   and process it. Follow **Queue**. Then pick one experiment below.

| Try | Look for |
| --- | --- |
| Files → saved NIST text, then Search for `on-demand self-service` | A passage from the definition. Open its source. |
| OCR Workbench → Purcell → full-page Tesseract | Text and boxes over a scan. Requires native Tesseract. |
| Toolbox → Noun/adjective phrase keywords on NIST | Repeated phrases, not an AI summary. |
| [Iris CSV walkthrough](../../osii-processor-modules/tabular-dataset-processors/README.md#try-one-method-at-a-time) | 50 rows per CSV, 150 across three files. |
| [Suggest metadata](../../osii-core/services/model-provider-bridge/README.md) on NIST | With an approved chat model, compare authors, agency and date with the cover. |

Open the previous library again in **Libraries** when done. See the
[Workbench tool guide](../../osii-dashboard/README.md#toolbox-guide)
for more experiments.

## Standard text-layer sample

`nist-cloud-computing.pdf` is the unmodified seven-page publication:

Peter Mell and Timothy Grance (2011), *The NIST Definition of Cloud Computing*,
NIST Special Publication 800-145, National Institute of Standards and Technology.
[DOI](https://doi.org/10.6028/NIST.SP.800-145) ·
[Original PDF](https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-145.pdf)

Republished courtesy of the National Institute of Standards and Technology.
See [NIST's technical-series publication reuse terms](https://www.nist.gov/open/license).
The publication itself states on printed page 1 that it is not subject to
copyright and requests attribution. This is a test fixture, not current security
or deployment guidance.

- SHA-256: `7b0c1a9fdfc67218b8ba2098f448c100c27070db91736b3c87fed63bfa21d418`
- Size: 85,781 bytes; seven pages, all with extractable text.
- Setup sample tests use physical PDF page 6 (printed page 2), which contains
  the cloud-computing definition and its characteristics. It has substantial
  text for both text-layer extraction and rendered-image OCR tests.
- `make demo-data` copies the full PDF into `example-documents` without a download.

## OCR sample

`purcell.pdf` remains available as the existing scanned/image-only example.
Use it for OCR testing, not as evidence that a text-layer-only reader is working.
It is no longer the default Setup or demo-data PDF. Existing imported copies
are not deleted or modified.
