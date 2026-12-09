#!/usr/bin/env bash
set -euo pipefail

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

git rev-parse --git-dir >/dev/null 2>&1 || die "not inside a git repository"
cd "$(git rev-parse --show-toplevel)"
# shellcheck source=dev/settings.sh
. "$(dirname "${BASH_SOURCE[0]}")/settings.sh"

terminal=()
if [[ ${1:-} == -t ]]; then
  terminal=(-t)
  shift
fi
[[ $# -ge 1 ]] || die "usage: ./dev/remote.sh [-t] <app> [chatddx argument]..."
app=$1
shift
if ! setting REACH "remote.$app" 2>/dev/null || [[ ${#REACH[@]} -eq 0 ]]; then
  die "settings.toml's [remote] names no app '$app'"
fi

# Dependency: ssh joins the remote command's words with spaces for the host's shell, so each is quoted for it.
exec ssh "${terminal[@]}" "${REACH[@]}" chatddx "${@@Q}"
