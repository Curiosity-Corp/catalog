"""Regression checks for the workstation's no-release-pin update policy."""

import json
import re
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
DEFAULTS = ROLE / "defaults/main.yml"
RENOVATE = ROOT / "renovate.json"


def task_text(*names: str) -> str:
    return "\n".join((ROLE / "tasks" / name).read_text() for name in names)


def main() -> None:
    defaults_text = DEFAULTS.read_text()
    defaults = yaml.safe_load(defaults_text)
    renovate = json.loads(RENOVATE.read_text())
    all_tasks = task_text(*[path.name for path in (ROLE / "tasks").glob("*.yml")])

    # Application releases are discovered at run time. A checked-in *_version
    # default or numeric GitHub release URL would reintroduce the old rollback
    # behavior that put m365-cli and Codex back on stale versions.
    version_defaults = sorted(
        match.group(1)
        for line in defaults_text.splitlines()
        if (match := re.match(r"^([a-z][a-z0-9_]*_version):", line))
    )
    if version_defaults:
        raise SystemExit(
            "Release-version defaults are not allowed: " + ", ".join(version_defaults)
        )

    numeric_release_urls = re.findall(
        r"releases/download/(?:v)?\d+(?:\.\d+)+", all_tasks
    )
    if numeric_release_urls:
        raise SystemExit(
            "Numeric release URLs are not allowed: " + ", ".join(numeric_release_urls)
        )

    if "npm_global_update_policy" in defaults_text:
        raise SystemExit("The obsolete npm compatibility-pin policy is still present")

    # Every API-backed binary installer must be covered by the common latest
    # release discovery task, and every discovered repository must be consumed.
    repositories = defaults.get("workstation_latest_github_repositories", {})
    if not repositories:
        raise SystemExit("workstation_latest_github_repositories must not be empty")

    contracts = defaults.get("workstation_latest_release_contracts", {})
    if set(repositories) != set(contracts):
        raise SystemExit(
            "Every latest release source must have exactly one application contract"
        )
    for name, contract in contracts.items():
        for field in ("installer", "verification", "healthcheck"):
            if not contract.get(field):
                raise SystemExit(f"Application contract {name} is missing {field}")

    additional_contracts = defaults.get("workstation_application_contracts", {})
    for name, contract in additional_contracts.items():
        for field in ("installer", "verification", "healthcheck"):
            if not contract.get(field):
                raise SystemExit(f"Application contract {name} is missing {field}")
    if not {"m365-cli", "codex"}.issubset(set(additional_contracts) | set(contracts)):
        raise SystemExit("The universal application contract must cover m365-cli and Codex")

    latest_task = (ROLE / "tasks/latest-releases.yml").read_text()
    if (
        "releases/latest" not in latest_task
        or "Require latest metadata" not in latest_task
        or "asset_checksums" not in latest_task
        or "checksum" not in latest_task
        or "gh" not in latest_task
        or "GITHUB_TOKEN" not in latest_task
        or "GH_TOKEN" not in latest_task
    ):
        raise SystemExit(
            "latest-releases.yml must use available GitHub auth and require "
            "current upstream metadata"
        )
    if "with_subelements:" in latest_task or "without duplicating release payloads" not in latest_task:
        raise SystemExit(
            "latest-releases.yml must build the digest index without the memory-heavy "
            "with_subelements loop"
        )
    if "register: _latest_release_queries" not in latest_task or "  no_log: true" not in latest_task:
        raise SystemExit(
            "latest-releases.yml must suppress GitHub request and response logging"
        )
    if (
        "_release_sources_needing_fallback" not in latest_task
        or "_github_release_fallback_queries" not in latest_task
        or "newest stable GitHub release with binary assets" not in latest_task
        or "releases?per_page=20" not in latest_task
    ):
        raise SystemExit(
            "latest-releases.yml must handle source-only latest releases without "
            "falling back to stale binaries"
        )

    referenced = {
        match.group(1)
        for match in re.finditer(r"latest_github_releases\.([a-z0-9_]+)", all_tasks)
    }
    missing_references = sorted(set(repositories) - referenced)
    if missing_references:
        raise SystemExit(
            "Latest-release repositories with no installer consumer: "
            + ", ".join(missing_references)
        )

    # These expressions are Jinja single-quoted regexes. A doubled backslash
    # reaches Python's regex engine as a literal backslash and silently makes
    # valid release assets disappear from the selector.
    overescaped_asset_patterns = [
        line.strip()
        for line in all_tasks.splitlines()
        if "selectattr('name', 'match'" in line and "\\\\." in line
    ]
    if overescaped_asset_patterns:
        raise SystemExit(
            "Release asset selectors contain doubled regex escapes: "
            + "; ".join(overescaped_asset_patterns[:3])
        )

    # Renovate may still monitor CI image tags, but it must not own workstation
    # application versions because there are no application versions to pin.
    release_managers = [
        manager
        for manager in renovate.get("customManagers", [])
        if "defaults/main" in " ".join(manager.get("managerFilePatterns", []))
    ]
    if release_managers:
        raise SystemExit("Renovate must not manage workstation release defaults")
    if any(
        rule.get("groupName") == "workstation pinned releases"
        for rule in renovate.get("packageRules", [])
    ):
        raise SystemExit("The obsolete workstation pinned-release Renovate rule remains")
    if renovate.get("$schema") != "https://docs.renovatebot.com/renovate-schema.json":
        raise SystemExit("Renovate must use the public schema")
    if "config:recommended" not in renovate.get("extends", []):
        raise SystemExit("Renovate must use the public recommended preset")
    if any("developerdojo" in json.dumps(renovate) for _ in [0]):
        raise SystemExit("Renovate must not contain organization-private hosts")

    # npm globals must be installed in the user's actual prefix and refreshed
    # from the registry's latest dist-tags.
    for relative in (
        "tasks/node-packages.yml",
        "tasks/ai-assistants.yml",
        "tasks/testing.yml",
        "tasks/m365-cli.yml",
    ):
        text = (ROLE / relative).read_text()
        if 'become_user: "{{ workstation_dev_user }}"' not in text:
            raise SystemExit(f"{relative} is not user-scoped")
        if 'NPM_CONFIG_PREFIX: "{{ workstation_npm_global_prefix }}"' not in text:
            raise SystemExit(f"{relative} does not target workstation_npm_global_prefix")
        if "state: latest" not in text:
            raise SystemExit(f"{relative} does not request latest packages")

    if "npm" not in set(defaults.get("workstation_npm_global_packages", [])):
        raise SystemExit("npm must be in the user-scoped latest package set")
    required_npm_links = {
        (entry.get("package"), entry.get("command"), entry.get("relative_path"))
        for entry in defaults.get("workstation_npm_global_command_links", [])
    }
    for required_link in (
        ("npm", "npm", "bin/npm-cli.js"),
        ("pnpm", "pnpm", "bin/pnpm.mjs"),
    ):
        if required_link not in required_npm_links:
            raise SystemExit(
                "The user package-manager launcher contract is missing "
                + repr(required_link)
            )
    if "Repair user-scoped package-manager launchers" not in (
        ROLE / "tasks/node-packages.yml"
    ).read_text():
        raise SystemExit("User package-manager launchers must be repaired after npm updates")
    if "corepack disable" not in (
        ROLE / "tasks/node-packages.yml"
    ).read_text():
        raise SystemExit("Corepack shims must be disabled so npm-managed pnpm is canonical")
    if "Ensure repaired launcher targets are executable" not in (
        ROLE / "tasks/node-packages.yml"
    ).read_text():
        raise SystemExit("Repaired package-manager launchers must be executable")
    # m365-cli is deliberately NOT in workstation_npm_global_packages: it lives in its own
    # workstation_m365_cli_packages list (installed by tasks/m365-cli.yml, tag: m365) so a
    # consumer can select it independently of the rest of the Node toolchain.
    if "@pnp/cli-microsoft365" in set(defaults.get("workstation_npm_global_packages", [])):
        raise SystemExit(
            "m365-cli must not be folded into workstation_npm_global_packages; "
            "it belongs in workstation_m365_cli_packages (tag: m365) instead"
        )
    if "@pnp/cli-microsoft365" not in set(defaults.get("workstation_m365_cli_packages", [])):
        raise SystemExit("m365-cli must be in the user-scoped latest workstation_m365_cli_packages set")
    # Codex is intentionally NOT in the npm refresh: the registry package and
    # the official standalone binary both provide a `codex` command, and PATH
    # order decided which one ran. The standalone install is the only managed
    # Codex; a second npm copy made the user's command fail on every pull
    # where the npm refresh was missing or broken.
    if "@openai/codex" in defaults.get("workstation_ai_assistant_packages", []):
        raise SystemExit("Codex must not be refreshed through the npm package set")
    ai_command_links = defaults.get("workstation_ai_assistant_command_links", [])
    linked_packages = {entry.get("package") for entry in ai_command_links}
    if linked_packages != set(defaults.get("workstation_ai_assistant_packages", [])):
        raise SystemExit("Every AI package must have an explicit user command launcher")
    if any(entry.get("command") == "codex" for entry in ai_command_links):
        raise SystemExit("Codex must not have an npm command launcher")
    # catalog#171: Codex installs from its GitHub release (the install.sh
    # asset, checked against its digest), so its contract is a release contract.
    if "codex" in additional_contracts:
        raise SystemExit("Codex installs from its GitHub release; keep its contract in workstation_latest_release_contracts")
    codex_contract = contracts.get("codex", {})
    if codex_contract.get("installer") != "codex-standalone":
        raise SystemExit("The Codex contract must use the standalone installer")
    if codex_contract.get("verification") != "github-asset-digest":
        raise SystemExit("The Codex installer must be verified against its GitHub asset digest")
    if codex_contract.get("healthcheck", [None])[0] != ".local/bin/codex":
        raise SystemExit(
            "The Codex healthcheck must target the user-scoped standalone launcher"
        )
    # Claude Code follows the same rule: the npm package next to the native
    # install made Claude Code report a duplicate installation on every
    # launch. The native installer is the only managed Claude Code.
    if "@anthropic-ai/claude-code" in defaults.get("workstation_ai_assistant_packages", []):
        raise SystemExit("Claude Code must not be refreshed through the npm package set")
    if any(entry.get("command") == "claude" for entry in ai_command_links):
        raise SystemExit("Claude Code must not have an npm command launcher")
    claude_contract = additional_contracts.get("claude", {})
    if claude_contract.get("installer") != "claude-native":
        raise SystemExit("The Claude Code contract must use the native installer")
    if claude_contract.get("healthcheck", [None])[0] != ".local/bin/claude":
        raise SystemExit(
            "The Claude Code healthcheck must target the user-scoped native launcher"
        )
    # Decision D910 (2026-10-23): always the latest channel, never "stable".
    if defaults.get("workstation_claude_native_channel") != "latest":
        raise SystemExit("workstation_claude_native_channel must be 'latest' (decision D910)")
    if ".npm-global/bin/claude" not in defaults.get("workstation_claude_retired_user_launchers", []):
        raise SystemExit("The npm Claude Code launcher must be a retired launcher")
    if "'@anthropic-ai/claude-code'" not in (ROLE / "tasks/node-packages.yml").read_text():
        raise SystemExit("Root-scoped npm Claude Code copies must be removed")
    # Claude Code is converged for every workstation_dev_users account, not only workstation_dev_user:
    # a second desktop user kept an unmanaged, outdated install. Accounts in
    # workstation_claude_native_users (ssh-only people) go through the same task file.
    ai_assistants_text = (ROLE / "tasks/ai-assistants.yml").read_text()
    if "file: claude-code-user.yml" not in ai_assistants_text or 'loop: "{{ workstation_dev_users + (workstation_claude_native_users' not in ai_assistants_text:
        raise SystemExit("Claude Code must be converged for every workstation_dev_users and workstation_claude_native_users account")
    if defaults.get("workstation_claude_native_users") != []:
        raise SystemExit("workstation_claude_native_users must default to no account")
    ai_assistants_text += (ROLE / "tasks/claude-code-user.yml").read_text()
    # catalog#178: Codex installs from codex-standalone.yml, after release discovery.
    ai_assistants_text += (ROLE / "tasks/codex-standalone.yml").read_text()
    ai_assistants_text += (ROLE / "tasks/codex-standalone-install.yml").read_text()
    for required_fragment in (
        "Remove legacy npm-managed Codex",
        "Install standalone Codex CLI",
        "Remove broken system-level Codex symlink",
        "Remove npm-managed Claude Code",
        "Remove retired Claude Code launchers",
        "Remove retired system-wide Claude Code launchers",
        "Install native Claude Code",
        "Move native Claude Code to the configured channel",
        "Assert a single Claude Code installation",
    ):
        if required_fragment not in ai_assistants_text:
            raise SystemExit(f"ai-assistants.yml is missing '{required_fragment}'")

    # Dynamic include tags are a dependency boundary: a focused component
    # pull must still enter the update foundation and transaction wrappers so
    # rollback/manifest facts exist before the component task runs.
    update_tags = set(defaults.get("workstation_update_transaction_tags", []))
    required_update_tags = {"packages", "node", "ai", "updates", "rollback"}
    if not required_update_tags.issubset(update_tags):
        raise SystemExit(
            "workstation_update_transaction_tags is missing: "
            + ", ".join(sorted(required_update_tags - update_tags))
        )
    main_tasks_text = (ROLE / "tasks/main.yml").read_text()
    if main_tasks_text.count("{{ workstation_update_transaction_tags }}") < 3:
        raise SystemExit(
            "main.yml must apply transaction tags to the foundation, update, "
            "and health/rollback wrapper"
        )
    if main_tasks_text.index("Include workspace launcher repairs") > main_tasks_text.index(
        "Resolve upstream releases and evaluate the update ring"
    ):
        raise SystemExit(
            "Workspace launcher repairs must run before upstream discovery can fail"
        )
    if "file: workspace-launchers.yml\n    apply:\n      tags: [workspace]" not in main_tasks_text:
        raise SystemExit(
            "Workspace launcher repairs must apply their workspace tag to child tasks"
        )

    for relative in (
        "tasks/user-env.yml",
        "tasks/user-shell-fallback.yml",
    ):
        if ".npm-global/bin" not in (ROLE / relative).read_text():
            raise SystemExit(f"{relative} does not put the managed npm prefix on PATH")

    workspace_launcher_text = (ROLE / "tasks/workspace-launchers.yml").read_text()
    for fragment in (
        "Repair catalog-managed npm launchers",
        "Repair the AWS CLI launchers",
        "Guard the optional Rust environment",
        "outside the quarantined software transaction",
    ):
        if fragment not in workspace_launcher_text:
            raise SystemExit(
                "workspace-launchers.yml is missing quarantine-safe repair coverage: "
                + fragment
            )

    cloud_cli_text = (ROLE / "tasks/cloud-clis.yml").read_text()
    if "Repair AWS CLI launchers after installation" not in cloud_cli_text:
        raise SystemExit(
            "cloud-clis.yml must repair AWS launchers after the versioned installer runs"
        )

    languages_text = (ROLE / "tasks/languages.yml").read_text()
    for fragment in (
        "Snapshot the existing Go tree before replacement",
        "Remove the existing Go tree before extraction",
    ):
        if fragment not in languages_text:
            raise SystemExit("languages.yml is missing clean Go replacement coverage: " + fragment)

    rollback_text = (ROLE / "tasks/update-rollback.yml").read_text()
    if "Restore the pre-update Go tree" not in rollback_text:
        raise SystemExit("update-rollback.yml must restore the Go tree after a failed replacement")

    security_text = (ROLE / "tasks/security.yml").read_text()
    for fragment in (
        "curiosity-aide-init.service",
        "ConditionPathExists=!/var/lib/aide/aide.db",
        "Ensure the daily AIDE check drop-in directory exists",
        "no_block: true",
    ):
        if fragment not in security_text:
            raise SystemExit("security.yml is missing asynchronous AIDE initialization coverage: " + fragment)

    ziti_text = (ROLE / "tasks/ziti.yml").read_text()
    login_start = ziti_text.index("- name: Deploy OIDC login script")
    login_end = ziti_text.index("- name: Deploy OIDC logout script", login_start)
    login_task = ziti_text[login_start:login_end]
    if "content: !unsafe |" in login_task:
        raise SystemExit("ziti.yml must template workstation_ziti_oidc_provider in the OIDC login script")
    if 'PROVIDER="{{ workstation_ziti_oidc_provider }}"' not in login_task:
        raise SystemExit("ziti.yml OIDC login script must render workstation_ziti_oidc_provider")

    if "Guard the optional Rust environment after chezmoi applies workspace dotfiles" not in (
        ROLE / "tasks/dotfiles.yml"
    ).read_text():
        raise SystemExit("dotfiles.yml must preserve the workspace login-profile guard")

    # Package-manager and timer coverage is the fleet-wide part of the policy;
    # these checks prevent future app additions from silently becoming stale.
    required_fragments = {
        "tasks/system-updates.yml": ("upgrade: safe", "snap refresh"),
        "tasks/python-tools.yml": (
            "state: latest",
            "name: uv",
            '      - "pipx>=1.7.0"',
            "Check whether pip is importable in Ansible's Python environment",
            "Bootstrap pip in Ansible's Python environment when absent",
            "Install a current pipx into Ansible's Python environment",
            '      - -m\n      - pip\n      - install',
            "Ensure the user pipx binary directory exists",
        ),
        "tasks/science-venv.yml": ("state: latest",),
        "tasks/hardware-pipx.yml": ("state: latest",),
        "tasks/languages.yml": (
            "https://go.dev/dl/?mode=json",
            "verified_download_sha256: \"{{ _go_latest_asset.sha256 }}\"",
            "Merge pyenv into the existing user directory",
            ".pyenv.catalog-staging",
            "https://api.sdkman.io/2/candidates/all",
            "Inspect the existing SDKMAN directory",
            "Check whether the existing SDKMAN checkout is dirty",
            "Preserve SDKMAN source when it is not a clean Git checkout",
            "Install the SDKMAN shell launcher",
            "Ensure Bun's bunx alias is available",
        ),
        "tasks/devops.yml": (
            "mattermost-{{ _mmctl_release_version }}-linux-{{ _mmctl_architecture }}.tar.gz.sha256",
            'checksum: "sha256:{{ _mmctl_package_checksum }}"',
            "include: [mattermost/bin/mmctl]",
            "Remove the mmctl extraction directory",
        ),
        "tasks/repos.yml": (
            "https://pgp.mongodb.com/server-8.0.asc",
            "4B0752C1BCA238C0B4EE14DC41DE058A4E7DCA05",
            "mongodb-org/(8[.][0-9]+)/</Prefix>",
            "Find legacy MongoDB repository definitions",
            "Remove legacy MongoDB repository definitions before writing the current channel",
        ),
        "tasks/ansible-pull-timer.yml": (
            "OnCalendar=*-*-* 02:00:00",
            "--verify-commit",
            "RandomizedDelaySec=",
        ),
    }
    for relative, fragments in required_fragments.items():
        text = (ROLE / relative).read_text()
        for fragment in fragments:
            if fragment not in text:
                raise SystemExit(f"{relative} is missing update coverage: {fragment}")
    if ".tar.gz.sha256" in (ROLE / "tasks/languages.yml").read_text():
        raise SystemExit("Go updates must use the structured release metadata checksum")

    # Workspace bootstrap applies package tags directly. The transaction tag
    # set must keep the foundation and release-discovery includes reachable
    # through that same tag, otherwise an unrelated installer can abort before
    # user-scoped packages (including Codex) are refreshed.
    main_tasks = (ROLE / "tasks/main.yml").read_text()
    for fragment in (
        'tags: "{{ workstation_update_transaction_tags }}"',
        "Refresh user-scoped npm packages before upstream release discovery",
        "tags: [updates, packages, node, ai]",
    ):
        if fragment not in main_tasks:
            raise SystemExit(
                "tasks/main.yml must make update prerequisites reachable via packages: "
                + fragment
            )

    rollback_exclusions = defaults.get("workstation_update_rollback_excluded_paths", [])
    for path in rollback_exclusions + defaults.get("workstation_update_managed_paths", []):
        if path == "{{ workstation_npm_global_prefix }}/bin/claude":
            raise SystemExit("The retired npm Claude Code launcher must not be a managed path")
    if "{{ workstation_dev_user_home }}/.local/bin/claude" not in rollback_exclusions:
        raise SystemExit(
            "The native Claude Code launcher must be excluded from binary rollback"
        )
    if '"{{ workstation_dev_user_home }}/.local/bin/codex"' not in defaults_text:
        raise SystemExit("The standalone Codex launcher must be a managed workstation path")
    if "{{ workstation_dev_user_home }}/.local/bin/codex" not in rollback_exclusions:
        raise SystemExit(
            "The standalone Codex launcher must be excluded from binary rollback"
        )

    # The eight workstation-local controls remain structural parts of the role
    # even before a central fleet service exists.
    control_fragments = {
        "tasks/update-foundation.yml": (
            "workstation_update_snapshot_dir",
            "workstation_update_artifact_cache_dir",
            "before.json",
        ),
        "tasks/update-ring.yml": ("minimum_age_seconds", "install_allowed"),
        "tasks/update-health.yml": (
            "healthcheck_failures",
            "Post-update healthchecks failed",
        ),
        "tasks/update-rollback.yml": (
            "Restore managed binaries",
            "quarantine.json",
        ),
        "tasks/update-manifest.yml": (
            "curiosity.workstation.update/v1",
            "CycloneDX",
            "catalog_commit",
        ),
        "tasks/update-transaction.yml": (
            "managed-updates.yml",
            "update-health.yml",
            "update-rollback.yml",
            "update-manifest.yml",
            "tags: [always]",
        ),
        "tasks/managed-updates.yml": ("Software update transaction",),
    }
    for relative, fragments in control_fragments.items():
        text = (ROLE / relative).read_text()
        for fragment in fragments:
            if fragment not in text:
                raise SystemExit(f"{relative} is missing control-plane feature: {fragment}")

    if "file: ai-assistants.yml" not in main_tasks_text or "tags: [packages, ai]" not in main_tasks_text:
        raise SystemExit("main.yml must propagate the ai tag into ai-assistants.yml")
    managed_updates_text = (ROLE / "tasks/managed-updates.yml").read_text()
    component_tag_applies = {
        "system-updates.yml": "[updates, packages]",
        "coder-cli.yml": "[coder]",
        "cloud-clis.yml": "[cloud]",
        "kubernetes.yml": "[kubernetes]",
        "languages.yml": "[languages]",
        "devops.yml": "[devops]",
        "python-tools.yml": "[python]",
        "science-tools.yml": "[science, data-science]",
        "cli-tools.yml": "[cli]",
        "testing.yml": "[testing]",
        "m365-cli.yml": "[m365]",
        "missionctl.yml": "[missionctl]",
        "security.yml": "[security]",
        "maintenance.yml": "[maintenance]",
        "self-healing.yml": "[self-healing]",
        "vscode-extensions.yml": "[vscode, extensions]",
        "collaboration.yml": "[collaboration]",
        "weechat.yml": "[weechat, chat]",
        "hardware-drivers.yml": "[hardware]",
        "fonts.yml": "[fonts]",
        "streaming.yml": "[streaming, sunshine]",
    }
    for filename, tags in component_tag_applies.items():
        fragment = f"file: {filename}\n    apply:\n      tags: {tags}"
        if fragment not in managed_updates_text:
            raise SystemExit(f"managed-updates.yml must apply component tags to {filename}")
    health_text = (ROLE / "tasks/update-health.yml").read_text()
    if health_text.count("map(attribute='item.item.name')") < 2:
        raise SystemExit("update-health.yml must address nested Ansible loop results correctly")

    # Direct-release installers must verify their selected artifact and use the
    # local digest-addressed cache. Package managers have their own signatures.
    direct_release_tasks = (
        "tasks/cli-tools.yml",
        "tasks/kubernetes.yml",
        "tasks/devops.yml",
        "tasks/security.yml",
        "tasks/streaming.yml",
        "tasks/fonts.yml",
        "tasks/languages.yml",
        "tasks/collaboration.yml",
        "tasks/bitwarden-desktop.yml",
        "tasks/dotfiles.yml",
    )
    # tasks/verified-download.yml is the shared path for a vendor-published
    # digest (catalog#171): it downloads into the same cache with get_url's
    # checksum, so a file that includes it has verified cached handling.
    verified_download_text = (ROLE / "tasks/verified-download.yml").read_text()
    for fragment in (
        'checksum: "sha256:{{ verified_download_sha256_hex }}"',
        "workstation_update_artifact_cache_dir",
        "refusing to install an unverified download",
    ):
        if fragment not in verified_download_text:
            raise SystemExit(f"tasks/verified-download.yml must keep: {fragment}")
    for relative in direct_release_tasks:
        text = (ROLE / relative).read_text()
        verified_cache = "checksum:" in text and "workstation_update_artifact_cache_dir" in text
        if not verified_cache and "verified-download.yml" not in text:
            raise SystemExit(f"{relative} is missing verified cached artifact handling")

    kubernetes_text = (ROLE / "tasks/kubernetes.yml").read_text()
    for fragment in (
        "Download and verify latest Helm",
        'verified_download_sha256_url: "https://get.helm.sh/helm-',
        'verified_download_sha256_url: "https://dl.k8s.io/release/',
        'include: ["linux-amd64/helm"]',
        "krew-{{ _krew_latest_asset.digest | regex_replace('^sha256:', '') }}.tar.gz",
        "include: [./krew-linux_amd64]",
    ):
        if fragment not in kubernetes_text:
            raise SystemExit(
                "tasks/kubernetes.yml must validate the cached Helm artifact: "
                + fragment
            )

    # Moving vendor URLs must be revalidated even when their URL never changes.
    cloud_text = (ROLE / "tasks/cloud-clis.yml").read_text()
    if "awscli-exe-linux-x86_64.zip" not in cloud_text or "    force: true" not in cloud_text:
        raise SystemExit("AWS CLI's moving latest URL must not be permanently cached")
    if "Inspect AWS CLI launchers without following symlinks" not in cloud_text or "Remove legacy copied AWS CLI launchers" not in cloud_text:
        raise SystemExit("AWS CLI installation must repair legacy copied launchers before updating")
    if "BEGIN PGP PUBLIC KEY BLOCK" not in cloud_text or "FB5DB77FD5C118B80511ADA8A6310ACC4672475C" not in cloud_text:
        raise SystemExit("AWS CLI installation must carry its pinned signing key and fingerprint")
    if "VALIDSIGFB5DB77FD5C118B80511ADA8A6310ACC4672475C" not in cloud_text:
        raise SystemExit("AWS CLI signature validation must normalize GPG status output correctly")
    if "Check if the AWS CLI install tree is present" not in cloud_text or "aws_cli_install_tree.stat.exists" not in cloud_text:
        raise SystemExit("AWS CLI installation must preserve update mode when repairing a launcher")
    if "^glab_.*_linux_amd64[.]tar[.]gz$" not in cloud_text:
        raise SystemExit("GitLab CLI selection must match the current Linux amd64 archive")
    if cloud_text.count("replace('%2E', '.')") < 2:
        raise SystemExit("GitLab CLI URLs must normalize encoded dots before checksum verification")
    if "include: [bin/glab]" not in cloud_text:
        raise SystemExit("GitLab CLI extraction must select the binary's current archive member")

    # Do not regress to mutable remote installer pipes in the update paths.
    script_paths = (
        "tasks/cloud-clis.yml",
        "tasks/kubernetes.yml",
        "tasks/python-tools.yml",
        "tasks/user-env.yml",
        "tasks/languages.yml",
    )
    forbidden_script_pattern = re.compile(
        r"curl[^\n|]*\|\s*(bash|sh)|curl[^\n]*install\.sh"
    )
    for relative in script_paths:
        if forbidden_script_pattern.search((ROLE / relative).read_text()):
            raise SystemExit(f"Mutable remote installer pipe remains in {relative}")

    print(
        f"update policy ok: {len(repositories)} upstream release sources are dynamic; "
        "Renovate has no workstation release pins; package managers and nightly pull are active"
    )


if __name__ == "__main__":
    main()
