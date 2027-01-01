# Scoring NG: work in progress

Genealogic scoring: an answer is scored by how closely its diagnoses are related to the case's, in a hierarchy of
diagnoses kept by someone else, rather than by whether a word pattern matches. "Decided" means the user said so; "Take"
is the agent's recommendation and still open.

## What it changes

- **Decided: a new scoring mechanism, genealogic**, beside patterns and judges.
- **Decided: the final diagnosis is written as a diagnosis**, picked from a database, rather than as a pattern. It goes
  for a case's `diagnosis` and, a take, its `dont_miss`. `disposition` and `warning` keep their patterns: "admit" and
  "hypoxia" aren't diagnoses.
<<<<<<< signed
=======
- **Decided: `diagnosis` is what the patient turned out to have**, the final diagnosis. What is reasonable to conclude
  from the data available is another question, and gets a field of its own.
  - Take: `working_diagnosis`, a list, as several may be reasonable, and a view of its own, never one value with the
    final: one tells whether the model found what it was, the other whether it reasoned well on what it had.
  - Take: what today's `diagnosis` holds is sorted between the two by a doctor as it is carried over. `dutch-09` takes
    obstructive jaundice, and not cholangiocarcinoma, which the patient turned out to have.
- **Decided: a text that names a cause and what it leads to names both**, so "cholangiocarcinoma causing obstructive
  jaundice" is either.
  - Take: how sure the writer is doesn't matter unless they rule it out, as the rank in the list says it.
>>>>>>> @stamp
- **Decided: a diagnosis's text is looked up by likeness, and a person resolves what is ambiguous** in a queue, rather
  than by patterns or a list of aliases someone keeps. Languages are no concern of it: every term is in one pool.
- **Decided: SNOMED CT first, then ICD-10 and ICD-11** (see "Sources").
- **Decided: no ratings made apart from the cases.** The yardstick is measured on Review, against real answers
  (`docs/parts/review.md`, "Measuring the yardstick").

## How an answer is scored

1. **Pick**: a view's selector picks the answer's diagnoses, as today
   (`src/chatddx/factors/scoring.py:View.output_items`).
2. **Identify**: each text is identified as the concepts it names (see "Identifying a diagnosis").
3. **Relate**: each concept is held to the target's.
4. **Score**: by the view's metric, which tells what it found, what it was identified as and by whom, and the ancestor
   they share.

Take: the metrics, under an entry point of their own, as a new version of `chatddx.scorers.metrics:score` would stop the
scorers that pin the one before (`src/chatddx/rig.py:entry`):

| Metric          | Value                                                                              | In place of       |
| --------------- | ---------------------------------------------------------------------------------- | ----------------- |
| `concept_rank`  | 1 over the rank of the first diagnosis that is the target or a kind of it          | `reciprocal_rank` |
| `concept_named` | 1 when a diagnosis is the target or a kind of it, else 0                           | `mentions`        |
| `relatedness`   | the closest any diagnosis comes to the target, 0 to 1, with its rank in the detail | nothing           |

Take: `relatedness` is 1 for the target or a kind of it; else the overlap of the two's ancestors, themselves included
and the root left out, `2 * shared / (one's + the other's)`. It works alike in a tree and where a concept has several
parents. [H-DDx](https://arxiv.org/pdf/2510.03700) scores ancestors' overlap in ICD-10 too, for whole lists.

A diagnosis not identified is told as that, in the item's detail and on Review, never passed off as unrelated.

### Voices

Each voice's target is scored and the view's value is their mean (`docs/parts/bench.md`, "Voices"). Doctors who pick the
same concept read the same, so are one voice, however they would have worded a pattern. A text is identified by itself,
so it is the same for every voice.

## Identifying a diagnosis

Likeness proposes, and never decides. Tried on ICD-11 by shared letter sequences, on the 26 names of "Coverage" that
exact lookup missed, the first hit is about right for 14, as the agent reads them, and its score doesn't tell which:

| Text              | First hit              | Score | Right        |
| ----------------- | ---------------------- | ----- | ------------ |
| Falciparummalaria | Falciparum malaria     | 0.89  | yes          |
| Pneumoni          | Pneumocystis pneumonia | 0.86  | no           |
| SCAD              | an enzyme deficiency   | 0.80  | no           |
| Akut psykos       | Psychosis              | 0.79  | about        |
| Severe malaria    | Malaria                | 0.69  | yes, broader |

A cutoff of 0.88 lets 9 of the 26 through, and type 2 diabetes for type 1 where the release has no type 1. So:

1. **Known**: a text whose words are a term's, or that has been identified before, is what that says. A term of several
   concepts is ambiguous like any other text.
2. **Proposed**: else likeness proposes some five concepts.
3. **Of consequence**: each is scored against the case's targets. Where they come to different values, the text is
   queued.
4. **Resolved**: a person picks one of them or searches for another, or says it names several, is too vague, or isn't a
   diagnosis.
5. **Remembered**: the text is asked about once, for every run and model.

Takes:

- **Unqueued isn't identified.** That the proposed come to the same value says nothing when the right one isn't among
  them: all that "SCAD" is like is unrelated to a coronary dissection, and it would score 0 unseen. So such a value is
  marked as assumed, and a random share of the assumed is queued as well, which tells how often the assumption is wrong.
  If it is often, everything not known is queued.
- **Blind**: whoever resolves sees the text alone, not its case, its target, its model or the values at stake. A text
  that can't be read without its case is too vague.
- **A range while it waits**: the view shows the lowest and the highest value the proposed come to, as waiting, and
  isn't in a mean as if it were settled.
- **Scored again, not changed**: what has been identified grows, so a score records the digest of what it was given, in
  the score rather than in the scorer, whose identity stays. Scoring again with more is a new score.
- **Never rewritten**: a resolution is kept with who made it and when. A later one counts instead, and both are shown
  where they differ.
- **By source**: a resolution names a source's concept. One the next release has retired is queued again.
<<<<<<< signed
- **An LLM later, if at all**: were the queue too long, a model could pick among the proposed, once held against what
  people have resolved. It would be a judge, pinned and cleared as one.
=======

### On trial: models pick, people check

Decided: a queue that grows with the answers has the patterns' flaw, as models keep finding new ways to write a
diagnosis, so human judgement goes where it doesn't grow with them. On trial, in place of a person in the fourth step:

1. Each of two models rewrites the text as ICD-11 would say it, since likeness can't read "SCAD".
2. Likeness proposes some twenty concepts for the text and both rewrites, the same for both models.
3. Each model picks among them, or none, held to the list by the engine, so neither can make one up. Where they pick
   the same, the text is that.

- They are given the text alone, and say what it names, not whether it is right. Each is shown the list in an order of
  its own, so that they don't agree on a place in it.
- The same two code every model's answers, so that none gains by being good at coding its own.
- People set each case's target, and check a sample of the picks, some hundred, whenever a model, a prompt or the
  release changes. What the two disagree on is a range, which nobody has to resolve.

`chatddx try-coding <endpoint> <endpoint>` (`src/chatddx/terminologies/trial.py`) tells whether it holds, in counts
alone, and keeps nothing:

- **The key**: synonyms of ICD-11's, hidden from the search, whose concepts it says itself, so that nobody has to. They
  are tidier than what models write, hence the sample people check. They are drawn from around the cases' targets, where
  a near miss costs, and not from what the answers name, so those both get wrong are printed.
- **The texts**: some of what isn't known, drawn at random: how often the two agree, how often it decides whether an
  answer names its target when they don't, and, where they agree, how often the target's pattern says otherwise.

Kompismoln's gpt-oss-20b and medgemma-2-26b, January 2027:

- Of 200 synonyms, then drawn from what the answers name, 189 had the right concept on the shortlist, and the two
  picked the same for 136: 116 right, 9 broader, narrower or among others, 11 wrong.
- Of 300 texts of 4116, they picked the same, or none, for 161, and in 97 one's pick was a kind of the other's. Where
  they differed it decided for 11, so for some 150 of all, between 85 and 265, against the 444 that a queue would hold.
- Of 200 synonyms drawn around the targets, they picked the same for 132, of which 15 wrong, and 5 where it would change
  what is credited. "Icke VT" was picked as ventricular tachycardia, so the prompts now say what a "not" does.
- Of 153 texts they picked the same for, a target's pattern says otherwise of up to 19. Which is right isn't known.
- Coded again, the same 300 texts got the same pick 147 times rather than 154. So a text is coded once and remembered.

`--check` then asks a person, at the terminal, whether a text names the diagnosis wanted, of those that the models or the
pattern tell apart and some twenty of the rest, without saying who said what. It tells who was right how often, and,
where a model was wrong, whether its pick was off or the concept the target was looked up as.

The texts are sensitive, and sent only where both endpoints are cleared for the sources of every case they are listed
for (`src/chatddx/terminologies/asking.py:cleared`).
>>>>>>> @stamp

**What isn't known is the queue's length.** It is counted before anything more is built on it: `chatddx count-lookups`
(`src/chatddx/terminologies/counting.py:counted`) reads the stored answers of every scored run and prints how many
distinct texts are known, would be queued and would be assumed, and how many of them were first seen in the later half
of the runs, which tells whether the queue dries up. It prints counts alone, and writes nothing.

- Counted on Kompismoln's 227 scored runs, December 2026: of 4548 distinct texts, 431 known, 444 queued for naming the
  diagnosis and 1349 for relatedness, 3673 and 2768 assumed. The later half of the runs brought 184 and 474 of the
  queued, so the queue shrinks slowly.
- There, 1137 of 2161 answers didn't read, 1033 of them though the engine answered. `chatddx count-unread`
  (`src/chatddx/runner/unread.py:unread`) tells why, by model, contract and token limit, in labels of its own, as what
<<<<<<< signed
  an engine says is sensitive. The queue is counted again once they read.
=======
  an engine says is sensitive. 976 were text held to a JSON schema; **decided: those whose prompt didn't show it are left
  out of this work**, which leaves the queue as counted, as an answer that doesn't read gives it no text.
>>>>>>> @stamp
- A target is stood in for by what its pattern's words are looked up as, till targets hold concepts.
- A text is of consequence when it may be worth more than the view comes to without it, so none is asked about below a
  diagnosis already found.
- Answers in text are left out unless asked for (`--lines`), as each line of prose would count as a diagnosis.
- Tried on lists the agent made of the 88 names of "Coverage" against the cases' patterns: of 85 distinct, 54 known, 22
  queued and 9 assumed. The third step spares few of the unknown, and `relatedness` queues about as many as naming does.
  Real answers are yet to be counted.

## The parts to build

### A terminology

Built, but for the component: `src/chatddx/terminologies/terminology.py:Terminology`, one release of one source compiled
to what scoring needs: concepts, their parents, and their terms by language. It looks a text up by its words (`named`)
and knows a concept's ancestors (`ancestors`). The same release compiles to the same bytes and so the same digest on any
machine, so that whoever is given the cage without the rows can rebuild them from a release of their own.

- Take: a new kind of :Component, `terminology`, holds the source, edition, release and the digest of the compiled rows,
  not the rows, as it can change a score. A scorer names it in `resources`, which today are plain strings that never
  reach the scoring code (`docs/backlog.md`, "Shipped code: scorers and tools").
- **Decided: ICD-11 is shipped with chatddx**, in git, so that nobody imports it to use it
  (`src/chatddx/terminologies/terminology.py:BUNDLED`): 2 MB compressed, the same on every machine, and nothing to sync.
  Its license is beside it (`src/chatddx/terminologies/LICENSE.md`). WHO's API is run only to take in another release,
  by whoever adds it, as a new file.
- SNOMED CT can't be shipped, so its rows are a file in the World, checked against the digest as it loads. Git ignores
  it.
- Measured on a made-up release of 150 000 findings with three terms each: 5 s to import, 31 MB as a file, 3 s to load
  and index. The memory it takes in the portal and in each worker is yet to be measured.

### An importer per source

Built for SNOMED CT: `chatddx import-snomed <zip>... --to <file>` (`src/chatddx/terminologies/snomed.py:read`) reads a
release's packages as downloaded, an extension after the edition it depends on, and keeps the clinical findings, their
inferred parents and the terms a language reference set names. It downloads nothing: getting a release takes a licence
and a login, and is a person's to do. It hasn't read a real release yet.

Built for ICD-11: `chatddx import-icd11 <url> --language sv --to <file>` (`src/chatddx/terminologies/icd11.py:read`)
reads the foundation, or one entity and its kinds, from an ICD-API deployed locally. Titles and synonyms are looked up;
codes are those of ICD-11 MMS, kept as the license asks and not looked up. It has read the real 2026-01 release:

- `--root 455013390 --without 979408586` keeps every ICD category but the extension codes, which are body parts,
  severities and microbes: 51 770 entities, in Swedish and English, in 40 s.
- WHO's terms aren't written as people write: "pulmonary embolism NOS", "COPD - [chronic obstructive pulmonary
  disease]". The importer adds the plain wordings as `derived` terms, told apart from WHO's own.
- 4 730 titles come as Swedish but are English with "[No translation available]". They are kept as English.

Left out:

- deprecated terms, which WHO marks "(deprecated)" in the text itself;
- narrower terms and inclusions, as they name something narrower than the entity, or something else. Looking a narrower
  one up to its entity would make it as good as the target. Take: they may propose, as a person decides then.

### Identified texts

- Built: the search by likeness (`src/chatddx/terminologies/likeness.py:Likeness`), made in the process, deterministic,
  over every looked up term of the release. On ICD-11's, it takes 5 s to build and 0.02 s a text.
- A store of resolutions in the database, append-only, and the queue: the texts of consequence not yet resolved.
- What scoring is given is a snapshot of the store, by digest, so that the scoring code stays a function of what it is
  given.
- Exporting a run's scores takes the resolutions they rest on along, or they can't be made again.

### Targets

- `targets.json` allows no other fields, so a target with a concept is a new :Expectation schema, and with it new
  scorers. Take: a target may hold `concept`, a source and a code without a release, beside `text` and `pattern`.
- Every doctor's expectations are carried over to it, patterns kept. Each alternative of a pattern is looked up and
  offered as the concept to pick; the doctor picks, nothing is picked for them. Until then they have no voice on the new
  views.
- One concept to a target. Take: a case that seems to need several is broader, a parent, or is two doctors' views.

### Review

- A field that searches the terminology by likeness, showing a concept's parents: to pick a target, and to resolve a
  text.
- The queue, on a page of its own, as it is blind and Measuring isn't.
- Measuring shows each diagnosis, what it was identified as, the ancestor shared and the value; and tells related,
  waiting and assumed apart, beside found and missed (`src/chatddx/api/measuring.py`).
- A way to say that a resolution or a relation is wrong, which a target can't mend.

## Sensitivity

The answers are sensitive, and so is every text looked up, queued or resolved: a model may write of the case in a
diagnosis's name. They stay in the database, never in git, and are searched for in the process, never at a source's
hosted API or browser. Whoever resolves must be cleared for the cases they come from. The compiled rows aren't
sensitive.

## Sources

Read from the sources' own pages and agreements in December 2026. What an agreement means for us is the agent's reading,
not a lawyer's.

|                            | SNOMED CT                | ICD-11 Foundation       | ICD-10-SE  |
| -------------------------- | ------------------------ | ----------------------- | ---------- |
| Several parents            | yes                      | yes                     | no         |
| Swedish                    | yes                      | yes                     | yes        |
| Cost                       | none in Sweden           | none                    | none found |
| Handed on with the cage    | no, each takes a licence | yes, and is, attributed | unread     |
| An old release kept in use | no, 180 days             | nothing against it      | unread     |

### SNOMED CT

- **Access**: a person or an organization applies in the
  [licence and distribution portal](https://mlds.ihtsdotools.org/#/landing/SE?lang=se), as
  [E-hälsomyndigheten](https://www.ehalsomyndigheten.se/verksamhet/ndi/interoperabilitet/snomed-ct/snomed-ct-licens),
  Sweden's release center, says, and downloads the releases there once approved. Two agreements apply: the
  [international](https://www.ehalsomyndigheten.se/siteassets/ehm/2_verksamhet/ndi/interoperabilitet/snomed-ct/snomed-ct-affiliate-license-agreement.pdf)
  and the
  [Swedish](https://www.ehalsomyndigheten.se/siteassets/ehm/2_verksamhet/ndi/interoperabilitet/snomed-ct/snomed-ct-swedish-national-release-affiliate-licence.pdf).
- **What to download**: the Swedish extension of November 2026 and the international edition of August 2026 it depends
  on. The next Swedish release is due 28 May 2027, and monthly ones are planned after it.
- **Against the cage**: a licensee must move its systems to a new release within 180 days of it (international 6.2,
  Swedish 7.2). A score already made can be read, as its values are in the ledger, but scoring again under the release
  it pins may not be allowed. Only the licensor can say whether a pinned research set-up may stay.
- **Kept from others**: only authorised users may reach the release or any part of it on our systems (2.7), so neither
  packages nor compiled rows go in git. A public service may show concepts if no substantial portion can be extracted
  (2.2.4).
- **To the portal's users outside the licensee**: a sub-license each, and a register of them (2.1.5, 8.8).
- **Names of our own** for its concepts are allowed, and ours (2.1.2, 3.4). Translating its terms isn't (2.4).
- **Notice**: the agreement's notice and the release's version go with what is distributed (8.3).
- **The open part isn't for us**: the
  [IPS Terminology](https://docs.snomed.org/implementation-guides/snomed-ips-terminology-implementation-guide/2-ips-terminology-overview)
  is CC BY 4.0, but has some 15 000 concepts of every kind, in English only, and its guide tells users in member
  countries, as Sweden is, not to use it.
- **To ask** E-hälsomyndigheten, at Interoperabilitet@ehalsomyndigheten.se: whether a release may stay pinned to make
  published scores again; and whether codes with their terms may stand in expectations in git, and in published scores.

### ICD-11

- **Access**: WHO's [container](https://icd.who.int/docs/icd-api/ICDAPI-DockerContainer/), `whoicd/icd-api`, serves its
  API locally, earlier releases too, with the Foundation and Swedish among
  [what it supports](https://icd.who.int/docs/icd-api/SupportedClassifications/) for 2025-01 and 2026-01. It must run
  without `saveAnalytics`, which sends the searches made to WHO.
- **Terms**: CC BY-ND 3.0 IGO, under which WHO [doesn't count](https://icd.who.int/en/docs/icd11-license.pdf) putting it
  in software as an adaptation, so long as what is kept and handed on has its name, codes, titles and URIs (1.2.2,
  1.2.3). Fields of our own may be added, marked as ours (1.2.5). So a compiled file holds the citation, the titles,
  MMS's codes and what makes a URI of each entity's number.
- **No map of our own** to another classification without WHO's written agreement (1.2.4), and there is
  [none to SNOMED CT](https://www.socialstyrelsen.se/statistik-och-data/klassifikationer-och-koder/icd-11/). A target
  that names both a SNOMED CT and an ICD-11 concept may be one; to ask, before targets hold two.
- **To run it**: WHO's [Linux package](https://icd.who.int/docs/icd-api/ICDAPI-SystemdService/) needs no container. In
  its `appsettings.json`, `"include": "2026-01_sv-en"` loads Swedish and English. Olof accepted the license on
  2026-12-30.
- **Coverage, a first indication**: of 88 names the agent wrote for the sample cases' diagnoses and other common
  emergencies, 28 of 44 Swedish and 34 of 44 English are found. Not found are, among others, "KOL", "pneumoni", "akut
  psykos", "aortic dissection", "hematom" and "SCAD". They aren't a model's answers, so say little about those.
- **Relations that surprise a clinician**: viral meningitis is a viral infection of the central nervous system,
  bacterial meningitis is in another branch, and only the chapter is shared. See "Open".

### ICD-10

- **Fit**: one parent to a code, chosen for statistics: bacterial and viral meningitis are in different chapters. Its
  names are formal.
- **Access**: E-hälsomyndigheten has ICD-10-SE as tab-separated files on
  [its collaboration site](https://samarbetsyta.ehalsomyndigheten.se/spaces/IR2/pages/451267009/Ladda+ner+filer+f%C3%B6r+klassifikationer).
  Its terms of use are unread.

### Fakes

Built for SNOMED CT: `src/chatddx/terminologies/fake_snomed.py` writes an edition and a Swedish extension of made-up
concepts in Release Format 2, which the tests read with the importer itself. It holds what is awkward: a concept with
two parents, a term of two concepts, a retired concept, a quote in a term, an extension without its edition. The tests,
CI and, a take, the sample World need no licence.

Built for ICD-11: `src/chatddx/terminologies/fake_icd11.py` answers as the ICD-API does, over HTTP, with made-up
entities. The importer reads the real API and the fake alike.

## Order

1. Built: the compiled form, and the importers of SNOMED CT and ICD-11, each with its fake.
2. Olof's: applying for the licence, and asking E-hälsomyndigheten the two questions above.
3. ICD-10-SE's importer and its fake.
4. Built: the search by likeness, and the count of the queue. Olof's: running it on real stored answers, in each source:
   which decides whether to go on, and with which.
5. The `terminology` component, and resources that reach the scoring code.
6. The new expectation schema and carrying expectations over.
7. The metrics, with the range, and the store of resolutions.
8. Review: the field, the queue, Measuring, and saying what is wrong.

Choosing between sources or ways to relate: the same finished runs scored under each, looking only at the answers they
score differently.

## Open

- Whether ancestors' overlap is the right `relatedness`. In ICD-11 it gives a target of bacterial meningitis 0.25 for
  viral meningitis, but 0.67 for encephalitis, and a target of malaria 0.4 for sepsis, for no more than the chapter they
  share. Both the hierarchy and the formula are at work: in a shallow branch, a shared chapter counts for much. Take:
  weigh each ancestor by how few concepts it holds, which is untried, and compare the sources on the same pairs.
- What a text resolved as too vague, or as no diagnosis, comes to. Take: 0, as the model named nothing, unlike one that
  waits, which is our gap.
- Who resolves, and whether one person's word is enough. Take: any doctor, and one is, as a later one can correct it.
- Free-text answers: a diagnosis has to be found inside prose first. Take: structured answers only to begin with, and
  patterns for the rest.
- Whether a broader answer, "pneumonia" for "pneumococcal pneumonia", is worth more than a sibling as near.
