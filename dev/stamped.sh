# shellcheck shell=bash
# Usage: . dev/stamped.sh, from the repository's root, then stamped [guessed]: prints the commit stamps are made
# against: $STAMPED, or else what refs/stamped/<branch> holds, as ./dev/operator.sh stamp sets it, and fails, saying
# why, if HEAD isn't on it. Without refs/stamped/<branch>, given guessed, it falls back to where HEAD left main, and
# fails, saying why, if there is none either. Outside a git checkout it prints nothing.
# Policy: the guess errs on stamping again: main is stamped, as ./dev/operator.sh merge squashes onto it, and where HEAD
# left it comes before anything stamped on the branch, so that what was stamped since is stamped again, not left out.
# Policy: a refs/stamped/<branch> HEAD isn't on, as after an amend or a rebase, is refused rather than guessed past,
# lest everything resolved since main be stamped again.
stamped() {
  local branch ref main
  if [[ -n ${STAMPED:-} ]]; then
    echo "$STAMPED"
    return
  fi
  git rev-parse --git-dir >/dev/null 2>&1 || return 0
  if branch="$(git symbolic-ref --quiet --short HEAD)" &&
    ref="$(git rev-parse --verify --quiet "refs/stamped/$branch^{commit}")"; then
    if git merge-base --is-ancestor "$ref" HEAD; then
      echo "$ref"
      return
    fi
    echo "refs/stamped/$branch holds $(git log -1 --format='%h %s' "$ref"), which HEAD isn't on, as after an amend or" \
      "a rebase: point it at the commit stamped (git update-ref refs/stamped/$branch <commit>, then git push --force" \
      "origin refs/stamped/$branch), or run with STAMPED=<commit>" >&2
    return 1
  fi
  [[ -n ${1:-} ]] || return 0
  for main in "origin/${MAIN:-main}" "${MAIN:-main}"; do
    git merge-base HEAD "$main" 2>/dev/null && return
  done
  echo "no commit to stamp against: no refs/stamped/${branch:-<branch>}, nor a main HEAD shares history with" >&2
  return 1
}
