#!/usr/bin/env bash
set -euo pipefail

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

[[ -n ${CHATDDX_REMOTE:-} ]] ||
  die "CHATDDX_REMOTE is unset: set it, as in .env, to what reaches a deployment, as ssh <destination>"
read -ra reach <<<"$CHATDDX_REMOTE"

# Dependency: ssh joins the remote command's words with spaces for the host's shell, so each is quoted for it.
exec "${reach[@]}" chatddx "${@@Q}"
