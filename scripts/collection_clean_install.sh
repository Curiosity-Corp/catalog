#!/bin/sh
# Install the built collection on a clean controller and run its role
# (catalog#6, docs/collection-artifact.md).
#
#   scripts/collection_clean_install.sh ARTIFACT [DEPENDENCIES_DIR]
#
# Runs ONLY in the collection-install CI job: "localhost" is that job's
# throwaway container. The controller is clean: a new, empty directory outside
# the checkout is the only collection path (no ~/.ansible, no site-packages
# collections), there is no roles path and no ansible.cfg, and nothing of the
# checkout is used but the artifact. Dependencies are the tarballs in
# DEPENDENCIES_DIR (default .ci-collections-user: requirements.yml as a user
# resolves it today, fetched by the galaxy-collections job); nothing reaches
# Galaxy (--offline).
#
# Steps, each logged to collection-install/NN-name.log with a summary in
# collection-install/report.md:
#   1. install the dependencies, then the artifact, with --offline;
#   2. the installed collection is the artifact's version and every installed
#      file matches its manifest (collection verify --offline);
#   3. ansible-doc lists every role of the collection;
#   4. --syntax-check and --list-tasks of a playbook that uses every role by
#      its fully qualified name, and --syntax-check of the collection's own
#      curiosity.workstation.site playbook;
#   5. run the role: developer_workstation's validate-config entry point, by
#      its fully qualified name, with every example variables file the
#      collection ships. It reads variables and changes nothing.
set -eu

if [ "${CI:-}" != "true" ] || [ "${CI_JOB_NAME:-}" != "collection-install" ]; then
  echo "refusing to run outside the collection-install CI job: it runs the role against localhost" >&2
  exit 2
fi
if [ "$#" -lt 1 ] || [ ! -f "$1" ]; then
  echo "usage: $0 ARTIFACT [DEPENDENCIES_DIR]" >&2
  exit 2
fi

root="$(pwd)"
artifact="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
deps="$(cd "${2:-.ci-collections-user}" && pwd)"
[ -f "$deps/requirements.yml" ] || {
  echo "no $deps/requirements.yml from the galaxy-collections job; this job never fetches from Galaxy itself" >&2
  exit 1
}
out="$root/collection-install"
rm -rf "$out"
mkdir -p "$out"
controller="$(mktemp -d)"
trap 'rm -rf "$controller"' EXIT INT TERM
mkdir -p "$controller/collections" "$controller/tmp"

ANSIBLE_COLLECTIONS_PATH="$controller/collections"
ANSIBLE_COLLECTIONS_SCAN_SYS_PATH=false
ANSIBLE_ROLES_PATH="$controller/no-roles"
ANSIBLE_LOCAL_TMP="$controller/tmp"
ANSIBLE_REMOTE_TMP="$controller/tmp"
ANSIBLE_NOCOLOR=1
ANSIBLE_FORCE_COLOR=0
export ANSIBLE_COLLECTIONS_PATH ANSIBLE_COLLECTIONS_SCAN_SYS_PATH ANSIBLE_ROLES_PATH
export ANSIBLE_LOCAL_TMP ANSIBLE_REMOTE_TMP ANSIBLE_NOCOLOR ANSIBLE_FORCE_COLOR
unset ANSIBLE_CONFIG
cd "$controller"

version="$(sed -n 's/^version: *//p' "$root/galaxy.yml")"
installed="$controller/collections/ansible_collections/curiosity/workstation"
count=0
{
  echo "# Clean-controller install of $(basename "$artifact")"
  echo
  echo "| Step | Result |"
  echo "| --- | --- |"
} >"$out/report.md"

# step NAME COMMAND...: run COMMAND, log it, stop the job when it fails.
step() {
  count=$((count + 1))
  name="$1"
  shift
  log="$out/$(printf '%02d' "$count")-$(echo "$name" | tr ' /' '--').log"
  if "$@" >"$log" 2>&1; then
    echo "| $name | ok |" >>"$out/report.md"
    echo "ok   $name"
  else
    echo "| $name | failed, see $(basename "$log") |" >>"$out/report.md"
    echo "FAIL $name:" >&2
    tail -n 40 "$log" >&2
    exit 1
  fi
}

# 1. Install.
step "install dependencies" sh -c 'cd "$1" && ansible-galaxy collection install --offline -r requirements.yml' _ "$deps"
step "install the artifact" ansible-galaxy collection install --offline "$artifact"

# 2. What was installed is the artifact.
step "installed version is $version" sh -c \
  'ansible-galaxy collection list curiosity.workstation | grep -E "^curiosity\.workstation +$1 *$"' _ "$version"
step "installed files match the manifest" ansible-galaxy collection verify --offline "curiosity.workstation:==$version"

# 3. Every role is found by its fully qualified name.
roles="$(ls "$installed/roles")"
[ -n "$roles" ] || {
  echo "the installed collection has no roles" >&2
  exit 1
}
step "ansible-doc lists the roles" sh -c '
  listing="$(ansible-doc -t role -l curiosity.workstation)"
  echo "$listing"
  for role in $1; do
    echo "$listing" | grep -qE "^curiosity\.workstation\.$role(:| |\$)" || { echo "missing: $role"; exit 1; }
  done' _ "$roles"

# 4. Playbooks.
{
  echo "---"
  echo "- name: Every role of the installed collection"
  echo "  hosts: localhost"
  echo "  connection: local"
  echo "  gather_facts: false"
  echo "  roles:"
  for role in $roles; do
    echo "    - curiosity.workstation.$role"
  done
} >every-role.yml
step "syntax of every role" ansible-playbook -i localhost, --syntax-check every-role.yml
step "tasks of every role" ansible-playbook -i localhost, --list-tasks every-role.yml
step "syntax of curiosity.workstation.site" ansible-playbook -i localhost, --syntax-check curiosity.workstation.site

# 5. Run the role from the collection.
cat >validate.yml <<'EOF'
---
- name: Validate the public configuration with the installed role
  hosts: localhost
  connection: local
  gather_facts: false
  tasks:
    - name: Run validate-config.yml of the installed collection
      ansible.builtin.include_role:
        name: curiosity.workstation.developer_workstation
        tasks_from: validate-config
EOF
step "run the role with its defaults" ansible-playbook -i localhost, validate.yml
for file in "$installed"/examples/*.yml; do
  # examples/ also holds playbooks (lists); only mappings are variables files.
  if [ "$(head -c 4096 "$file" | grep -cE '^- (name|hosts|import_playbook):')" -gt 0 ]; then
    continue
  fi
  step "run the role with examples/$(basename "$file")" ansible-playbook -i localhost, validate.yml -e "@$file"
done

echo "collection-install: curiosity.workstation $version installed on a clean controller; $count steps passed"
