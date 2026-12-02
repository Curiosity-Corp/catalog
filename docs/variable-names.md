# Collection-scoped variable names

Every public variable of the `curiosity.workstation` collection has one
collection-scoped name: `workstation_` followed by its earlier name. Every
variable of both roles now uses it (catalog#188); each old name keeps working,
with a warning, until the major release that removes it. The naming decision
and its reasons are in
[decision 0008](decisions/0008-collection-scoped-variable-names.md) (catalog#32);
how both names work at once is
[decision 0010](decisions/0010-native-defaults-with-a-carried-over-old-name.md).

## The rule

- A name that already starts with `workstation_` keeps it (`workstation_profile`,
  every `workstation_storage_*` variable).
- `developer_workstation_<x>` becomes `workstation_<x>`: the role name is no
  part of the public name, so a variable keeps it when its tasks move to a
  capability role (catalog#26).
- Every other name becomes `workstation_<name>`: `ziti_enabled` becomes
  `workstation_ziti_enabled`.

The table at the end applies the rule to every variable of both roles.
`tests/test_variable_names.py` fails when a variable is missing from it, when a
row breaks the rule, when a row is still planned, when a default or a typed
option lacks the `workstation_` prefix, or when the table and
`roles/developer_workstation/meta/variable_renames.yml` disagree.

### Why ansible-lint still skips var-naming[no-role-prefix]

That rule wants every role variable to start with the role's directory name,
`developer_workstation_`. Only a leading `_` or `ansible_` is exempt, and no
setting changes the prefix it wants, so the shared `workstation_` prefix can
never satisfy it. `.ansible-lint` keeps the skip and
`tests/test_variable_names.py` (policy job) enforces the collection prefix on
every default and argument-spec option of both roles instead.

## While both names work

For every variable in the `renamed` state:

- **Defaults.** `defaults/main.yml` defines only the new name, with its plain
  value, so `docs/reference.md`, `catalog-tools` and the tests read real
  values. The old name has no default.
- **Precedence.** The new name wins wherever it is set (inventory, play
  variables, `/etc/ansible/local-vars.yml`, `-e`). Where only the old name is
  set, `tasks/deprecated-variables.yml` copies its value to the new name with
  `set_fact` at the start of the run, so the host keeps the value it chose.
  Where neither is set, the default applies. The copy happens only while the new
  name still holds its default; a new name set to exactly its default while the
  old one holds another value is the one case where the old value wins.
- **Warnings.** Every run that still sets an old name prints
  `DEPRECATED: <old> is deprecated since <release> and will be removed in
  <release>. Rename it to <new>`, before the configuration validation and under
  any `--tags`. When both names are set to different values it adds that the new
  one is used and the old one ignored. Values are never printed. The run keeps
  the list in `workstation_deprecated_variables_in_use`.
- **Validation.** The argument spec types the new name. A value given under the
  old name reaches it before `tasks/validate-config.yml` runs, so it is checked
  the same way there.

To migrate a host, rename the variable in its host or group variables; nothing
else changes. Setting both names to the same value during a rollout is safe.

## Deprecation window and the major-version boundary

- An old name keeps working for at least two minor releases and at least 90
  days after the release that deprecates it, whichever is longer (the
  [stable contract](stable-contract-1.0-draft.md#deprecation-windows)).
- Old names are removed only at a major release. `1.0.0` removes every old name
  whose window has run out by then and turns the warning into a validation
  error that names the new name. A family deprecated too late for that window
  keeps its old names, with the warning, until `2.0.0`.
- `removed_in` in `meta/variable_renames.yml` and the state below give the
  release for each name. The changelog lists a family under "Deprecated" when it
  moves and under "Removed" in the major release that drops the old names.
- `internal` variables are not part of the contract. They are renamed with
  their family and get the same warning, but no window is promised for them.

## Adding or renaming a variable

A new variable starts with `workstation_`; the tests refuse one that does not.
To rename a variable again later:

1. In `defaults/main.yml`, rename the key and keep its value.
2. Rename it in `meta/argument_specs.yml`, in every task and template, and in
   the docs, tests and `docs/reference-annotations.yml`.
3. Add an entry to `meta/variable_renames.yml` with the family,
   `deprecated_in` (the next minor release) and `removed_in`.
4. Set its row below to `renamed`, regenerate `docs/reference.md`
   (`make reference` or the `tools` job artifact) and add a "Deprecated" entry
   to the changelog.

`tests/test_variable_names.py` checks steps 1 to 4, and
`tests/variable_names/play-fixture.yml` (config-validation job) checks the
precedence, the carried-over value and the warnings.

## Mapping

States: **scoped** already had its collection-scoped name; **renamed** both
names work now, the old one is deprecated since 0.2.0 and removed in 1.0.0.
No variable is left in the earlier **planned** state.

### developer_workstation

| Current name | Collection-scoped name | Stability | State |
| --- | --- | --- | --- |
| `dev_user` | `workstation_dev_user` | supported | renamed |
| `dev_user_home` | `workstation_dev_user_home` | supported | renamed |
| `dev_users` | `workstation_dev_users` | supported | renamed |
| `workstation_user_linger` | `workstation_user_linger` | supported | scoped |
| `earlyoom_mem_percent` | `workstation_earlyoom_mem_percent` | supported | renamed |
| `earlyoom_swap_percent` | `workstation_earlyoom_swap_percent` | supported | renamed |
| `earlyoom_report_interval` | `workstation_earlyoom_report_interval` | supported | renamed |
| `earlyoom_prefer_regex` | `workstation_earlyoom_prefer_regex` | supported | renamed |
| `earlyoom_avoid_regex` | `workstation_earlyoom_avoid_regex` | supported | renamed |
| `workstation_timezone` | `workstation_timezone` | supported | scoped |
| `keyboard_manage` | `workstation_keyboard_manage` | supported | renamed |
| `keyboard_layout` | `workstation_keyboard_layout` | supported | renamed |
| `keyboard_model` | `workstation_keyboard_model` | supported | renamed |
| `keyboard_variant` | `workstation_keyboard_variant` | supported | renamed |
| `keyboard_options` | `workstation_keyboard_options` | supported | renamed |
| `locale_manage` | `workstation_locale_manage` | supported | renamed |
| `locale_lang` | `workstation_locale_lang` | supported | renamed |
| `locale_extra` | `workstation_locale_extra` | supported | renamed |
| `accessibility_packages` | `workstation_accessibility_packages` | supported | renamed |
| `developer_workstation_local_vars_file` | `workstation_local_vars_file` | supported | renamed |
| `workstation_user_systemd_masked_units` | `workstation_user_systemd_masked_units` | supported | scoped |
| `workstation_system_masked_units` | `workstation_system_masked_units` | supported | scoped |
| `workstation_removed_paths` | `workstation_removed_paths` | supported | scoped |
| `workstation_user_git_timers` | `workstation_user_git_timers` | supported | scoped |
| `workstation_user_git_tools_root` | `workstation_user_git_tools_root` | supported | scoped |
| `workstation_user_timer_drift_check` | `workstation_user_timer_drift_check` | supported | scoped |
| `workstation_system_unit_dir` | `workstation_system_unit_dir` | supported | scoped |
| `workstation_profile` | `workstation_profile` | supported | scoped |
| `workstation_capabilities` | `workstation_capabilities` | supported | scoped |
| `preferred_editor` | `workstation_preferred_editor` | supported | renamed |
| `coder_cli_enabled` | `workstation_coder_cli_enabled` | supported | renamed |
| `cloud_clis_enabled` | `workstation_cloud_clis_enabled` | supported | renamed |
| `thin_client_playwright_enabled` | `workstation_thin_client_playwright_enabled` | supported | renamed |
| `missionctl_enabled` | `workstation_missionctl_enabled` | supported | renamed |
| `missionctl_install_url` | `workstation_missionctl_install_url` | private-hook | renamed |
| `missionctl_install_sha256` | `workstation_missionctl_install_sha256` | supported | renamed |
| `missionctl_install_path` | `workstation_missionctl_install_path` | supported | renamed |
| `catalog_tools_enabled` | `workstation_catalog_tools_enabled` | supported | renamed |
| `catalog_tools_install_url` | `workstation_catalog_tools_install_url` | private-hook | renamed |
| `catalog_tools_install_sha256` | `workstation_catalog_tools_install_sha256` | supported | renamed |
| `catalog_tools_install_path` | `workstation_catalog_tools_install_path` | supported | renamed |
| `catalog_tools_diagnostics_checks_path` | `workstation_catalog_tools_diagnostics_checks_path` | supported | renamed |
| `catalog_tools_diagnostics_services` | `workstation_catalog_tools_diagnostics_services` | supported | renamed |
| `catalog_tools_diagnostics_disk_paths` | `workstation_catalog_tools_diagnostics_disk_paths` | supported | renamed |
| `catalog_tools_diagnostics_min_free_mib` | `workstation_catalog_tools_diagnostics_min_free_mib` | supported | renamed |
| `catalog_tools_diagnostics_stale_after_days` | `workstation_catalog_tools_diagnostics_stale_after_days` | supported | renamed |
| `catalog_tools_gpu_status_enabled` | `workstation_catalog_tools_gpu_status_enabled` | supported | renamed |
| `catalog_tools_gpu_status_command_path` | `workstation_catalog_tools_gpu_status_command_path` | supported | renamed |
| `coder_deployment_url` | `workstation_coder_deployment_url` | private-hook | renamed |
| `coder_cli_install_script_url` | `workstation_coder_cli_install_script_url` | supported | renamed |
| `coder_cli_buildinfo_url` | `workstation_coder_cli_buildinfo_url` | supported | renamed |
| `github_api_token` | `workstation_github_api_token` | supported | renamed |
| `latest_github_repositories` | `workstation_latest_github_repositories` | supported | renamed |
| `latest_github_release_tag_prefixes` | `workstation_latest_github_release_tag_prefixes` | supported | renamed |
| `bitwarden_desktop_enabled` | `workstation_bitwarden_desktop_enabled` | supported | renamed |
| `slack_desktop_enabled` | `workstation_slack_desktop_enabled` | supported | renamed |
| `slack_desktop_snap_channel` | `workstation_slack_desktop_snap_channel` | supported | renamed |
| `slack_desktop_snap_id` | `workstation_slack_desktop_snap_id` | supported | renamed |
| `workstation_flatpak_flathub_remote` | `workstation_flatpak_flathub_remote` | supported | scoped |
| `workstation_flatpak_flathub_url` | `workstation_flatpak_flathub_url` | supported | scoped |
| `jellyfin_desktop_enabled` | `workstation_jellyfin_desktop_enabled` | supported | renamed |
| `jellyfin_desktop_flatpak_id` | `workstation_jellyfin_desktop_flatpak_id` | supported | renamed |
| `jellyfin_desktop_flatpak_ref` | `workstation_jellyfin_desktop_flatpak_ref` | supported | renamed |
| `jellyfin_web_url` | `workstation_jellyfin_web_url` | supported | renamed |
| `jellyfin_web_desktop_entry` | `workstation_jellyfin_web_desktop_entry` | supported | renamed |
| `media_folder_enabled` | `workstation_media_folder_enabled` | supported | renamed |
| `media_folder_name` | `workstation_media_folder_name` | supported | renamed |
| `media_folder_web_domain` | `workstation_media_folder_web_domain` | supported | renamed |
| `media_folder_web_entries` | `workstation_media_folder_web_entries` | supported | renamed |
| `media_folder_desktop_dir` | `workstation_media_folder_desktop_dir` | supported | renamed |
| `media_folder_flatpak_exports` | `workstation_media_folder_flatpak_exports` | supported | renamed |
| `media_folder_gnome_shell` | `workstation_media_folder_gnome_shell` | supported | renamed |
| `media_folder_dconf_profile` | `workstation_media_folder_dconf_profile` | supported | renamed |
| `media_folder_dconf_file` | `workstation_media_folder_dconf_file` | supported | renamed |
| `media_folder_check_helper` | `workstation_media_folder_check_helper` | supported | renamed |
| `bitwarden_browser_extensions_enabled` | `workstation_bitwarden_browser_extensions_enabled` | supported | renamed |
| `bitwarden_chromium_extension_targets` | `workstation_bitwarden_chromium_extension_targets` | supported | renamed |
| `chromium_removed_extensions` | `workstation_chromium_removed_extensions` | supported | renamed |
| `latest_release_skip_disabled_sources` | `workstation_latest_release_skip_disabled_sources` | supported | renamed |
| `latest_release_contracts` | `workstation_latest_release_contracts` | internal | renamed |
| `workstation_application_contracts` | `workstation_application_contracts` | internal | scoped |
| `workstation_update_transaction_tags` | `workstation_update_transaction_tags` | internal | scoped |
| `workstation_update_ring` | `workstation_update_ring` | supported | scoped |
| `workstation_update_ring_min_age_seconds` | `workstation_update_ring_min_age_seconds` | supported | scoped |
| `workstation_update_ring_randomized_delay_seconds` | `workstation_update_ring_randomized_delay_seconds` | supported | scoped |
| `workstation_update_state_dir` | `workstation_update_state_dir` | internal | scoped |
| `workstation_update_artifact_cache_dir` | `workstation_update_artifact_cache_dir` | internal | scoped |
| `workstation_update_manifest_path` | `workstation_update_manifest_path` | internal | scoped |
| `workstation_update_summary_dir` | `workstation_update_summary_dir` | supported | scoped |
| `workstation_update_sbom_path` | `workstation_update_sbom_path` | internal | scoped |
| `workstation_update_snapshot_retention` | `workstation_update_snapshot_retention` | supported | scoped |
| `workstation_update_snapshot_keep` | `workstation_update_snapshot_keep` | supported | scoped |
| `workstation_update_cache_retention_days` | `workstation_update_cache_retention_days` | supported | scoped |
| `workstation_update_quarantine_seconds` | `workstation_update_quarantine_seconds` | supported | scoped |
| `workstation_update_healthcheck_enabled` | `workstation_update_healthcheck_enabled` | supported | scoped |
| `workstation_update_sbom_enabled` | `workstation_update_sbom_enabled` | supported | scoped |
| `workstation_update_managed_paths` | `workstation_update_managed_paths` | supported | scoped |
| `workstation_update_non_removable_paths` | `workstation_update_non_removable_paths` | internal | scoped |
| `catalog_integrity_mode` | `workstation_catalog_integrity_mode` | supported | renamed |
| `catalog_signing_key_fingerprint` | `workstation_catalog_signing_key_fingerprint` | supported | renamed |
| `science_python_venv` | `workstation_science_python_venv` | supported | renamed |
| `science_python_packages` | `workstation_science_python_packages` | supported | renamed |
| `science_python_upgrade_packages` | `workstation_science_python_upgrade_packages` | supported | renamed |
| `science_python_pip_extra_args` | `workstation_science_python_pip_extra_args` | supported | renamed |
| `pipx_repair_python` | `workstation_pipx_repair_python` | supported | renamed |
| `npm_global_prefix` | `workstation_npm_global_prefix` | supported | renamed |
| `npm_global_executable` | `workstation_npm_global_executable` | supported | renamed |
| `npm_global_packages` | `workstation_npm_global_packages` | supported | renamed |
| `npm_global_command_links` | `workstation_npm_global_command_links` | internal | renamed |
| `ai_assistant_packages` | `workstation_ai_assistant_packages` | supported | renamed |
| `ai_assistant_command_links` | `workstation_ai_assistant_command_links` | internal | renamed |
| `codex_standalone_enabled` | `workstation_codex_standalone_enabled` | supported | renamed |
| `codex_standalone_release` | `workstation_codex_standalone_release` | supported | renamed |
| `codex_standalone_install_dir` | `workstation_codex_standalone_install_dir` | supported | renamed |
| `codex_standalone_home_dir` | `workstation_codex_standalone_home_dir` | supported | renamed |
| `claude_native_enabled` | `workstation_claude_native_enabled` | supported | renamed |
| `claude_native_users` | `workstation_claude_native_users` | supported | renamed |
| `claude_native_release_base_url` | `workstation_claude_native_release_base_url` | internal | renamed |
| `claude_native_release_key_file` | `workstation_claude_native_release_key_file` | internal | renamed |
| `claude_native_release_key_fingerprint` | `workstation_claude_native_release_key_fingerprint` | internal | renamed |
| `claude_native_release_cache_dir` | `workstation_claude_native_release_cache_dir` | internal | renamed |
| `claude_native_platform_map` | `workstation_claude_native_platform_map` | internal | renamed |
| `claude_native_channel` | `workstation_claude_native_channel` | supported | renamed |
| `claude_retired_user_launchers` | `workstation_claude_retired_user_launchers` | internal | renamed |
| `claude_retired_system_launchers` | `workstation_claude_retired_system_launchers` | internal | renamed |
| `m365_cli_packages` | `workstation_m365_cli_packages` | supported | renamed |
| `m365_cli_command_links` | `workstation_m365_cli_command_links` | internal | renamed |
| `workstation_update_rollback_excluded_paths` | `workstation_update_rollback_excluded_paths` | internal | scoped |
| `qwen_provider_enabled` | `workstation_qwen_provider_enabled` | private-hook | renamed |
| `qwen_provider_secret_command` | `workstation_qwen_provider_secret_command` | private-hook | renamed |
| `qwen_provider_base_url` | `workstation_qwen_provider_base_url` | private-hook | renamed |
| `qwen_provider_model` | `workstation_qwen_provider_model` | private-hook | renamed |
| `apt_upgrade_enabled` | `workstation_apt_upgrade_enabled` | supported | renamed |
| `nodesource_key_fingerprint` | `workstation_nodesource_key_fingerprint` | supported | renamed |
| `openziti_key_fingerprint` | `workstation_openziti_key_fingerprint` | supported | renamed |
| `apt_keyring_staging_dir` | `workstation_apt_keyring_staging_dir` | internal | renamed |
| `apt_fallback_release_by_distribution` | `workstation_apt_fallback_release_by_distribution` | supported | renamed |
| `apt_fallback_release` | `workstation_apt_fallback_release` | supported | renamed |
| `apt_vendor_family` | `workstation_apt_vendor_family` | supported | renamed |
| `apt_vendor_repos` | `workstation_apt_vendor_repos` | supported | renamed |
| `apt_packages_not_in_distribution` | `workstation_apt_packages_not_in_distribution` | supported | renamed |
| `apt_packages_excluded` | `workstation_apt_packages_excluded` | supported | renamed |
| `user_dotfiles_repo` | `workstation_user_dotfiles_repo` | private-hook | renamed |
| `chezmoi_user_name` | `workstation_chezmoi_user_name` | supported | renamed |
| `chezmoi_user_email` | `workstation_chezmoi_user_email` | supported | renamed |
| `chezmoi_editor` | `workstation_chezmoi_editor` | supported | renamed |
| `user_dotfiles_apply` | `workstation_user_dotfiles_apply` | supported | renamed |
| `user_dotfiles_review_argv` | `workstation_user_dotfiles_review_argv` | private-hook | renamed |
| `ansible_pull_repo` | `workstation_ansible_pull_repo` | supported | renamed |
| `ansible_pull_branch` | `workstation_ansible_pull_branch` | supported | renamed |
| `ansible_pull_playbook` | `workstation_ansible_pull_playbook` | supported | renamed |
| `ansible_pull_dir` | `workstation_ansible_pull_dir` | supported | renamed |
| `ansible_pull_extra_vars` | `workstation_ansible_pull_extra_vars` | supported | renamed |
| `ansible_pull_force_on_update_failure` | `workstation_ansible_pull_force_on_update_failure` | supported | renamed |
| `ansible_pull_credentials_file` | `workstation_ansible_pull_credentials_file` | supported | renamed |
| `ansible_pull_verify_commit` | `workstation_ansible_pull_verify_commit` | supported | renamed |
| `workstation_ansible_pull_memory_high` | `workstation_ansible_pull_memory_high` | supported | scoped |
| `ansible_pull_poll_enabled` | `workstation_ansible_pull_poll_enabled` | supported | renamed |
| `ansible_pull_poll_schedule` | `workstation_ansible_pull_poll_schedule` | supported | renamed |
| `ansible_pull_state_dir` | `workstation_ansible_pull_state_dir` | internal | renamed |
| `authd_archive_distribution` | `workstation_authd_archive_distribution` | supported | renamed |
| `authd_archive_key_fingerprint` | `workstation_authd_archive_key_fingerprint` | supported | renamed |
| `authd_archive_key_url` | `workstation_authd_archive_key_url` | supported | renamed |
| `authd_archive_key_asc_path` | `workstation_authd_archive_key_asc_path` | internal | renamed |
| `authd_archive_keyring_path` | `workstation_authd_archive_keyring_path` | internal | renamed |
| `authd_archive_repo_url` | `workstation_authd_archive_repo_url` | supported | renamed |
| `logrotate_maxsize` | `workstation_logrotate_maxsize` | supported | renamed |
| `logrotate_rotate_count` | `workstation_logrotate_rotate_count` | supported | renamed |
| `logrotate_ziti_maxsize` | `workstation_logrotate_ziti_maxsize` | supported | renamed |
| `rsyslog_ratelimit_interval` | `workstation_rsyslog_ratelimit_interval` | supported | renamed |
| `rsyslog_ratelimit_burst` | `workstation_rsyslog_ratelimit_burst` | supported | renamed |
| `weechat_enabled` | `workstation_weechat_enabled` | supported | renamed |
| `weechat_teams_enabled` | `workstation_weechat_teams_enabled` | supported | renamed |
| `weechat_teams_client_id` | `workstation_weechat_teams_client_id` | private-hook | renamed |
| `system_tuning_enabled` | `workstation_system_tuning_enabled` | supported | renamed |
| `swap_size_gb` | `workstation_swap_size_gb` | supported | renamed |
| `zram_swap_enabled` | `workstation_zram_swap_enabled` | supported | renamed |
| `zram_swap_size_expression` | `workstation_zram_swap_size_expression` | supported | renamed |
| `zram_swap_algorithm` | `workstation_zram_swap_algorithm` | supported | renamed |
| `zram_swap_priority` | `workstation_zram_swap_priority` | supported | renamed |
| `vm_swappiness` | `workstation_vm_swappiness` | supported | renamed |
| `vm_page_cluster` | `workstation_vm_page_cluster` | supported | renamed |
| `browser_memory_cap_enabled` | `workstation_browser_memory_cap_enabled` | supported | renamed |
| `browser_memory_cap_slice` | `workstation_browser_memory_cap_slice` | supported | renamed |
| `browser_memory_cap_browsers` | `workstation_browser_memory_cap_browsers` | supported | renamed |
| `entra_id_enabled` | `workstation_entra_id_enabled` | supported | renamed |
| `keycloak_sso_enabled` | `workstation_keycloak_sso_enabled` | supported | renamed |
| `keycloak_host` | `workstation_keycloak_host` | private-hook | renamed |
| `keycloak_realm` | `workstation_keycloak_realm` | private-hook | renamed |
| `keycloak_desktop_client_id` | `workstation_keycloak_desktop_client_id` | private-hook | renamed |
| `keycloak_allowed_users` | `workstation_keycloak_allowed_users` | private-hook | renamed |
| `ziti_enabled` | `workstation_ziti_enabled` | supported | renamed |
| `ziti_service_name` | `workstation_ziti_service_name` | supported | renamed |
| `ziti_manage_service` | `workstation_ziti_manage_service` | supported | renamed |
| `ziti_oidc_provider` | `workstation_ziti_oidc_provider` | private-hook | renamed |
| `ziti_etc_hosts_pins` | `workstation_ziti_etc_hosts_pins` | private-hook | renamed |
| `ziti_intercept_domains` | `workstation_ziti_intercept_domains` | private-hook | renamed |
| `ziti_pin_lifecycle_enabled` | `workstation_ziti_pin_lifecycle_enabled` | supported | renamed |
| `ziti_pin_resolver` | `workstation_ziti_pin_resolver` | supported | renamed |
| `ziti_pin_wait` | `workstation_ziti_pin_wait` | supported | renamed |
| `ziti_pin_script_path` | `workstation_ziti_pin_script_path` | internal | renamed |
| `ziti_pin_env_path` | `workstation_ziti_pin_env_path` | internal | renamed |
| `ziti_health_check_enabled` | `workstation_ziti_health_check_enabled` | supported | renamed |
| `ziti_health_check_interval` | `workstation_ziti_health_check_interval` | supported | renamed |
| `ziti_health_check_identities` | `workstation_ziti_health_check_identities` | private-hook | renamed |
| `ziti_health_check_probe_hosts` | `workstation_ziti_health_check_probe_hosts` | private-hook | renamed |
| `ziti_health_check_grace` | `workstation_ziti_health_check_grace` | supported | renamed |
| `ziti_health_check_min_interval` | `workstation_ziti_health_check_min_interval` | supported | renamed |
| `ziti_health_check_timeout` | `workstation_ziti_health_check_timeout` | supported | renamed |
| `workstation_ziti_health_check_auth_restart` | `workstation_ziti_health_check_auth_restart` | supported | scoped |
| `workstation_ziti_health_check_auth_grace` | `workstation_ziti_health_check_auth_grace` | supported | scoped |
| `ziti_health_check_tunnel_bin` | `workstation_ziti_health_check_tunnel_bin` | supported | renamed |
| `ziti_health_check_script_path` | `workstation_ziti_health_check_script_path` | internal | renamed |
| `hypersystem_desktop_enabled` | `workstation_hypersystem_desktop_enabled` | supported | renamed |
| `hypersystem_desktop_catalog_src` | `workstation_hypersystem_desktop_catalog_src` | private-hook | renamed |
| `hypersystem_desktop_catalog_sha256` | `workstation_hypersystem_desktop_catalog_sha256` | supported | renamed |
| `hypersystem_desktop_catalog_headers` | `workstation_hypersystem_desktop_catalog_headers` | private-hook | renamed |
| `hypersystem_desktop_catalog_timeout` | `workstation_hypersystem_desktop_catalog_timeout` | supported | renamed |
| `hypersystem_desktop_catalog_prefiltered` | `workstation_hypersystem_desktop_catalog_prefiltered` | supported | renamed |
| `hypersystem_desktop_apps` | `workstation_hypersystem_desktop_apps` | supported | renamed |
| `hypersystem_desktop_catalog_strict` | `workstation_hypersystem_desktop_catalog_strict` | supported | renamed |
| `hypersystem_desktop_roles` | `workstation_hypersystem_desktop_roles` | private-hook | renamed |
| `hypersystem_desktop_statuses` | `workstation_hypersystem_desktop_statuses` | supported | renamed |
| `hypersystem_desktop_allow_empty` | `workstation_hypersystem_desktop_allow_empty` | supported | renamed |
| `hypersystem_desktop_local_apps` | `workstation_hypersystem_desktop_local_apps` | supported | renamed |
| `hypersystem_desktop_require_ziti` | `workstation_hypersystem_desktop_require_ziti` | supported | renamed |
| `hypersystem_desktop_ziti_dns_ip_range` | `workstation_hypersystem_desktop_ziti_dns_ip_range` | supported | renamed |
| `hypersystem_desktop_ziti_identity_name` | `workstation_hypersystem_desktop_ziti_identity_name` | private-hook | renamed |
| `hypersystem_desktop_ziti_enrollment_jwt` | `workstation_hypersystem_desktop_ziti_enrollment_jwt` | private-hook | renamed |
| `hypersystem_desktop_ziti_identity_dir` | `workstation_hypersystem_desktop_ziti_identity_dir` | supported | renamed |
| `hypersystem_desktop_ziti_group` | `workstation_hypersystem_desktop_ziti_group` | supported | renamed |
| `hypersystem_desktop_ziti_tunnel_command` | `workstation_hypersystem_desktop_ziti_tunnel_command` | supported | renamed |
| `hypersystem_desktop_ziti_services` | `workstation_hypersystem_desktop_ziti_services` | private-hook | renamed |
| `hypersystem_desktop_ziti_require_services` | `workstation_hypersystem_desktop_ziti_require_services` | supported | renamed |
| `hypersystem_desktop_ziti_service_wait` | `workstation_hypersystem_desktop_ziti_service_wait` | supported | renamed |
| `hypersystem_desktop_browser` | `workstation_hypersystem_desktop_browser` | supported | renamed |
| `hypersystem_desktop_install_browser` | `workstation_hypersystem_desktop_install_browser` | supported | renamed |
| `hypersystem_desktop_browser_targets` | `workstation_hypersystem_desktop_browser_targets` | supported | renamed |
| `hypersystem_desktop_policy_file_name` | `workstation_hypersystem_desktop_policy_file_name` | supported | renamed |
| `hypersystem_desktop_config_dir` | `workstation_hypersystem_desktop_config_dir` | supported | renamed |
| `hypersystem_desktop_helper_path` | `workstation_hypersystem_desktop_helper_path` | supported | renamed |
| `hypersystem_desktop_applications_dir` | `workstation_hypersystem_desktop_applications_dir` | supported | renamed |
| `hypersystem_desktop_ssh_config_path` | `workstation_hypersystem_desktop_ssh_config_path` | supported | renamed |
| `hypersystem_desktop_suite_name` | `workstation_hypersystem_desktop_suite_name` | supported | renamed |
| `hypersystem_desktop_icon_map` | `workstation_hypersystem_desktop_icon_map` | supported | renamed |
| `hypersystem_desktop_default_icon` | `workstation_hypersystem_desktop_default_icon` | supported | renamed |
| `hypersystem_desktop_hyperharness_enabled` | `workstation_hypersystem_desktop_hyperharness_enabled` | supported | renamed |
| `hypersystem_desktop_hyperharness_install_argv` | `workstation_hypersystem_desktop_hyperharness_install_argv` | private-hook | renamed |
| `hypersystem_desktop_hyperharness_creates` | `workstation_hypersystem_desktop_hyperharness_creates` | supported | renamed |
| `custom_ca_certificates` | `workstation_custom_ca_certificates` | private-hook | renamed |
| `custom_ca_bundle_path` | `workstation_custom_ca_bundle_path` | supported | renamed |
| `workspace_git_auth_helper_enabled` | `workstation_workspace_git_auth_helper_enabled` | supported | renamed |
| `workspace_git_host` | `workstation_workspace_git_host` | private-hook | renamed |
| `workspace_external_auth_provider` | `workstation_workspace_external_auth_provider` | private-hook | renamed |
| `workspace_external_auth_binary` | `workstation_workspace_external_auth_binary` | supported | renamed |
| `workspace_git_auth_username` | `workstation_workspace_git_auth_username` | supported | renamed |
| `workspace_login_env` | `workstation_workspace_login_env` | supported | renamed |
| `workspace_login_env_unset` | `workstation_workspace_login_env_unset` | supported | renamed |
| `workspace_git_auth_helper_script_path` | `workstation_workspace_git_auth_helper_script_path` | internal | renamed |
| `workspace_login_env_config_path` | `workstation_workspace_login_env_config_path` | internal | renamed |
| `workspace_legacy_git_auth_helper_script_path` | `workstation_workspace_legacy_git_auth_helper_script_path` | internal | renamed |
| `workspace_legacy_login_env_config_path` | `workstation_workspace_legacy_login_env_config_path` | internal | renamed |
| `display_config_enabled` | `workstation_display_config_enabled` | supported | renamed |
| `t460_console_diagnostics_enabled` | `workstation_t460_console_diagnostics_enabled` | supported | renamed |
| `t460_console_status_path` | `workstation_t460_console_status_path` | internal | renamed |
| `t460_fbcon_horizontal_enabled` | `workstation_t460_fbcon_horizontal_enabled` | experimental | renamed |
| `t460_fbcon_kernel_parameter` | `workstation_t460_fbcon_kernel_parameter` | experimental | renamed |
| `t460_fbcon_video_args` | `workstation_t460_fbcon_video_args` | experimental | renamed |
| `t460_fbcon_cmdline_path` | `workstation_t460_fbcon_cmdline_path` | experimental | renamed |
| `console_tuning_enabled` | `workstation_console_tuning_enabled` | supported | renamed |
| `console_tuning_fill_framebuffer` | `workstation_console_tuning_fill_framebuffer` | supported | renamed |
| `console_tuning_font` | `workstation_console_tuning_font` | supported | renamed |
| `console_tuning_palette` | `workstation_console_tuning_palette` | supported | renamed |
| `console_tuning_ttys` | `workstation_console_tuning_ttys` | supported | renamed |
| `console_tuning_wait_seconds` | `workstation_console_tuning_wait_seconds` | supported | renamed |
| `console_tuning_settle_seconds` | `workstation_console_tuning_settle_seconds` | supported | renamed |
| `console_tuning_manage_console_setup` | `workstation_console_tuning_manage_console_setup` | supported | renamed |
| `console_tuning_install_packages` | `workstation_console_tuning_install_packages` | supported | renamed |
| `console_tuning_packages` | `workstation_console_tuning_packages` | supported | renamed |
| `console_tuning_extra_packages` | `workstation_console_tuning_extra_packages` | supported | renamed |
| `console_tuning_apply_now` | `workstation_console_tuning_apply_now` | supported | renamed |
| `console_tuning_script_path` | `workstation_console_tuning_script_path` | internal | renamed |
| `console_tuning_status_path` | `workstation_console_tuning_status_path` | internal | renamed |
| `console_tuning_config_path` | `workstation_console_tuning_config_path` | internal | renamed |
| `tmp_hygiene_enabled` | `workstation_tmp_hygiene_enabled` | supported | renamed |
| `tmp_hygiene_max_age` | `workstation_tmp_hygiene_max_age` | supported | renamed |
| `tmp_hygiene_pressure_enabled` | `workstation_tmp_hygiene_pressure_enabled` | supported | renamed |
| `tmp_hygiene_pressure_threshold` | `workstation_tmp_hygiene_pressure_threshold` | supported | renamed |
| `tmp_hygiene_pressure_inode_threshold` | `workstation_tmp_hygiene_pressure_inode_threshold` | supported | renamed |
| `workstation_tmp_hygiene_pressure_user_enabled` | `workstation_tmp_hygiene_pressure_user_enabled` | supported | scoped |
| `workstation_tmp_hygiene_pressure_user_threshold` | `workstation_tmp_hygiene_pressure_user_threshold` | supported | scoped |
| `workstation_tmp_hygiene_user_quota_percent` | `workstation_tmp_hygiene_user_quota_percent` | supported | scoped |
| `tmp_hygiene_pressure_age` | `workstation_tmp_hygiene_pressure_age` | supported | renamed |
| `tmp_hygiene_pressure_interval` | `workstation_tmp_hygiene_pressure_interval` | supported | renamed |
| `tmp_hygiene_exclusions` | `workstation_tmp_hygiene_exclusions` | supported | renamed |
| `tmp_hygiene_extra_exclusions` | `workstation_tmp_hygiene_extra_exclusions` | supported | renamed |
| `tmp_hygiene_short_age_paths` | `workstation_tmp_hygiene_short_age_paths` | supported | renamed |
| `tmp_hygiene_short_age` | `workstation_tmp_hygiene_short_age` | supported | renamed |
| `tmp_hygiene_short_age_interval` | `workstation_tmp_hygiene_short_age_interval` | supported | renamed |
| `tmp_hygiene_short_age_config_path` | `workstation_tmp_hygiene_short_age_config_path` | internal | renamed |
| `tmp_hygiene_tmpfiles_path` | `workstation_tmp_hygiene_tmpfiles_path` | supported | renamed |
| `tmp_hygiene_pressure_script_path` | `workstation_tmp_hygiene_pressure_script_path` | supported | renamed |
| `tmp_hygiene_pressure_config_path` | `workstation_tmp_hygiene_pressure_config_path` | supported | renamed |
| `tmp_hygiene_nr_inodes` | `workstation_tmp_hygiene_nr_inodes` | supported | renamed |
| `tmp_hygiene_nr_inodes_dropin_path` | `workstation_tmp_hygiene_nr_inodes_dropin_path` | supported | renamed |
| `agent_cpu_policy_enabled` | `workstation_agent_cpu_policy_enabled` | supported | renamed |
| `agent_cpu_policy_quota` | `workstation_agent_cpu_policy_quota` | supported | renamed |
| `agent_cpu_policy_share_percent` | `workstation_agent_cpu_policy_share_percent` | supported | renamed |
| `agent_cpu_policy_reserve_cpus` | `workstation_agent_cpu_policy_reserve_cpus` | supported | renamed |
| `agent_cpu_policy_split_across_users` | `workstation_agent_cpu_policy_split_across_users` | supported | renamed |
| `agent_cpu_policy_min_quota_percent` | `workstation_agent_cpu_policy_min_quota_percent` | supported | renamed |
| `agent_cpu_policy_weight` | `workstation_agent_cpu_policy_weight` | supported | renamed |
| `agent_cpu_policy_wrapped_commands` | `workstation_agent_cpu_policy_wrapped_commands` | supported | renamed |
| `agent_cpu_policy_slice` | `workstation_agent_cpu_policy_slice` | supported | renamed |
| `agent_cpu_policy_slice_path` | `workstation_agent_cpu_policy_slice_path` | supported | renamed |
| `agent_cpu_policy_runner_path` | `workstation_agent_cpu_policy_runner_path` | supported | renamed |
| `agent_cpu_policy_bench_path` | `workstation_agent_cpu_policy_bench_path` | supported | renamed |
| `agent_cpu_policy_shell_path` | `workstation_agent_cpu_policy_shell_path` | supported | renamed |
| `minimal_desktop_enabled` | `workstation_minimal_desktop_enabled` | supported | renamed |
| `minimal_desktop_autologin` | `workstation_minimal_desktop_autologin` | supported | renamed |
| `minimal_desktop_firefox_tweaks` | `workstation_minimal_desktop_firefox_tweaks` | supported | renamed |
| `minimal_desktop_idle_lock_minutes` | `workstation_minimal_desktop_idle_lock_minutes` | supported | renamed |
| `minimal_desktop_screen_lock` | `workstation_minimal_desktop_screen_lock` | supported | renamed |
| `minimal_desktop_greeter` | `workstation_minimal_desktop_greeter` | supported | renamed |
| `minimal_desktop_greeter_effective` | `workstation_minimal_desktop_greeter_effective` | internal | renamed |
| `minimal_desktop_xorg_accel_method` | `workstation_minimal_desktop_xorg_accel_method` | experimental | renamed |
| `minimal_desktop_xorg_auto_add_gpu` | `workstation_minimal_desktop_xorg_auto_add_gpu` | experimental | renamed |
| `minimal_desktop_xorg_preferred_modes` | `workstation_minimal_desktop_xorg_preferred_modes` | experimental | renamed |
| `minimal_desktop_xorg_gdb_trace` | `workstation_minimal_desktop_xorg_gdb_trace` | experimental | renamed |
| `minimal_desktop_integrity_enabled` | `workstation_minimal_desktop_integrity_enabled` | supported | renamed |
| `minimal_desktop_integrity_interval` | `workstation_minimal_desktop_integrity_interval` | supported | renamed |
| `minimal_desktop_integrity_packages` | `workstation_minimal_desktop_integrity_packages` | supported | renamed |
| `minimal_desktop_lightdm_minimum_vt` | `workstation_minimal_desktop_lightdm_minimum_vt` | supported | renamed |
| `minimal_desktop_lightdm_vtswitch_wrapper` | `workstation_minimal_desktop_lightdm_vtswitch_wrapper` | supported | renamed |
| `minimal_desktop_lightdm_remove_dropins` | `workstation_minimal_desktop_lightdm_remove_dropins` | supported | renamed |
| `minimal_desktop_lightdm_restart_sec` | `workstation_minimal_desktop_lightdm_restart_sec` | supported | renamed |
| `minimal_desktop_lightdm_start_limit_interval_sec` | `workstation_minimal_desktop_lightdm_start_limit_interval_sec` | supported | renamed |
| `minimal_desktop_lightdm_start_limit_burst` | `workstation_minimal_desktop_lightdm_start_limit_burst` | supported | renamed |
| `minimal_desktop_pinned_vt_sessions` | `workstation_minimal_desktop_pinned_vt_sessions` | supported | renamed |
| `minimal_desktop_display_setup_enabled` | `workstation_minimal_desktop_display_setup_enabled` | supported | renamed |
| `minimal_desktop_display_outputs` | `workstation_minimal_desktop_display_outputs` | supported | renamed |
| `minimal_desktop_display_layout` | `workstation_minimal_desktop_display_layout` | supported | renamed |
| `minimal_desktop_touch_outputs` | `workstation_minimal_desktop_touch_outputs` | supported | renamed |
| `minimal_desktop_tint2_layout` | `workstation_minimal_desktop_tint2_layout` | supported | renamed |
| `workstation_minimal_desktop_tint2_launcher_apps` | `workstation_minimal_desktop_tint2_launcher_apps` | supported | scoped |
| `minimal_desktop_xdg_autostart_hidden` | `workstation_minimal_desktop_xdg_autostart_hidden` | supported | renamed |
| `focuspass_screenlock_enabled` | `workstation_focuspass_screenlock_enabled` | supported | renamed |
| `focuspass_screenlock_install_url` | `workstation_focuspass_screenlock_install_url` | private-hook | renamed |
| `focuspass_screenlock_install_sha256` | `workstation_focuspass_screenlock_install_sha256` | supported | renamed |
| `sunshine_enabled` | `workstation_sunshine_enabled` | supported | renamed |
| `sunshine_default_user` | `workstation_sunshine_default_user` | supported | renamed |
| `sunshine_default_pass` | `workstation_sunshine_default_pass` | supported | renamed |
| `vscode_extensions` | `workstation_vscode_extensions` | supported | renamed |
| `kiosk_target_url` | `workstation_kiosk_target_url` | private-hook | renamed |
| `firewall_enabled` | `workstation_firewall_enabled` | supported | renamed |
| `firewall_ssh_interfaces` | `workstation_firewall_ssh_interfaces` | supported | renamed |
| `firewall_mosh` | `workstation_firewall_mosh` | supported | renamed |
| `dns_over_tls_interfaces` | `workstation_dns_over_tls_interfaces` | supported | renamed |
| `dns_over_tls_servers` | `workstation_dns_over_tls_servers` | supported | renamed |
| `profile_cleanup_enabled` | `workstation_profile_cleanup_enabled` | supported | renamed |
| `profile_cleanup_days` | `workstation_profile_cleanup_days` | supported | renamed |
| `ubuntu_pro_token` | `workstation_ubuntu_pro_token` | supported | renamed |
| `fwupd_auto_apply` | `workstation_fwupd_auto_apply` | supported | renamed |
| `failed_sweep_webhook_url` | `workstation_failed_sweep_webhook_url` | private-hook | renamed |
| `aide_check_memory_high` | `workstation_aide_check_memory_high` | supported | renamed |
| `aide_check_memory_swap_max` | `workstation_aide_check_memory_swap_max` | supported | renamed |
| `pro_mimic_needrestart_auto` | `workstation_pro_mimic_needrestart_auto` | supported | renamed |
| `pro_mimic_needrestart_blacklist` | `workstation_pro_mimic_needrestart_blacklist` | supported | renamed |
| `pro_mimic_ssh_password_auth` | `workstation_pro_mimic_ssh_password_auth` | supported | renamed |
| `pro_mimic_cis_remediate` | `workstation_pro_mimic_cis_remediate` | experimental | renamed |
| `display_manager_mode` | `workstation_display_manager_mode` | supported | renamed |
| `pro_mimic_motd_news_enabled` | `workstation_pro_mimic_motd_news_enabled` | supported | renamed |
| `hardware_profile` | `workstation_hardware_profile` | supported | renamed |
| `hhtest_required_hostname` | `workstation_hhtest_required_hostname` | supported | renamed |
| `hhtest_enabled` | `workstation_hhtest_enabled` | supported | renamed |
| `hhtest_user` | `workstation_hhtest_user` | supported | renamed |
| `hhtest_uid` | `workstation_hhtest_uid` | supported | renamed |
| `hhtest_home` | `workstation_hhtest_home` | supported | renamed |
| `hhtest_authorized_keys` | `workstation_hhtest_authorized_keys` | private-hook | renamed |
| `hhtest_memory_max` | `workstation_hhtest_memory_max` | supported | renamed |
| `hhtest_memory_high` | `workstation_hhtest_memory_high` | supported | renamed |
| `hhtest_cpu_quota` | `workstation_hhtest_cpu_quota` | supported | renamed |
| `hhtest_cpu_weight` | `workstation_hhtest_cpu_weight` | supported | renamed |
| `hhtest_tasks_max` | `workstation_hhtest_tasks_max` | supported | renamed |
| `hhtest_cleanup_age_days` | `workstation_hhtest_cleanup_age_days` | supported | renamed |
| `hhtest_tools_dir` | `workstation_hhtest_tools_dir` | supported | renamed |
| `hhtest_tmux_release` | `workstation_hhtest_tmux_release` | supported | renamed |
| `hhtest_tmux_sha256` | `workstation_hhtest_tmux_sha256` | supported | renamed |
| `hhtest_playwright_browsers_path` | `workstation_hhtest_playwright_browsers_path` | supported | renamed |
| `litra_cli_enabled` | `workstation_litra_cli_enabled` | supported | renamed |
| `logitech_g604_enabled` | `workstation_logitech_g604_enabled` | supported | renamed |
| `logitech_g604_copy_button` | `workstation_logitech_g604_copy_button` | supported | renamed |
| `logitech_g604_paste_button` | `workstation_logitech_g604_paste_button` | supported | renamed |
| `logitech_g604_lightbar_keycode` | `workstation_logitech_g604_lightbar_keycode` | supported | renamed |
| `logitech_g604_desktop_prev_keycode` | `workstation_logitech_g604_desktop_prev_keycode` | supported | renamed |
| `logitech_g604_desktop_next_keycode` | `workstation_logitech_g604_desktop_next_keycode` | supported | renamed |
| `logitech_g604_back_keycode` | `workstation_logitech_g604_back_keycode` | supported | renamed |
| `logitech_g604_forward_keycode` | `workstation_logitech_g604_forward_keycode` | supported | renamed |
| `logitech_g604_onboard_buttons` | `workstation_logitech_g604_onboard_buttons` | supported | renamed |
| `logitech_g604_dpi` | `workstation_logitech_g604_dpi` | supported | renamed |
| `logitech_g604_mic_keycode` | `workstation_logitech_g604_mic_keycode` | supported | renamed |
| `logitech_g604_zone_keycode` | `workstation_logitech_g604_zone_keycode` | supported | renamed |
| `logitech_g604_screenshot_keycode` | `workstation_logitech_g604_screenshot_keycode` | supported | renamed |
| `logitech_g604_screenshot_command` | `workstation_logitech_g604_screenshot_command` | supported | renamed |
| `logitech_g604_lightbar_command` | `workstation_logitech_g604_lightbar_command` | supported | renamed |
| `samsung_tv_cli_enabled` | `workstation_samsung_tv_cli_enabled` | supported | renamed |
| `samsung_tv_key_vault` | `workstation_samsung_tv_key_vault` | private-hook | renamed |
| `samsung_tv_key_vault_secret` | `workstation_samsung_tv_key_vault_secret` | private-hook | renamed |
| `minimal_desktop_double_click_ms` | `workstation_minimal_desktop_double_click_ms` | supported | renamed |
| `i915_pcon_frl_444_enabled` | `workstation_i915_pcon_frl_444_enabled` | supported | renamed |
| `developer_workstation_cpu_max_perf_pct` | `workstation_cpu_max_perf_pct` | supported | renamed |
| `developer_workstation_cpu_thermal_log` | `workstation_cpu_thermal_log` | supported | renamed |
| `developer_workstation_intel_media_non_free` | `workstation_intel_media_non_free` | supported | renamed |
| `developer_workstation_browser_hw_video_decode` | `workstation_browser_hw_video_decode` | supported | renamed |
| `developer_workstation_browser_hw_decode_features` | `workstation_browser_hw_decode_features` | supported | renamed |
| `developer_workstation_mouse_debounce_ms` | `workstation_mouse_debounce_ms` | supported | renamed |
| `developer_workstation_mouse_debounce_buttons` | `workstation_mouse_debounce_buttons` | supported | renamed |
| `developer_workstation_mouse_debounce_devices` | `workstation_mouse_debounce_devices` | supported | renamed |
| `developer_workstation_crash_diagnostics` | `workstation_crash_diagnostics` | supported | renamed |
| `retired_modprobe_options` | `workstation_retired_modprobe_options` | internal | renamed |
| `console_video` | `workstation_console_video` | experimental | renamed |
| `console_video_dropin_path` | `workstation_console_video_dropin_path` | internal | renamed |
| `monitor_sleep_minutes` | `workstation_monitor_sleep_minutes` | supported | renamed |
| `monitor_sleep_console_dropin_path` | `workstation_monitor_sleep_console_dropin_path` | internal | renamed |
| `minimal_desktop_compositor_enabled` | `workstation_minimal_desktop_compositor_enabled` | supported | renamed |
| `logitech_g604_accel_speed` | `workstation_logitech_g604_accel_speed` | supported | renamed |
| `pointer_accel_products` | `workstation_pointer_accel_products` | supported | renamed |
| `pointer_accel_conf_path` | `workstation_pointer_accel_conf_path` | supported | renamed |
| `minimal_desktop_display_scale` | `workstation_minimal_desktop_display_scale` | supported | renamed |
| `minimal_desktop_display_broadcast_rgb` | `workstation_minimal_desktop_display_broadcast_rgb` | supported | renamed |
| `minimal_desktop_display_outputs_preferred` | `workstation_minimal_desktop_display_outputs_preferred` | supported | renamed |
| `minimal_desktop_display_guard` | `workstation_minimal_desktop_display_guard` | experimental | renamed |
| `minimal_desktop_display_guard_enabled` | `workstation_minimal_desktop_display_guard_enabled` | experimental | renamed |
| `streamstack_enabled` | `workstation_streamstack_enabled` | supported | renamed |
| `streamstack_source` | `workstation_streamstack_source` | supported | renamed |
| `streamstack_apt_release` | `workstation_streamstack_apt_release` | supported | renamed |
| `streamstack_apt_gitlab_host` | `workstation_streamstack_apt_gitlab_host` | supported | renamed |
| `streamstack_apt_project_id` | `workstation_streamstack_apt_project_id` | supported | renamed |
| `streamstack_apt_repo_url` | `workstation_streamstack_apt_repo_url` | supported | renamed |
| `streamstack_apt_keyring` | `workstation_streamstack_apt_keyring` | supported | renamed |
| `streamstack_apt_auth_file` | `workstation_streamstack_apt_auth_file` | supported | renamed |
| `streamstack_camera_video_nr` | `workstation_streamstack_camera_video_nr` | supported | renamed |
| `streamstack_camera_label` | `workstation_streamstack_camera_label` | supported | renamed |
| `streamstack_camera_card_label` | `workstation_streamstack_camera_card_label` | supported | renamed |
| `streamstack_camera_external` | `workstation_streamstack_camera_external` | supported | renamed |
| `streamstack_program_video_nr` | `workstation_streamstack_program_video_nr` | supported | renamed |
| `streamstack_program_label` | `workstation_streamstack_program_label` | supported | renamed |
| `streamstack_width` | `workstation_streamstack_width` | supported | renamed |
| `streamstack_height` | `workstation_streamstack_height` | supported | renamed |
| `streamstack_fps` | `workstation_streamstack_fps` | supported | renamed |
| `streamstack_canon_bridge` | `workstation_streamstack_canon_bridge` | supported | renamed |
| `streamstack_canon_bridge_command` | `workstation_streamstack_canon_bridge_command` | supported | renamed |
| `streamstack_canon_bridge_autostart` | `workstation_streamstack_canon_bridge_autostart` | supported | renamed |
| `streamstack_console_users` | `workstation_streamstack_console_users` | supported | renamed |
| `streamstack_voice_preset` | `workstation_streamstack_voice_preset` | supported | renamed |
| `streamstack_microphone` | `workstation_streamstack_microphone` | supported | renamed |
| `streamstack_auto_backend` | `workstation_streamstack_auto_backend` | supported | renamed |
| `streamstack_auto_model` | `workstation_streamstack_auto_model` | supported | renamed |
| `streamstack_auto_interval` | `workstation_streamstack_auto_interval` | supported | renamed |
| `streamstack_auto_ai_interval` | `workstation_streamstack_auto_ai_interval` | supported | renamed |
| `streamstack_auto_video` | `workstation_streamstack_auto_video` | supported | renamed |
| `streamstack_auto_audio` | `workstation_streamstack_auto_audio` | supported | renamed |
| `streamstack_auto_notify` | `workstation_streamstack_auto_notify` | supported | renamed |
| `streamstack_auto_autostart` | `workstation_streamstack_auto_autostart` | supported | renamed |
| `streamstack_lights_autostart` | `workstation_streamstack_lights_autostart` | supported | renamed |
| `streamstack_property` | `workstation_streamstack_property` | supported | renamed |
| `streamstack_latitude` | `workstation_streamstack_latitude` | supported | renamed |
| `streamstack_longitude` | `workstation_streamstack_longitude` | supported | renamed |
| `streamstack_tray_autostart` | `workstation_streamstack_tray_autostart` | supported | renamed |
| `streamstack_video_group_users` | `workstation_streamstack_video_group_users` | supported | renamed |
| `streamstack_camlink_usb_ids` | `workstation_streamstack_camlink_usb_ids` | supported | renamed |
| `streamstack_low_latency` | `workstation_streamstack_low_latency` | supported | renamed |
| `streamstack_audio_rate` | `workstation_streamstack_audio_rate` | supported | renamed |
| `streamstack_audio_quantum` | `workstation_streamstack_audio_quantum` | supported | renamed |
| `streamstack_audio_min_quantum` | `workstation_streamstack_audio_min_quantum` | supported | renamed |
| `streamstack_audio_max_quantum` | `workstation_streamstack_audio_max_quantum` | supported | renamed |
| `streamstack_audio_node_patterns` | `workstation_streamstack_audio_node_patterns` | supported | renamed |
| `streamstack_audio_exclusive` | `workstation_streamstack_audio_exclusive` | supported | renamed |
| `streamstack_audio_owner_users` | `workstation_streamstack_audio_owner_users` | supported | renamed |
| `streamstack_seat_guest_dropin` | `workstation_streamstack_seat_guest_dropin` | supported | renamed |
| `streamstack_seat_marker_dir` | `workstation_streamstack_seat_marker_dir` | supported | renamed |
| `streamstack_seat_guest_dropin_content` | `workstation_streamstack_seat_guest_dropin_content` | internal | renamed |
| `streamstack_audio_period_size` | `workstation_streamstack_audio_period_size` | supported | renamed |
| `streamstack_audio_headroom` | `workstation_streamstack_audio_headroom` | supported | renamed |
| `streamstack_canonctl_webcam_unit` | `workstation_streamstack_canonctl_webcam_unit` | supported | renamed |
| `streamstack_canonctl_webcam_resilience` | `workstation_streamstack_canonctl_webcam_resilience` | supported | renamed |
| `streamstack_realtime_group` | `workstation_streamstack_realtime_group` | supported | renamed |
| `streamstack_realtime_rtprio` | `workstation_streamstack_realtime_rtprio` | supported | renamed |
| `streamstack_usb_no_autosuspend_ids` | `workstation_streamstack_usb_no_autosuspend_ids` | supported | renamed |
| `streamstack_media_package_state` | `workstation_streamstack_media_package_state` | supported | renamed |
| `streamstack_intel_media_non_free` | `workstation_streamstack_intel_media_non_free` | supported | renamed |
| `streamstack_intel_media_packages` | `workstation_streamstack_intel_media_packages` | supported | renamed |
| `streamstack_kernel_args` | `workstation_streamstack_kernel_args` | experimental | renamed |
| `streamstack_framing_enabled` | `workstation_streamstack_framing_enabled` | experimental | renamed |
| `streamstack_deepfilter_enabled` | `workstation_streamstack_deepfilter_enabled` | experimental | renamed |
| `streamstack_deepfilter_release` | `workstation_streamstack_deepfilter_release` | experimental | renamed |
| `streamstack_deepfilter_sha256` | `workstation_streamstack_deepfilter_sha256` | experimental | renamed |
| `streamstack_deepfilter_url` | `workstation_streamstack_deepfilter_url` | experimental | renamed |
| `streamstack_deepfilter_dest` | `workstation_streamstack_deepfilter_dest` | experimental | renamed |
| `streamstack_deepfilter_marker` | `workstation_streamstack_deepfilter_marker` | experimental | renamed |
| `streamstack_framing_packages` | `workstation_streamstack_framing_packages` | experimental | renamed |
| `streamstack_openvino_release` | `workstation_streamstack_openvino_release` | experimental | renamed |
| `streamstack_openvino_python_tag` | `workstation_streamstack_openvino_python_tag` | experimental | renamed |
| `streamstack_openvino_wheel` | `workstation_streamstack_openvino_wheel` | experimental | renamed |
| `streamstack_openvino_wheel_url` | `workstation_streamstack_openvino_wheel_url` | experimental | renamed |
| `streamstack_openvino_wheel_sha256` | `workstation_streamstack_openvino_wheel_sha256` | experimental | renamed |
| `streamstack_openvino_telemetry_release` | `workstation_streamstack_openvino_telemetry_release` | experimental | renamed |
| `streamstack_openvino_telemetry_wheel` | `workstation_streamstack_openvino_telemetry_wheel` | experimental | renamed |
| `streamstack_openvino_telemetry_wheel_url` | `workstation_streamstack_openvino_telemetry_wheel_url` | experimental | renamed |
| `streamstack_openvino_telemetry_wheel_sha256` | `workstation_streamstack_openvino_telemetry_wheel_sha256` | experimental | renamed |
| `streamstack_openvino_target` | `workstation_streamstack_openvino_target` | experimental | renamed |
| `streamstack_compute_runtime_packages` | `workstation_streamstack_compute_runtime_packages` | experimental | renamed |
| `streamstack_framing_model_file` | `workstation_streamstack_framing_model_file` | experimental | renamed |
| `streamstack_framing_model_url` | `workstation_streamstack_framing_model_url` | experimental | renamed |
| `streamstack_framing_model_sha256` | `workstation_streamstack_framing_model_sha256` | experimental | renamed |
| `streamstack_packages` | `workstation_streamstack_packages` | supported | renamed |
| `streamstack_retired_packages` | `workstation_streamstack_retired_packages` | supported | renamed |
| `hardware_profiles` | `workstation_hardware_profiles` | supported | renamed |
| `grub_autoboot_enabled` | `workstation_grub_autoboot_enabled` | supported | renamed |
| `grub_autoboot_dropin_path` | `workstation_grub_autoboot_dropin_path` | internal | renamed |
| `pia_installer_build` | `workstation_pia_installer_build` | supported | renamed |
| `pia_installer_x86_64_sha256` | `workstation_pia_installer_x86_64_sha256` | supported | renamed |
| `pia_installer_aarch64_sha256` | `workstation_pia_installer_aarch64_sha256` | supported | renamed |
| `pia_installer_state_file` | `workstation_pia_installer_state_file` | internal | renamed |
| `pia_split_tunnel_apps` | `workstation_pia_split_tunnel_apps` | supported | renamed |
| `pia_split_tunnel_dns` | `workstation_pia_split_tunnel_dns` | supported | renamed |
| `pia_killswitch` | `workstation_pia_killswitch` | supported | renamed |
| `pia_persist_daemon` | `workstation_pia_persist_daemon` | supported | renamed |
| `pia_autoconnect_on_daemon_start` | `workstation_pia_autoconnect_on_daemon_start` | supported | renamed |
| `pia_daemon_oom_score_adjust` | `workstation_pia_daemon_oom_score_adjust` | supported | renamed |
| `pia_login_file` | `workstation_pia_login_file` | private-hook | renamed |
| `pia_tunnel_apps` | `workstation_pia_tunnel_apps` | supported | renamed |
| `pia_tunnel_netns` | `workstation_pia_tunnel_netns` | supported | renamed |
| `pia_tunnel_interface` | `workstation_pia_tunnel_interface` | supported | renamed |
| `pia_tunnel_region` | `workstation_pia_tunnel_region` | supported | renamed |
| `pia_tunnel_port_forward` | `workstation_pia_tunnel_port_forward` | supported | renamed |
| `pia_tunnel_bind_interval` | `workstation_pia_tunnel_bind_interval` | supported | renamed |
| `pia_tunnel_login_file` | `workstation_pia_tunnel_login_file` | supported | renamed |
| `pia_tunnel_mtu` | `workstation_pia_tunnel_mtu` | supported | renamed |
| `pia_tunnel_keepalive` | `workstation_pia_tunnel_keepalive` | supported | renamed |
| `pia_tunnel_max_handshake_age` | `workstation_pia_tunnel_max_handshake_age` | supported | renamed |
| `pia_tunnel_session_max_hours` | `workstation_pia_tunnel_session_max_hours` | supported | renamed |
| `pia_tunnel_watchdog_interval` | `workstation_pia_tunnel_watchdog_interval` | supported | renamed |
| `pia_tunnel_users` | `workstation_pia_tunnel_users` | supported | renamed |
| `pia_tunnel_app_definitions` | `workstation_pia_tunnel_app_definitions` | supported | renamed |
| `wifi_ssid` | `workstation_wifi_ssid` | private-hook | renamed |
| `wifi_psk` | `workstation_wifi_psk` | private-hook | renamed |
| `wifi_netplan_name` | `workstation_wifi_netplan_name` | private-hook | renamed |
| `wifi_netplan_match` | `workstation_wifi_netplan_match` | private-hook | renamed |
| `wifi_nm_uuid` | `workstation_wifi_nm_uuid` | private-hook | renamed |
| `fleetd_enabled` | `workstation_fleetd_enabled` | supported | renamed |
| `fleetd_registry_id` | `workstation_fleetd_registry_id` | supported | renamed |
| `fleetd_device_class` | `workstation_fleetd_device_class` | supported | renamed |
| `fleetd_package_class` | `workstation_fleetd_package_class` | supported | renamed |
| `fleetd_package_base_url` | `workstation_fleetd_package_base_url` | supported | renamed |
| `fleetd_package_release` | `workstation_fleetd_package_release` | supported | renamed |
| `fleetd_package_file` | `workstation_fleetd_package_file` | supported | renamed |
| `fleetd_package_name` | `workstation_fleetd_package_name` | supported | renamed |
| `fleetd_package_netrc_file` | `workstation_fleetd_package_netrc_file` | supported | renamed |
| `fleetd_enroll_secret` | `workstation_fleetd_enroll_secret` | supported | renamed |
| `fleetd_enroll_secret_env_file` | `workstation_fleetd_enroll_secret_env_file` | supported | renamed |
| `fleetd_orbit_dropin_path` | `workstation_fleetd_orbit_dropin_path` | internal | renamed |
| `fleetd_device_class_file` | `workstation_fleetd_device_class_file` | supported | renamed |
| `fleetd_registry_id_file` | `workstation_fleetd_registry_id_file` | supported | renamed |
| `fleetd_state_dir` | `workstation_fleetd_state_dir` | internal | renamed |
| `fleetd_cache_dir` | `workstation_fleetd_cache_dir` | supported | renamed |
| `fleetd_signature_verify` | `workstation_fleetd_signature_verify` | supported | renamed |
| `fleetd_signing_certificate` | `workstation_fleetd_signing_certificate` | supported | renamed |
| `fleetd_sha256sums_sha256` | `workstation_fleetd_sha256sums_sha256` | supported | renamed |
| `fleetd_notation_policy_name` | `workstation_fleetd_notation_policy_name` | supported | renamed |
| `fleetd_notation_dir` | `workstation_fleetd_notation_dir` | supported | renamed |
| `fleetd_notation_config_dir` | `workstation_fleetd_notation_config_dir` | supported | renamed |
| `fleetd_notation_release` | `workstation_fleetd_notation_release` | supported | renamed |
| `fleetd_notation_url` | `workstation_fleetd_notation_url` | supported | renamed |
| `fleetd_notation_sha256` | `workstation_fleetd_notation_sha256` | supported | renamed |
| `fleetd_architecture_map` | `workstation_fleetd_architecture_map` | supported | renamed |
| `workstation_converge_stamp_enabled` | `workstation_converge_stamp_enabled` | supported | scoped |
| `workstation_converge_stamp_path` | `workstation_converge_stamp_path` | supported | scoped |

### workstation_storage

| Current name | Collection-scoped name | Stability | State |
| --- | --- | --- | --- |
| `workstation_storage_enabled` | `workstation_storage_enabled` | supported | scoped |
| `workstation_storage_luks_uuid` | `workstation_storage_luks_uuid` | supported | scoped |
| `workstation_storage_fs_uuid` | `workstation_storage_fs_uuid` | supported | scoped |
| `workstation_storage_mapper` | `workstation_storage_mapper` | supported | scoped |
| `workstation_storage_tpm2` | `workstation_storage_tpm2` | supported | scoped |
| `workstation_storage_data_mount` | `workstation_storage_data_mount` | supported | scoped |
| `workstation_storage_mount_options` | `workstation_storage_mount_options` | supported | scoped |
| `workstation_storage_mount_extra` | `workstation_storage_mount_extra` | supported | scoped |
| `workstation_storage_extra_mounts` | `workstation_storage_extra_mounts` | supported | scoped |
| `workstation_storage_users` | `workstation_storage_users` | supported | scoped |
| `workstation_storage_soak_days` | `workstation_storage_soak_days` | supported | scoped |
| `workstation_storage_maintenance_timers_enabled` | `workstation_storage_maintenance_timers_enabled` | supported | scoped |
| `workstation_storage_provision` | `workstation_storage_provision` | supported | scoped |
| `workstation_storage_device` | `workstation_storage_device` | supported | scoped |
| `workstation_storage_luks_size` | `workstation_storage_luks_size` | supported | scoped |
| `workstation_storage_luks_key_file` | `workstation_storage_luks_key_file` | supported | scoped |
| `workstation_storage_tpm2_pcrs` | `workstation_storage_tpm2_pcrs` | supported | scoped |
