# Comments in `scoring-ng`

Written by `chatddx-dev index` from the comments in `[parts.scoring-ng]`'s code in `settings.toml`, sorted by file and then by name whatever its case:

````
## `<file>:<the name it is in or right above>`

```
<the comment, as written>
```
````

- A comment in or above no name is under its file alone, and comments on lines one after another are one.
- A stamp pending is a git conflict, from `<<<<<<< signed` to `=======` as last stamped and on to the `>>>>>>>` closing it as written now, till it is stamped.

<<<<<<< signed
## `src/chatddx/terminologies/counting.py:_Targets`
=======
## `src/chatddx/terminologies/asking.py:asking.ask`
>>>>>>> @stamp

```
<<<<<<< signed
# Scope: a stand-in for the concept a target will hold, till it does: what the pattern's
# alternatives are looked up as, or else what the likest of them is most like.
=======
# Policy: an engine's message may quote the text, so only the status is
# told.
```

## `src/chatddx/terminologies/coding.py:_REWRITE`

```
# Policy: whoever codes a text is given the text alone, not its case, its target or the
# model that wrote it, so that it can't be coded to fit.
>>>>>>> @stamp
```

## `src/chatddx/terminologies/counting.py:FIELDS`

```
# Scope: the fields of a case's expectation that name a diagnosis, by the metrics that
# read a list of them: one that reads prose would have its diagnoses found in it first.
<<<<<<< signed
=======
```

## `src/chatddx/terminologies/counting.py:Targets`

```
# Scope: a stand-in for the concept a target will hold, till it does: what the pattern's
# alternatives are looked up as, or else what the likest of them is most like.
>>>>>>> @stamp
```

## `src/chatddx/terminologies/fake_icd11.py:FOUNDATION`

```
# Scope: what is awkward in the real one: an entity with two parents, a term of two
# entities, a deprecated term, one not translated, and an entity without a code.
```

## `src/chatddx/terminologies/fake_icd11.py:served`

```
# Accommodating for: headers and body written apart, the second of which the kernel
# would hold for 40 ms.
```

## `src/chatddx/terminologies/fake_snomed.py:EDITION`

```
# Scope: what is awkward in a real release: a concept with two parents, a term of two
# concepts, a retired concept, one outside the clinical findings, and a quote in a term.
```

## `src/chatddx/terminologies/icd11.py:_code`

```
# Accommodating for: an entity that MMS leaves out, not found there.
```

## `src/chatddx/terminologies/icd11.py:_UNTRANSLATED`

```
# Dependency: how ICD-11 writes its terms. What isn't translated is told to be in the
# language asked for, a term of nothing narrower ends in NOS, and an abbreviation has what
# it stands for in brackets, as in "COPD - [chronic obstructive pulmonary disease]".
```

## `src/chatddx/terminologies/icd11.py:API`

```
# Dependency: version 2 of WHO's ICD-API as deployed locally, which asks for no login
# (https://icd.who.int/docs/icd-api/APIDoc-Version2/).
```

## `src/chatddx/terminologies/icd11.py:derived`

```
# Scope: only a term that starts with the abbreviation, as what comes before it
# belongs to both: "complication of IUD - [intrauterine device]".
```

## `src/chatddx/terminologies/icd11.py:NOTICE`

```
# Dependency: ICD-11's license asks for its name, codes, titles and URIs wherever its
# content is kept, and for fields that aren't WHO's to be told apart (1.2.2 to 1.2.5).
```

## `src/chatddx/terminologies/icd11.py:read`

```
# Accommodating for: a language the API wasn't deployed with, answered in another.
```

## `src/chatddx/terminologies/likeness.py:_DIGITS`

```
# Accommodating for: logarithms that differ in the last digits between machines.
```

## `src/chatddx/terminologies/likeness.py:Likeness.__init__`

```
# Accommodating for: some million words in the terms, of which a twentieth differ.
# A sequence never spans two words, so what two texts share is the sum of what
# their words do, reckoned once for each pair of words.
```

## `src/chatddx/terminologies/likeness.py:Likeness._found`

```
# Policy: a term is found by a word that is like one of the text's, and that not many
# terms have, unless the text has no such word, as "acute infection" may not. Every
# term is then as like the text as it would be were all of them weighed.
```

<<<<<<< signed
=======
## `src/chatddx/terminologies/likeness.py:Likeness.proposed`

```
# Dependency: the terms are in the order of their words, so that those as like
# the text are too.
```

>>>>>>> @stamp
## `src/chatddx/terminologies/snomed.py:_rows`

```
# Dependency: RF2 quotes nothing, so a term may hold a quote that the csv module would
# read as its own.
```

## `src/chatddx/terminologies/snomed.py:_use`

```
# Policy: a term no language reference set names isn't valid in any of them.
```

## `src/chatddx/terminologies/snomed.py:CLINICAL_FINDING`

```
# Dependency: SNOMED CT's Release Format 2, as its Release File Specification has it
# (https://docs.snomed.org/snomed-ct-specifications/snomed-ct-release-file-specification).
```

## `src/chatddx/terminologies/terminology.py:_BRITISH`

```
# Policy: British and American spelling are one, as haemorrhage and tumour are.
```
