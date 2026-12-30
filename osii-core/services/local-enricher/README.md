# Local statistics and keywords enricher

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Count four words in one note, then change the sentence and try again.

Choose **Document statistics and frequent keywords** to get **one row per
input document**, with file ID, filename, character count, word count and
a list of frequent words. It reads saved text, not source bytes. No model
or dictionary download is required.

[The counter](../../osii/processors/text.py) lowercases text and matches
ASCII letter-led tokens at least three characters long, including digits,
underscores and hyphens. It excludes common words from the keyword ranking
but includes them in the word count. The list defaults to 20 terms.

**Try it:** for `Cloud cloud and rain.`, expect four words and the list
`cloud, rain`. For **counts across documents**, multiword phrases or names,
choose a [Core enrichment](../../osii/enrichment/README.md) instead.

Processor API v1 service `local.stats-keywords`. Run `make dev` and
open <http://localhost:8094/docs>. `POST /v1/enrich` returns the standard OSII
table artifact format, so core can commit it and the dashboard can render it
without processor-specific frontend code.
