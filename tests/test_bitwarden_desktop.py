"""Bitwarden desktop release selection, verification, and gating.

bitwarden/clients publishes desktop-, cli-, browser- and web- releases from one
repository, so the installer must not trust /releases/latest. These tests render
the real task expressions with Ansible's own filters and tests.
"""

from pathlib import Path

import jinja2
import pytest
import yaml


ROLE = Path(__file__).resolve().parents[1] / "roles/developer_workstation"
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
LATEST = yaml.safe_load((ROLE / "tasks/latest-releases.yml").read_text())
INSTALL = yaml.safe_load((ROLE / "tasks/bitwarden-desktop.yml").read_text())
MANAGED = yaml.safe_load((ROLE / "tasks/managed-updates.yml").read_text())

DIGEST = "sha256:" + "ab" * 32


def _task(tasks: list[dict], name: str) -> dict:
    return next(t for t in tasks if t.get("name") == name)


def _environment() -> jinja2.Environment:
    from ansible.plugins.filter.core import FilterModule
    from ansible.plugins.test.core import TestModule

    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    # Outside Ansible's templar its `default` filter returns Undefined for an
    # undefined variable; use Jinja's so `| default(true)` behaves as in a play.
    env.filters["default"] = jinja2.filters.do_default
    return env


def _release(tag: str, *, draft: bool = False, prerelease: bool = False, assets: list[str] | None = None) -> dict:
    names = [f"{tag}-asset.bin"] if assets is None else assets
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "assets": [
            {
                "name": name,
                "browser_download_url": f"https://example.invalid/{tag}/{name}",
                "digest": DIGEST,
            }
            for name in names
        ],
    }


DESKTOP_ASSETS = [
    "Bitwarden-2026.9.1-x86_64.AppImage",
    "Bitwarden-2026.9.1-x86_64.rpm",
    "Bitwarden-2026.9.1-arm64-store.appx",
    "Bitwarden-2026.9.1-amd64.deb",
    "bitwarden_2026.9.1_amd64.snap",
    "bitwarden_2026.9.1_x64.tar.gz",
    "latest-linux.yml",
]


def _select_release(releases: list[dict], status: int = 200) -> dict | None:
    """Apply the tag-prefix indexing task to one query result."""
    task = _task(LATEST, "Index newest stable GitHub release for each tag prefix")
    env = _environment()
    context = {
        "workstation_latest_github_release_tag_prefixes": DEFAULTS["workstation_latest_github_release_tag_prefixes"],
        "latest_github_releases": {},
        "item": {"item": {"key": "bitwarden_desktop"}, "json": releases, "status": status},
    }
    for name, template in task["vars"].items():
        context[name] = yaml.safe_load(env.from_string(template).render(**context))
    if not all(
        env.compile_expression(str(condition).strip())(**context)
        for condition in task["when"]
    ):
        return None
    rendered = env.from_string(
        task["ansible.builtin.set_fact"]["latest_github_releases"]
    ).render(**context)
    return yaml.safe_load(rendered).get("bitwarden_desktop")


def _select_asset(release: dict) -> dict:
    env = _environment()
    facts = {"latest_github_releases": {"bitwarden_desktop": release}}
    for key, template in _task(
        INSTALL, "Resolve the current Bitwarden desktop release and amd64 package"
    )["ansible.builtin.set_fact"].items():
        value = env.from_string(template).render(**facts).strip()
        facts[key] = yaml.safe_load(value) if key.endswith("asset") else value
    return facts["_bitwarden_desktop_asset"] or {}


def test_desktop_tag_wins_over_newer_cli_browser_and_web_releases() -> None:
    releases = [
        _release("web-v2026.9.1", assets=["web-vault.zip"]),
        _release("browser-v2026.9.3", assets=["browser-chrome.zip"]),
        _release("cli-v2026.9.1", assets=["bw-linux.zip"]),
        _release("desktop-v2026.9.1", assets=DESKTOP_ASSETS),
        _release("desktop-v2026.9.0", assets=DESKTOP_ASSETS),
    ]
    assert _select_release(releases)["tag_name"] == "desktop-v2026.9.1"


def test_prereleases_and_drafts_are_never_selected() -> None:
    releases = [
        _release("desktop-v2026.10.0-beta.1", prerelease=True, assets=DESKTOP_ASSETS),
        _release("desktop-v2026.10.0", draft=True, assets=DESKTOP_ASSETS),
        _release("desktop-v2026.9.1", assets=DESKTOP_ASSETS),
    ]
    assert _select_release(releases)["tag_name"] == "desktop-v2026.9.1"


def test_release_without_assets_is_skipped() -> None:
    releases = [
        _release("desktop-v2026.10.0", assets=[]),
        _release("desktop-v2026.9.1", assets=DESKTOP_ASSETS),
    ]
    assert _select_release(releases)["tag_name"] == "desktop-v2026.9.1"


@pytest.mark.parametrize(
    "releases",
    [
        [_release("cli-v2026.9.1"), _release("web-v2026.9.1"), _release("browser-v2026.9.3")],
        [_release("desktop-v2026.9.1-beta.1", prerelease=True, assets=DESKTOP_ASSETS)],
        [_release("not-desktop-v2026.9.1", assets=DESKTOP_ASSETS)],
        [],
    ],
)
def test_no_desktop_release_selects_nothing_so_discovery_fails_closed(releases) -> None:
    assert _select_release(releases) is None
    # The shared assertion then refuses to continue without current metadata.
    required = _task(LATEST, "Require latest metadata for every binary release source")
    assert "item in (latest_github_releases | default({}))" in required["ansible.builtin.assert"]["that"]


def test_failed_release_query_selects_nothing() -> None:
    assert _select_release([_release("desktop-v2026.9.1", assets=DESKTOP_ASSETS)], status=500) is None


def test_amd64_deb_is_chosen_over_every_other_desktop_artifact() -> None:
    release = _release("desktop-v2026.9.1", assets=DESKTOP_ASSETS)
    assert _select_asset(release)["name"] == "Bitwarden-2026.9.1-amd64.deb"


def test_official_bit_deb_is_chosen_from_the_2026_11_asset_names() -> None:
    # desktop-v2026.11.0 renamed the debs to bit-/oss- (FocusApiary/infrastructure#928:
    # every workstation's ansible-pull failed the digest assert on 2026-11-19).
    assets = [
        "oss-Bitwarden-2026.11.0-amd64.deb",
        "bit-Bitwarden-2026.11.0-amd64.deb",
        "bit-Bitwarden-2026.11.0-x86_64.rpm",
        "oss-Bitwarden-2026.11.0-x86_64.AppImage",
    ]
    assert _select_asset(_release("desktop-v2026.11.0", assets=assets))["name"] == "bit-Bitwarden-2026.11.0-amd64.deb"


@pytest.mark.parametrize(
    "name",
    [
        "oss-Bitwarden-2026.11.0-amd64.deb",
        "commercial-Bitwarden-2026.11.0-amd64.deb",
        "xbit-Bitwarden-2026.11.0-amd64.deb",
    ],
)
def test_other_deb_flavours_are_never_selected(name) -> None:
    assert _select_asset(_release("desktop-v2026.11.0", assets=[name])) == {}


def test_deb_for_another_version_or_architecture_is_not_selected() -> None:
    other = [
        "Bitwarden-2026.9.0-amd64.deb",
        "Bitwarden-2026.9.1-arm64.deb",
        "Bitwarden-2026.9.1-x86_64.rpm",
        "Bitwarden-2026.9.1-x86_64.AppImage",
    ]
    assert _select_asset(_release("desktop-v2026.9.1", assets=other)) == {}


def test_install_requires_digest_and_verifies_the_download_with_it() -> None:
    gate = _task(INSTALL, "Require a verified Bitwarden desktop package")
    conditions = " ".join(gate["ansible.builtin.assert"]["that"])
    assert "_bitwarden_desktop_asset.digest" in conditions
    assert "^sha256:[0-9a-f]{64}$" in conditions
    assert "^desktop-v" in conditions
    download = _task(INSTALL, "Download the Bitwarden desktop .deb")["ansible.builtin.get_url"]
    assert download["checksum"] == "{{ _bitwarden_desktop_asset.digest }}"
    assert download["dest"].startswith("{{ workstation_update_artifact_cache_dir }}/")
    install = _task(INSTALL, "Install the Bitwarden desktop .deb (with dependencies)")["ansible.builtin.apt"]
    assert install["deb"] == download["dest"]
    assert install["state"] == "present"

    # The same expression must reject an asset that has no digest.
    env = _environment()
    digest_check = next(c for c in gate["ansible.builtin.assert"]["that"] if "digest" in c)
    expression = env.compile_expression(digest_check)
    assert expression(_bitwarden_desktop_asset={"digest": DIGEST}) is True
    assert expression(_bitwarden_desktop_asset={"name": "Bitwarden-2026.9.1-amd64.deb"}) is False
    assert expression(_bitwarden_desktop_asset={"digest": "sha1:" + "ab" * 20}) is False


def _include_conditions() -> list[str]:
    include = _task(MANAGED, "Include Bitwarden desktop app")
    assert include["ansible.builtin.include_tasks"]["file"] == "bitwarden-desktop.yml"
    return include["when"]


def _installs(**variables) -> bool:
    env = _environment()
    context = {
        "workstation_profile": "desktop",
        "ansible_architecture": "x86_64",
        "_workstation_capabilities_active": ["desktop"],
        **variables,
    }
    return all(env.compile_expression(str(c).strip())(**context) for c in _include_conditions())


def test_installs_on_x86_64_desktop() -> None:
    assert _installs()


@pytest.mark.parametrize("profile", ["byod-kiosk", "thin-client", "workspace"])
def test_skipped_for_non_desktop_profiles_including_byod_kiosk(profile) -> None:
    assert not _installs(workstation_profile=profile)


def test_skipped_on_other_architectures_and_when_disabled_or_held() -> None:
    assert not _installs(ansible_architecture="aarch64")
    assert not _installs(workstation_bitwarden_desktop_enabled=False)
    assert not _installs(workstation_update_install_allowed=False)


def test_discovery_tracks_the_monorepo_without_using_releases_latest() -> None:
    assert DEFAULTS["workstation_latest_github_repositories"]["bitwarden_desktop"] == "bitwarden/clients"
    assert DEFAULTS["workstation_latest_github_release_tag_prefixes"] == {"bitwarden_desktop": "desktop-v"}
    primary = _task(LATEST, "Query latest GitHub releases for binary applications")
    assert "workstation_latest_github_release_tag_prefixes" in primary["loop"]
    tagged = _task(LATEST, "Query recent GitHub releases for tag-prefixed monorepo sources")
    assert "releases?per_page=50" in tagged["ansible.builtin.uri"]["url"]
    assert "releases/latest" not in tagged["ansible.builtin.uri"]["url"]


def test_contract_participates_in_health_rollback_and_tags() -> None:
    contract = DEFAULTS["workstation_latest_release_contracts"]["bitwarden_desktop"]
    assert contract["installer"] == "github-deb"
    assert contract["verification"] == "github-asset-digest"
    assert contract["enabled_when"] == "workstation_bitwarden_desktop_enabled"
    assert DEFAULTS["workstation_bitwarden_desktop_enabled"] is True
    # Never launch the Electron app from the root, display-less health gate.
    assert contract["healthcheck"][0] == "/opt/Bitwarden/chrome_crashpad_handler"
    assert "/usr/bin/bitwarden" in DEFAULTS["workstation_update_managed_paths"]
    assert "/usr/bin/bitwarden" in DEFAULTS["workstation_update_non_removable_paths"]
    assert "bitwarden" in DEFAULTS["workstation_update_transaction_tags"]


# --- polkit unlock policy ----------------------------------------------------
#
# The app writes this policy itself through pkexec when it is missing, which
# froze the whole startx session on dm313red vt8 (no graphical agent, tty
# prompt from a background process group). The role must own the file instead.

UNLOCK_ACTION = "com.bitwarden.Bitwarden.unlock"
POLICY_DEST = f"/usr/share/polkit-1/actions/{UNLOCK_ACTION[:-len('.unlock')]}.policy"
POLICY_SRC = ROLE / "files/bitwarden/com.bitwarden.Bitwarden.policy"

PKACTION_OK = """\
com.bitwarden.Bitwarden.unlock:
  description:       Unlock Bitwarden
  message:           Authenticate to unlock Bitwarden
  vendor:            
  vendor_url:        
  icon:              
  implicit any:      no
  implicit inactive: no
  implicit active:   auth_self
"""


def test_policy_file_defines_only_the_unlock_action_for_the_active_user() -> None:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(POLICY_SRC.read_text())
    actions = root.findall("action")
    assert [a.get("id") for a in actions] == [UNLOCK_ACTION]
    defaults = {child.tag: (child.text or "").strip() for child in actions[0].find("defaults")}
    assert defaults == {
        "allow_any": "no",
        "allow_inactive": "no",
        "allow_active": "auth_self",
    }


def test_policy_is_installed_root_owned_and_not_group_writable() -> None:
    copy = _task(INSTALL, "Install the Bitwarden unlock polkit policy")["ansible.builtin.copy"]
    assert copy["src"] == "bitwarden/com.bitwarden.Bitwarden.policy"
    assert copy["dest"] == POLICY_DEST
    assert (copy["owner"], copy["group"], copy["mode"]) == ("root", "root", "0644")


def test_policy_is_installed_after_the_package_and_checked_with_polkit() -> None:
    names = [t["name"] for t in INSTALL]
    install = names.index("Install the Bitwarden desktop .deb (with dependencies)")
    place = names.index("Install the Bitwarden unlock polkit policy")
    read = names.index("Read the Bitwarden unlock action as polkit resolves it")
    gate = names.index("Require polkit to ask the active user to authenticate for Bitwarden unlock")
    assert install < place < read < gate
    command = _task(INSTALL, "Read the Bitwarden unlock action as polkit resolves it")
    assert command["ansible.builtin.command"]["argv"][-3:] == ["--action-id", UNLOCK_ACTION, "--verbose"]
    # Read-only, so it must also run in check mode; the gate must not, because
    # the file is not there yet on a first dry run.
    assert command["check_mode"] is False
    assert command["changed_when"] is False
    assert _task(INSTALL, INSTALL[gate]["name"])["when"] == "not ansible_check_mode"


@pytest.mark.parametrize(
    ("stdout", "rc", "accepted"),
    [
        (PKACTION_OK, 0, True),
        (PKACTION_OK.replace("auth_self", "yes"), 0, False),
        (PKACTION_OK.replace("auth_self", "auth_admin"), 0, False),
        (PKACTION_OK.replace("implicit any:      no", "implicit any:      yes"), 0, False),
        ("", 1, False),
    ],
)
def test_polkit_gate_accepts_only_auth_self_for_active_sessions(stdout, rc, accepted) -> None:
    gate = _task(
        INSTALL, "Require polkit to ask the active user to authenticate for Bitwarden unlock"
    )["ansible.builtin.assert"]["that"]
    # An unquoted "key: value" inside a condition parses as a YAML mapping.
    assert all(isinstance(condition, str) for condition in gate)
    env = _environment()
    context = {"_bitwarden_polkit_action": {"stdout": stdout, "rc": rc}}
    results = [env.compile_expression(str(c).strip())(**context) for c in gate]
    assert all(results) is accepted


def test_polkit_directory_gate_requires_polkit_to_be_installed() -> None:
    gate = _task(INSTALL, "Require polkit before installing the Bitwarden unlock policy")
    env = _environment()
    check = env.compile_expression(gate["ansible.builtin.assert"]["that"][0])
    assert check(_bitwarden_polkit_actions_dir={"stat": {"isdir": True}}) is True
    assert check(_bitwarden_polkit_actions_dir={"stat": {"exists": False}}) is False
