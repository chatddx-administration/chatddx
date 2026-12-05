# Groups

Planned: People who review and compose together, adding to one pool: a configuration in Compose, or a case in Review,
shows the same runs, plots and standing to each of them, and each adds to it.

Decided: a group is a view rather than an owner. Two people in a group see, while that group's view is picked, the union
of what each of them owns, and what either makes stays their own: nobody acts as the group, and the portal only picks
which view is shown, the person's alone or a group's. Where a group can't be a view alone, it is a light identity: who
its members are. `docs/chatddx.md`'s "what one person sees and does" becomes what one person sees and does, alone or in
a group's view.

Decided: a selector in every page's header offers the person alone and each group they are a member of, and everything
the portal shows has a group's view, Compose's plots first; then Review, the run pages and the Library.

Built: presses of Run take turns per configuration, whoever presses (`src/chatddx/store/queue.py:Queue.starting`), so
two members pressing at once start one gathering.

Take: members written by the commands that write people (see "Administering people"), each member's consent being their
being written in; the view picked per session, as the language is, and named on each request the API serves.

- **Nothing says who is in a group.** A union needs the consent of those it unites, so membership is stored: a group and
  its members in `identity`, nothing in the catalog naming a group, every owner staying a person
  (`src/chatddx/store/migrations/0010-t0-catalog.sql`).
- **The bench is one person's.** `Seen` holds a person (`src/chatddx/bench/seen.py:Seen`) and every "the person's own"
  is `owns(seen.person.id, …)`: the configurations Review runs under and Compose lists
  (`src/chatddx/portal/pages.py:configurations`, `src/chatddx/api/standing.py:configurations`), the runs and so the
  gatherings, standing, the breakdown and its peers (`Seen.runs`, through `Catalog.involving` for one person),
  `preferred`, `choices`, `picked` and taking. In a group's view each is the members' own; who writes stays the person
  (`by`).
- **Only the owner edits a thread** (`src/chatddx/bench/components.py:edit`), and Compose's Save forks a thread that
  isn't the person's (`src/chatddx/bench/composing.py:_related`), so a member saving another's configuration would split
  the pool into two. Take: in a group's view a member versions a member's thread in place, its owner staying who it was.
- **Seeing is owning or being a collaborator** (`src/chatddx/identity/identity.py:sees`), and a member starts runs of
  configurations other members own, which the worker sends through the starter's bench. Take: membership makes a member
  see what the others own, whichever view is picked, so the worker needs no view to send.
- **Several live expectations meet in a view.** The rule is one per person, case and schema
  (`src/chatddx/catalog/threads.py:_check_expectation`, tier 2), so a group's view of a case can hold one per member, to
  choose from, which scoring refuses (`src/chatddx/bench/seen.py:picked`). Take: shown to choose from in Review, as
  several of a person's own are, till the members keep one.
- **Scoring goes by the job's owner.** The worker scores through the owner's bench
  (`src/chatddx/worker/worker.py:Worker`), so against the expectations that person picks alone. The job names the group
  whose view it was queued in, a column of `worker.job` with its tier 2 trigger. A scoring is content-addressed, scorer,
  expectations and judges, so a score by any member is the view's as long as the view picks the same.
- **A run's page is its owner's.** `Seen.run` and `Seen.runs` take only the person's own, halting and pausing are the
  owner's (`worker.control` by owner), and scoring again or running again by another member is a score or a run of their
  own.
- **Typed vignettes come along.** What a member typed as a case, and every response to it, is in the union; clearance
  decides whether a group may hold them (`docs/parts/clearance.md`, "Typed vignettes").
- **Messages say "of yours"** where they mean the view's ("no run %s of yours"), each to be told apart by the scenario
  index (`docs/parts/locale.md`, "The scenario index").
- **A member leaving takes their own along**: a gathering whole by their runs falls behind for the rest, and Run starts
  it again.
- The quota stays a person's (`src/chatddx/store/catalog.py:Catalog.runs_started`), as does the queue's order.
