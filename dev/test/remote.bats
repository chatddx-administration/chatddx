#!/usr/bin/env bats

bats_require_minimum_version 1.5.0

setup() {
  REMOTE="$BATS_TEST_DIRNAME/../remote.sh"
  cd "$BATS_TEST_TMPDIR"
  mkdir bin
  for reach in ssh o11n; do
    cat >"bin/$reach" <<'STUB'
#!/usr/bin/env bash
reach=("$(basename "$0")")
while [[ $1 != chatddx ]]; do
  reach+=("$1")
  shift
done
printf '%s\n' "${reach[*]}"
eval "printf '<%s>' $*"
STUB
    chmod +x "bin/$reach"
  done
  export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

@test "chatddx runs as CHATDDX_REMOTE reaches it, the arguments as given" {
  export CHATDDX_REMOTE="ssh root@here -p 2222"
  run "$REMOTE" export-data alice --json --from "a file's name" '$HOME'
  [ "$status" -eq 0 ]
  [ "${lines[0]}" = "ssh root@here -p 2222" ]
  [ "${lines[1]}" = "<chatddx><export-data><alice><--json><--from><a file's name><\$HOME>" ]
}

@test "what reaches a deployment needn't be ssh" {
  export CHATDDX_REMOTE="o11n ssh app-chatddx helsinki"
  run "$REMOTE" export-data alice --json
  [ "$status" -eq 0 ]
  [ "${lines[0]}" = "o11n ssh app-chatddx helsinki" ]
  [ "${lines[1]}" = "<chatddx><export-data><alice><--json>" ]
}

@test "an unset CHATDDX_REMOTE is refused" {
  unset CHATDDX_REMOTE
  run "$REMOTE" person add bob
  [ "$status" -eq 1 ]
  [ "$output" = "error: CHATDDX_REMOTE is unset: set it, as in .env, to what reaches a deployment, as ssh <destination>" ]
}
