#!/usr/bin/env bats

bats_require_minimum_version 1.5.0

setup() {
  REMOTE="$BATS_TEST_DIRNAME/../remote.sh"
  cd "$BATS_TEST_TMPDIR"
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

  mkdir bin
  cat >bin/ssh <<'STUB'
#!/usr/bin/env bash
reach=()
while [[ $1 != chatddx ]]; do
  reach+=("$1")
  shift
done
printf '%s\n' "${reach[*]}"
eval "printf '<%s>' $*"
STUB
  chmod +x bin/ssh
  export PATH="$BATS_TEST_TMPDIR/bin:$PATH"

  git init -q repo
  cd repo
  cp "$BATS_TEST_DIRNAME/../../settings.toml" .
  printf '\n[remote.test]\nhere = ["root@here", "-p", "2222"]\n' >>settings.toml
}

@test "the app's host is reached as settings.toml says, the arguments as given" {
  run "$REMOTE" test.here export-data alice --json --from "a file's name" '$HOME'
  [ "$status" -eq 0 ]
  [ "${lines[0]}" = "root@here -p 2222" ]
  [ "${lines[1]}" = "<chatddx><export-data><alice><--json><--from><a file's name><\$HOME>" ]
}

@test "-t asks ssh for a terminal" {
  run "$REMOTE" -t test.here repl alice
  [ "$status" -eq 0 ]
  [ "${lines[0]}" = "-t root@here -p 2222" ]
  [ "${lines[1]}" = "<chatddx><repl><alice>" ]
}

@test "each of Kompismoln's apps is named" {
  run "$REMOTE" chatddx --help
  [ "${lines[0]}" = "root@helsinki" ]
  run "$REMOTE" chatddx-dev --help
  [ "${lines[0]}" = "root@stationary" ]
}

@test "an app settings.toml doesn't name is refused" {
  run "$REMOTE" elsewhere person add bob
  [ "$status" -eq 1 ]
  [ "$output" = "error: settings.toml's [remote] names no app 'elsewhere'" ]
  run "$REMOTE"
  [ "$status" -eq 1 ]
  [ "$output" = "error: usage: ./dev/remote.sh [-t] <app> [chatddx argument]..." ]
}
