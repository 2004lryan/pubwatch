# pubwatch

Follow the researchers you care about (a prospective advisor, collaborators, the people whose work
you build on) and get one digest of what they published since you last looked: Markdown for
reading, RSS for a feed reader, JSON for scripts. Data comes from [OpenAlex](https://openalex.org),
the open catalogue of scholarly works, so there is no scraping and no account.

```
$ pubwatch check
# New papers from people I follow

2 new work(s).

## Yoshua Bengio

- [When AI Becomes an Agent](https://doi.org/10.3389/frym.2026.1834411) — 2026-12-14 · Frontiers for Young Minds — Yoshua Bengio, Or Raphael — [PDF](https://www.frontiersin.org/articles/10.3389/frym.2026.1834411/pdf)
- [Reward Optimization Favors Undetected Violations and Motivated Reasoning](https://doi.org/10.48550/arxiv.2612.04113) — 2026-12-02 · arXiv · preprint — Yoshua Bengio, Tony Metger, Kevin L. Baum — [PDF](https://arxiv.org/pdf/2612.04113)
```

A one-line count (`pubwatch: N work(s) in the window, M listed`) goes to stderr.

## Why

Google Scholar alerts only come by e-mail, one author at a time, and have no API; scraping Scholar
breaks and gets blocked. pubwatch asks OpenAlex for each person's recent works, merges a preprint
with its published version, links the open-access PDF when there is one, and remembers what it
has already shown you.

## Install

```sh
pipx install pubwatch      # or: pip install pubwatch
```

Python 3.10 or newer; no other dependencies (plus `tomli` on 3.10).

## Set up

Find each person's OpenAlex author id:

```
$ pubwatch find "Geoffrey Hinton"
A5108093963  Geoffrey E. Hinton  works=496  orcid=-
    University of Toronto; Gradient (United States); Vector Institute; Gradient Institute
    topics: Neural Networks and Applications, Bayesian Modeling and Causal Inference, Advanced Neural Network Applications
A5162439905  Geoffrey E. Hinton  works=2  orcid=-
    -
    topics: Advanced Neural Network Applications, Neural Networks and Applications, Memory and Neural Mechanisms
A5153609875  Geoffrey Hinton  works=7  orcid=-
    University of Toronto
    topics: Neural Networks and Applications, Domain Adaptation and Few-Shot Learning, Machine Learning and Data Classification
```

Four more candidates follow, then a snippet for the config:

```
Add to pubwatch.toml (merge ids that belong to the same person):

[[person]]
name = "Geoffrey E. Hinton"
openalex = ["A5108093963"]
```

OpenAlex often splits one person across several ids; when the institution and topics match, keep all of
them. List each person in `pubwatch.toml` (see [examples/pubwatch.toml](https://github.com/2004lryan/pubwatch/blob/main/examples/pubwatch.toml)):

```toml
[settings]
title = "New papers from people I follow"
lookback_days = 120

[[person]]
name = "Yoshua Bengio"
openalex = ["A5086198262"]      # several ids when OpenAlex split one person

[[person]]
name = "Someone else"
orcid = "0000-0000-0000-0000"   # an ORCID works too
```

## Use

```sh
pubwatch check                         # new works since the last run, as Markdown
pubwatch check --format rss -o feed.xml
pubwatch check --format json
pubwatch check --all                   # everything in the look-back window, seen or not
pubwatch check --dry-run               # do not remember what was shown
```

What has been shown is kept in `pubwatch.state.json` next to the config (`--state` to move it,
`--state none` to keep nothing). A paper counts as seen once any of its versions was shown: the
state keeps OpenAlex ids and normalised titles, so a preprint you saw months ago does not come back
when its journal version appears under the same title.

### Run it weekly on GitHub

[examples/weekly-feed.yml](https://github.com/2004lryan/pubwatch/blob/main/examples/weekly-feed.yml) is a workflow that refreshes `feed.xml` and
`NEW.md` every Thursday and commits them with the state file. Subscribe to the raw URL of
`feed.xml` in any feed reader, or publish it with GitHub Pages.

## How it works

- For each person, works with a publication date inside the look-back window are fetched with the
  OpenAlex filter `author.id` (or `author.orcid`), newest first. OpenAlex's "first indexed" date
  needs a paid key, so new items are detected with the state file rather than by indexing date.
- A journal or conference version absorbs its preprint when both carry the same normalised title,
  records with the same DOI are merged, and a paper by two people you follow appears once under
  both names. Short generic titles ("Editorial", "Correction") are never merged by title.
- Requests are spaced to stay under OpenAlex's 10 per second and retried with back-off on 429, 500,
  502, 503 and 504. Set `OPENALEX_API_KEY` (or `api_key` in `[settings]`) if you have a key.

## Limits

- Coverage and author disambiguation are OpenAlex's. Check the ids `find` returns: common names
  have several candidates, and one person is sometimes split across ids (list them all).
- A paper whose title changed between preprint and publication shows up twice; two different
  papers with the same title (20 characters or longer) are reported once.
- In a feed rebuilt with `--all`, a paper keeps its entry (its guid is the earliest version's id)
  when the journal version appears, as long as the preprint is still inside the look-back window.

## Development

```sh
python -m pip install -e ".[test]"
python -m pytest
```

Tests answer OpenAlex requests from fixtures, so they run offline.

## License

MIT
