# Find patterns without a model

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Compare keywords, repeated phrases and possible names in two notes.

These [registered tools](registry.py) run inside Core. Start with saved
text for one file, folder, collection or library. The tools use the preferred
text, so a corrected transcription can change the result after a rerun.

| Toolbox name | What you get | What can go wrong |
| --- | --- | --- |
| [Keyword frequencies](stats_keywords.py) | Table of terms and occurrence counts across the selection. Common words are filtered; the default is 20 terms. | Repetition in one long document can dominate. |
| [Noun/adjective phrase keywords](linguistic_examples.py) | Up to 20 ranked phrases by default. English spelling rules approximate base forms and group consecutive likely nouns/adjectives into 2–4 word phrases. Each row shows mentions and distinct documents. | These are simple rules, not a trained grammar model. Repeated headers can win. |
| [Named entity candidates](linguistic_examples.py) | List of possible names, organizations and acronyms, with mention counts and source examples. The default limit is 50. | Capitalization is a clue. Two people can share a name; a heading can look like a person. |
| [Compare fields](../processors/README.md#compare-fields) | Counts, groups and distinct values from a saved **table**, not raw text. | Counting mentions is different from counting sources. |

**Try it:** read two short notes. Put “solar panel” twice in one and once
in the other. Compare the single words with the phrase: three mentions but
two documents. Add “River Lab” to each and inspect the entity candidates.
Open a source example to decide whether the name is meaningful.

For a row of statistics **per file**, use the separate
[statistics service](../../services/local-enricher/README.md). For a cited
article, the [wiki processors](../../../osii-processor-modules/llm-wiki-enrichers/README.md)
need a chat model. The old `llm_wiki.py` import only delegates to a service.
