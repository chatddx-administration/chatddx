<<<<<<< signed
=======
# Groups

Drafted: people who review and compose together, adding to one pool: a configuration in Compose shows the same runs,
plots and standing to each of them, and each adds to it. Review, the run pages and the Library are to follow.

Decided: a group is a view rather than an owner. Two people in a group see, while that group's view is picked, the union
of what each of them owns, and what either makes stays their own: nobody acts as the group, and the portal only picks
which view is shown, the person's alone or a group's. Where a group can't be a view alone, it is a light identity: who
its members are. Decided: a selector in every page's header offers the person alone and each group they are a member
of, and everything the portal shows has a group's view, Compose's plots first.

## Members

A :Group and its members are kept in `identity` (`src/chatddx/store/people.py:People.groups_of`, `members`, `fellows`),
written by `chatddx group add|join|leave` as people are, by whoever holds the database (`docs/backlog.md`, "Administering
people"): a member's consent is their being written in. Nothing in the catalog names a group, and every owner stays a
person.

A person sees what everyone in a group with them owns, whichever view is picked (`src/chatddx/identity/identity.py:sees`,
`src/chatddx/bench/seen.py:Seen.fellows`), so that a page or the worker reaches what a member made.

## The view

`Seen.among` is whose own is taken for the person's: theirs alone, or with a group picked each member's, and `Seen.ours`
tells whether something is. Every page's header offers the person by their name and each group they are a member of,
posting the one picked to `/view` (`src/chatddx/portal/pages.py:choosing_view`), which keeps it a year in the cookie
`src/chatddx/api/people.py:GROUP`; the pages and the API read it alike (`viewing`), a group the person is no longer a
member of being the person alone, and a client with a bearer token is the person alone. The header shows no selector to
a person in no group.

## Compose in a group's view

What Compose reads as the person's is the view's: the configurations it lists (`src/chatddx/portal/pages.py:configurations`), the runs (`Seen.runs`, `Seen.run`), and so the baseline's standing, Run's, How it fared, its peers and
a baseline run's page (`src/chatddx/portal/test/test_groups.py`). A run Run starts is the presser's own, and two members
pressing at once start one gathering (`src/chatddx/store/queue.py:Queue.starting`). A job names the group whose view it
was queued in (`worker.job.group`), and the worker sends and scores it in that view
(`src/chatddx/worker/worker.py:Worker`): a case's expectation is picked among the members' (`src/chatddx/bench/seen.py:choices`). What a run isn't scored by as things are now is held by whose own it is taken among
(`src/chatddx/bench/observed.py:observed`).

Review reads the same configurations and runs, so its gatherings and How the case fares follow the view too, untested.

## In progress

- **Only the owner edits a thread** (`src/chatddx/bench/components.py:edit`), and Compose's Save forks a thread that
  isn't the person's (`src/chatddx/bench/composing.py:_related`), so a member saving another's configuration splits the
  pool into two. Take: in a group's view a member versions a member's thread in place, its owner staying who it was.
- **Several live expectations meet in a view.** The rule is one per person, case and schema
  (`src/chatddx/catalog/threads.py:_check_expectation`, tier 2), so a group's view of a case can hold one per member, to
  choose from, which scoring refuses (`src/chatddx/bench/seen.py:picked`). Members given the archive's by a giftbag hold
  the same, which is one. Take: shown to choose from in Review, as several of a person's own are, till the members keep
  one.
- **A run's page is the view's**: with `Seen.run` taking a member's run, a member halts or resumes another's; pausing
  stays the owner's (`worker.control` by owner), and scoring again or running again is a score or a run of one's own.
- **Typed vignettes come along.** What a member typed as a case, and every response to it, is in the union; clearance
  decides whether a group may hold them (`docs/parts/clearance.md`, "Typed vignettes").
- **Messages say "of yours"** where they mean the view's ("no run %s of yours"), each to be told apart by the scenario
  index (`docs/parts/locale.md`, "The scenario index").
- **A member leaving takes their own along**: a gathering whole by their runs falls behind for the rest, and Run starts
  it again.
- The quota stays a person's (`src/chatddx/store/catalog.py:Catalog.runs_started`), as does the queue's order.
- **The Library and the threads' pages** count and list by owner, the person's own apart (`src/chatddx/portal/shelves.py`),
  not yet the view's.
>>>>>>> @stamp
