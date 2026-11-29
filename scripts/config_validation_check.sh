#!/usr/bin/env bash
# Test the role's public configuration validation (catalog#31,
# docs/configuration.md#validation) with the examples in tests/config_validation/.
#
# Runs ONLY in the config-validation CI job: "localhost" is that job's
# throwaway container. Valid inputs run tasks/validate-config.yml alone, which
# reads variables and changes nothing. Invalid inputs run the whole role in
# check mode, and the run must stop inside the validation tasks: if validation
# let one through, the next task is the root check, which fails on the non-root
# runner, so even a broken validation applies nothing. It never targets a real
# host or inventory.
#
# Checks:
#   1. Every vars file in examples/ and tests/config_validation/valid/, and
#      every hardware profile with every workstation profile, passes.
#   2. Every tests/config_validation/invalid/ file fails, only validation tasks
#      ran, every `# expect:` line appears in the output and no SENTIN marker
#      (a secret value) appears, at -vvv.
#   3. playbooks/preview-vars.yml with tests/config_validation/preview-vars.yml
#      prints every `# expect:` line, changes nothing and, at -vvv, prints no
#      SENTIN marker.
#   4. tests/memory_resilience/play-fixture.yml renders the memory resilience
#      templates and converges the capped browser launcher in a fixture home
#      under $OUT.
#   5. tests/variable_names/play-fixture.yml resolves each renamed variable
#      (new name, then old name, then default) and checks the deprecation
#      warnings (catalog#32).
#   6. tests/capabilities/play-fixture.yml resolves capability selections,
#      each with the capabilities it needs, in dependency order (catalog#26).
# A report of every case goes to $OUT/report.md, with each run's output.
set -euo pipefail

if [ "${CI:-}" != "true" ] || [ "${CI_JOB_NAME:-}" != "config-validation" ]; then
  echo "refusing to run outside the config-validation CI job: it runs the role against localhost" >&2
  exit 2
fi

ROOT="$PWD"
CASES="$ROOT/tests/config_validation"
OUT="${OUT:-$ROOT/config-validation}"
mkdir -p "$OUT/runs"
export ANSIBLE_ROLES_PATH="$ROOT/roles" ANSIBLE_NOCOLOR=1 ANSIBLE_FORCE_COLOR=0
export ANSIBLE_LOCAL_TMP="$OUT/.ansible-local" ANSIBLE_REMOTE_TMP="$OUT/.ansible-remote"

REPORT="$OUT/report.md"
failures=0
{
  echo "# Configuration validation report"
  echo
  echo "| Case | Expected | Result |"
  echo "| --- | --- | --- |"
} > "$REPORT"

record() { # case expected result
  echo "| \`$1\` | $2 | $3 |" >> "$REPORT"
  if [ "$3" != "ok" ]; then
    failures=$((failures + 1))
    echo "FAIL $1: $3" >&2
  else
    echo "ok   $1"
  fi
}

# Tasks a failing run may reach: the role's local-vars loading, which must
# precede validation, the deprecated-name check (read-only, catalog#32) and
# the validation tasks themselves.
allowed_task() {
  case "$1" in
    "Run validate-config.yml" | \
    "Validating arguments against arg spec "* | \
    "Check for local workstation vars file" | "Load local workstation vars" | \
    "Derive workstation_dev_user_home when only workstation_dev_user was locally overridden" | \
    "Report deprecated variable names" | \
    "Load the collection-scoped variable renames" | \
    "Load the role defaults to tell a set new name from its default" | \
    "Find deprecated variable names that are still set" | \
    "Carry a deprecated name's value over to its new name" | \
    "Warn about deprecated variable names" | \
    "Validate the public configuration" | \
    "Load the public variable specification" | \
    "Validate the types and allowed values of the public variables" | \
    "Find list, mapping, URL, checksum and path values of the wrong shape" | \
    "Find option combinations that cannot work" | \
    "Find secret-bearing settings that cannot work, without printing them" | \
    "Stop before any change when the public configuration is invalid") return 0 ;;
    *) return 1 ;;
  esac
}

run_valid() { # name, then extra ansible-playbook arguments
  local name="$1" log
  shift
  log="$OUT/runs/valid-$(echo "$name" | tr '/ =' '---').log"
  if ansible-playbook -i localhost, "$CASES/play-validate.yml" "$@" > "$log" 2>&1; then
    record "$name" "passes" "ok"
  else
    record "$name" "passes" "failed, see runs/$(basename "$log")"
  fi
}

# 1. Valid configurations.
for file in "$ROOT"/examples/*.yml "$CASES"/valid/*.yml; do
  # examples/ also holds playbooks (lists); only mappings are vars files.
  if [ "$(head -c 4096 "$file" | grep -cE '^- (name|hosts|import_playbook):')" -gt 0 ]; then
    continue
  fi
  run_valid "${file#"$ROOT"/}" -e "@$file"
done
mapfile -t workstation_hardware_profiles < <(
  ansible localhost -i localhost, -c local -m ansible.builtin.debug \
    -a "msg={{ workstation_hardware_profiles | list | join(' ') }}" \
    -e "@$ROOT/roles/developer_workstation/defaults/main.yml" 2>/dev/null \
    | sed -n 's/.*"msg": "\(.*\)".*/\1/p' | tr ' ' '\n' | sed '/^$/d'
)
if [ "${#workstation_hardware_profiles[@]}" -lt 2 ]; then
  record "hardware profile list" "read from defaults" "found ${#workstation_hardware_profiles[@]} profiles"
fi
for hardware in "${workstation_hardware_profiles[@]}"; do
  for profile in desktop workspace thin-client byod-kiosk; do
    run_valid "profiles $hardware/$profile" -e "workstation_hardware_profile=$hardware" -e "workstation_profile=$profile"
  done
done

# 2. Invalid configurations.
for file in "$CASES"/invalid/*.yml; do
  name="${file#"$ROOT"/}"
  log="$OUT/runs/invalid-$(basename "$file" .yml).log"
  role="$(sed -n 's/^# role: *//p' "$file" | head -n 1)"
  role="${role:-developer_workstation}"
  if ansible-playbook -i localhost, --check -vvv "$CASES/play-role.yml" \
      -e "config_validation_role=$role" -e "@$file" > "$log" 2>&1; then
    record "$name" "fails in validation" "the role run succeeded"
    continue
  fi
  problems=()
  while IFS= read -r task; do
    task="${task#"$role : "}"
    allowed_task "$task" || problems+=("task ran before validation stopped: $task")
  done < <(sed -n 's/^TASK \[\(.*\)\] \**$/\1/p' "$log")
  grep -q "^localhost *: .*changed=0 " "$log" || problems+=("a task reported a change")
  grep -qE "^fatal: \[localhost\]: FAILED!" "$log" || problems+=("no failed task")
  while IFS= read -r expected; do
    grep -qF -- "$expected" "$log" || problems+=("missing message: $expected")
  done < <(sed -n 's/^# expect: //p' "$file")
  if grep -q "SENTIN" "$log"; then
    problems+=("a secret value (SENTIN marker) appears in the output")
  fi
  if [ "${#problems[@]}" -eq 0 ]; then
    record "$name" "fails in validation" "ok"
  else
    record "$name" "fails in validation" "$(IFS='; '; echo "${problems[*]}"), see runs/$(basename "$log")"
  fi
done

# 3. playbooks/preview-vars.yml (docs/dry-run-and-preview.md, catalog#10)
#    prints the resolved public variables and must not print a secret.
preview_case="$CASES/preview-vars.yml"
preview_log="$OUT/runs/preview-vars.log"
if ansible-playbook -i localhost, -c local -vvv "$ROOT/playbooks/preview-vars.yml" \
    -e "@$preview_case" > "$preview_log" 2>&1; then
  problems=()
  while IFS= read -r expected; do
    grep -qF -- "$expected" "$preview_log" || problems+=("missing output: $expected")
  done < <(sed -n 's/^# expect: //p' "$preview_case")
  grep -q "SENTIN" "$preview_log" && problems+=("a secret value (SENTIN marker) appears in the output")
  grep -q "^localhost *: .*changed=0 " "$preview_log" || problems+=("a task reported a change")
  if [ "${#problems[@]}" -eq 0 ]; then
    record "playbooks/preview-vars.yml" "prints redacted variables" "ok"
  else
    record "playbooks/preview-vars.yml" "prints redacted variables" "$(IFS='; '; echo "${problems[*]}"), see runs/preview-vars.log"
  fi
else
  record "playbooks/preview-vars.yml" "prints redacted variables" "the run failed, see runs/preview-vars.log"
fi

# 4. Memory resilience (catalog#95, docs/memory-resilience.md): the earlyoom,
#    sysctl, zram and launcher templates render as documented, and
#    tasks/browser-memory-cap.yml writes, skips and removes the capped browser
#    launchers of a throwaway fixture home under $OUT. Nothing is started.
memres_log="$OUT/runs/memory-resilience.log"
if ansible-playbook -i localhost, -c local "$ROOT/tests/memory_resilience/play-fixture.yml" \
    -e "memres_out=$OUT/memory-resilience" > "$memres_log" 2>&1; then
  record "tests/memory_resilience/play-fixture.yml" "renders and converges the fixture" "ok"
else
  record "tests/memory_resilience/play-fixture.yml" "renders and converges the fixture" "the run failed, see runs/memory-resilience.log"
fi

# 5. Collection-scoped variable names (catalog#32, docs/variable-names.md): a
#    renamed variable resolves new name, then old name, then default, and the
#    role warns while an old name is set. Nothing is written.
varnames_log="$OUT/runs/variable-names.log"
if ansible-playbook -i localhost, -c local "$ROOT/tests/variable_names/play-fixture.yml" \
    > "$varnames_log" 2>&1; then
  record "tests/variable_names/play-fixture.yml" "resolves renamed variables and warns" "ok"
else
  record "tests/variable_names/play-fixture.yml" "resolves renamed variables and warns" "the run failed, see runs/variable-names.log"
fi

# 6. Capabilities (catalog#26, docs/capabilities.md): a selection resolves to
#    the capabilities it needs, in dependency order, and a thin capability
#    role's selection wins over the host's. Nothing is written.
capabilities_log="$OUT/runs/capabilities.log"
if ansible-playbook -i localhost, -c local "$ROOT/tests/capabilities/play-fixture.yml" \
    > "$capabilities_log" 2>&1; then
  record "tests/capabilities/play-fixture.yml" "resolves capability selections" "ok"
else
  record "tests/capabilities/play-fixture.yml" "resolves capability selections" "the run failed, see runs/capabilities.log"
fi

echo
echo "$failures failing case(s); report: $REPORT"
[ "$failures" -eq 0 ]
