# Curation

Loading a data set into the store as the :Archive's, and keeping it in step with its files and its vignettes' sources.
`chatddx sync-archive`, run by each deploy after the migrations, plans a data set's factors, texts and cases with its
World's engines and facts (`src/chatddx/curation/plan.py:plan_factors`, `src/chatddx/curation/plan.py:load_cases`),
writes each stanza as a thread of the archive's, prunes what the archive holds that the data no longer does, and shares
what it holds with each person it is shared with already (`src/chatddx/curation/write.py:sync`);
`chatddx person provision <login>`, run by hand for a new person or again for one there is, shares what the archive
holds with them and gives them the giftbag (`src/chatddx/curation/write.py:provision`); `chatddx repair-data` moves the
archive's families whose vignettes were renamed or changed at their source (`src/chatddx/curation/repair.py:repair`);
`chatddx wipe-data` deletes what a person owns and unshares what they collaborate on
(`src/chatddx/curation/write.py:wipe`); and `chatddx export-data <login>` writes what a person holds of the archive's
cases back into the data set's files (`src/chatddx/curation/export.py:collect`, `src/chatddx/curation/export.py:merge`).
It writes through the store, under the catalog's checks as any writer is.

A case's vignette is sensitive: curation reads it at its source only to fingerprint it, and keeps the fingerprint, not
the text.

## Syncing and provisioning

Built: a sync prunes, deletes and unshares, what the archive holds and the data doesn't: a stanza, a case's family, an
appendix, an expectation. It leaves alone what the data names that it can't write this time: an appendix or an
expectation of a case missing at its source or waiting for repair-data, and a stanza this World can't plan. What comes
back to the data comes back as it was, the thread it pruned restored, its forks' origin with it. A case of appendices
the archive pruned leaves every person's case list, as an appendix they can't see doesn't branch it.

Built: a provision shares what the archive holds, then gives the person a fork of each chunk, tool, skeleton and
expectation they have none of: one they have is kept as it is, one they deleted stays deleted, and, for an expectation,
one of their own of its case keeps theirs. What is new in the archive since is given.

## Exporting

Built: an export writes a person's expectations of the archive's cases into the data set's cases files, for git to keep
and the next sync-archive to load as the archive's, which is how a clinician's change in the portal reaches every person
provisioned after. Expectations and appendices aren't sensitive (`docs/chatddx.md`), and no vignette text is written: a
case is said by its id.

- **What it takes**: each live expectation the person owns under the data's expectation schema whose case is one of the
  data's, as its source has it now, bare or with appendices; and each case with appendices that sends one of the
  person's own, live appendix threads at their heads. A case of a typed vignette, an appendix not at its thread's head,
  or one of someone else's is left out, said by a line.
- **How it merges**: a fork of the archive's is merged onto the data's targets by what it changed since its base, so a
  change the data made since stays; where both changed the same place, the person's value is taken and the line names
  the places. A list of what people wrote, the notes, is merged an author's item at a time, as the portal keeps one item
  an author. An expectation that is no fork, or a fork carried onto another case, is written whole, in place of the
  data's.
- **Appendices** are written to the case's `appendices` under their thread's name, suffixed with the person's login
  where the data gives that name another text, and a case with appendices to its `with`.
- **What it writes**: only the cases it changes, each case's tables written anew together in the data's own layout,
  checked to read back as merged and to load as `load_cases` reads them; `--case` narrows it to some, `--dry-run` writes
  nothing. Each run reads the data as it is, so running it again writes nothing new.
- **Where it runs**: in two halves, as the store and the data set are on different machines: `--json` prints what the
  person holds where the store is, read in one transaction and written nowhere (`collect`), each expectation with its
  fork's base, and `--from` merges what was printed into a git checkout's data set (`merge`), the deployment's World
  being a copy of the repository's (`docs/parts/deploy.md`); `./dev/remote.sh` runs the first half on a deployment from
  the development shell (`docs/parts/dev.md`, "Remote"). What is printed says its format's version, and a merge refuses
  another, so that a deployment's revision and the checkout's needn't be the same. Its diff is then reviewed and merged
  as any change to the data is.
