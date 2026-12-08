# Standalone beta updates and corporate setup

Open **Update and corporate setup** from the **Desktop options** gear on Windows
or from **Help** on macOS. The installed copy works offline.

## How beta testers update

Install the first **signed, updater-enabled beta** from your assigned release feed.
The existing unsigned pilots are updated by replacing the app manually. Keep the
same library when switching builds. Standalone stores its library, profiles, and
model configuration outside the application directory.

Signed betas check shortly after startup and every six hours while open. To check
on demand, choose **Check for updates** from the same menu. You choose when to **Download** and
when to **Install and restart**. OSII shuts down its processing services before
handing off to the installer. Downloaded updates are offered again from the menu
if you postpone the restart. Offline checks leave local processing available.

## Publish a beta to GitHub Releases

Build on the `osii-standalone` branch from a tested commit. Use a rising desktop
version in `MAJOR.MINOR.PATCH-standalone-beta.N` form, such as
`0.1.1-standalone-beta.1`. This channel keeps regular OSII releases out of the
desktop beta stream. Use that version in both npm manifests and locks. Set the
matching Python version, `0.1.1-beta.1` in this example, in the root, Core, and
packaged service `pyproject.toml` files. Python package metadata normalizes
that spelling to `0.1.1b1` when `uv lock` runs.

```bash
npm --prefix osii-desktop version 0.1.1-standalone-beta.1 --no-git-tag-version
npm --prefix osii-dashboard/dashboard version 0.1.1-standalone-beta.1 --no-git-tag-version
uv lock
```

Configure the following on the repository or managed native build environment.
The names in the last column are the equivalents for local builds and GitLab CI.
Select the same Windows publisher and Mac Developer ID identity for successive
updates. Signing credentials authorize code publication and belong on build
machines only.

| Purpose | GitHub Actions variable or secret | Local/GitLab build environment |
| --- | --- | --- |
| Expected Windows certificate publisher name | Variable `OSII_UPDATE_WINDOWS_PUBLISHER` | `OSII_UPDATE_WINDOWS_PUBLISHER` |
| Authorized Windows signing identity, using the current certificate-file integration | Secrets `OSII_WINDOWS_CERTIFICATE`, `OSII_WINDOWS_CERTIFICATE_PASSWORD` | `CSC_LINK`, `CSC_KEY_PASSWORD` on Windows |
| Mac Developer ID Application identity including the Team ID | Variable `OSII_UPDATE_MAC_IDENTITY` | `OSII_UPDATE_MAC_IDENTITY` |
| Mac signing identity file and password | Secrets `OSII_MAC_CERTIFICATE`, `OSII_MAC_CERTIFICATE_PASSWORD` | `CSC_LINK`, `CSC_KEY_PASSWORD` on Mac |
| App Store Connect API key for notarization | Secrets `OSII_MAC_NOTARY_KEY` (base64 of `.p8`), `OSII_MAC_NOTARY_KEY_ID`, `OSII_MAC_NOTARY_ISSUER` | `APPLE_API_KEY` (path to `.p8`), `APPLE_API_KEY_ID`, `APPLE_API_ISSUER` |

- Run the **Standalone Windows** and **Standalone macOS** jobs in signed beta
  mode. Push `standalone-update-v0.1.1-standalone-beta.1` to the build repository to trigger
  both for that commit. You can also dispatch each workflow with `update_build`
  when the workflow is available for manual dispatch in that repository. A beta
  job fails if signing or its update metadata is unavailable.
- Assemble the two validated build outputs from the **same commit**. Windows
  needs `OSII-Standalone-Setup.exe`, `standalone-beta.yml`, and its blockmap when present.
  Mac needs `OSII-Standalone-macOS-arm64.dmg`, `OSII-Standalone-macOS-arm64.zip`,
  `standalone-beta-mac.yml`, and generated Mac blockmaps. Keep the original filenames and
  pair each manifest with the files from its own build. Include each platform's
  checksum and validation files for manual verification.
- Create a **draft prerelease** in `sandialabs/OSII` with tag `v0.1.1-standalone-beta.1`
  pointing to the tested commit. The release tag matches the installed SemVer,
  independently of the build trigger tag. Upload the files before publishing the
  prerelease. The app uses GitHub Releases over HTTPS. Build jobs create artifacts
  for review. The maintainer publishes them after validation.
- Install one signed beta in a standard-user test account, then use the app's
  update prompt to install a higher beta from the feed. Confirm the publisher,
  restart, library data, settings, and offline search on each OS before inviting
  testers. Use the same check after certificate or feed changes. For a faulty
  build, publish the repair at a higher beta version.

For example, gather just the two jobs' release assets in one directory, then use
the GitHub CLI from that directory to create the draft. Replace `TESTED_COMMIT_SHA`
with the commit available in the release repository. Check the draft's assets
before using GitHub's **Publish release** button.

```bash
gh release create v0.1.1-standalone-beta.1 \
  --repo sandialabs/OSII --target TESTED_COMMIT_SHA --draft --prerelease \
  --title 'OSII Standalone 0.1.1 beta 1' --notes-file release-notes.md \
  ./*.exe ./*.dmg ./*.zip ./*.yml ./*.blockmap ./SHA256SUMS*.txt ./validation*.json
```

See the [installer build commands](standalone.md#build-a-windows-installer)
and [electron-builder's updater documentation](https://www.electron.build/v26/docs/features/auto-update/).

## Switch the release feed to corporate GitLab

Choose a dedicated internal GitLab project for the Standalone beta stream.
The GitLab updater reads that project's latest release by publication time.
Keep unsigned pilots and unrelated releases in a separate project. Identify the
internal GitLab hostname and numeric project ID in the project settings.

Set these **build-time** variables on both native runners, in addition to their
signing credentials. This creates a corporate bootstrap installer. Install it
once on testers' machines to move them to the corporate feed. Feed coordinates
are part of the signed build and are separate from model settings.

| Build variable | Example |
| --- | --- |
| `OSII_UPDATE_PROVIDER` | `gitlab` |
| `OSII_UPDATE_GITLAB_HOST` | `gitlab.example.corp` or `gitlab.example.corp:8443` |
| `OSII_UPDATE_GITLAB_PROJECT_ID` | `12345` |

Use the [native builder prerequisites](standalone.md#build-a-windows-installer).
Run `uv run --no-sync python scripts/build_standalone.py --updates` on Windows x64
and `uv run --no-sync --with cmake==4.3.2 python scripts/build_standalone.py --updates`
on Apple Silicon. The GitLab verification workflow in this repo can continue
running on Linux. Packaging needs Windows and Apple Silicon runners with access
to the approved signing and notarization services for their platform.

### Publish the internal release

1. Set the [version in the build manifests](#publish-a-beta-to-github-releases)
   and build from one tested commit. Make that commit available in the dedicated
   GitLab release repository or mirror. Reserve the matching
   `vMAJOR.MINOR.PATCH-standalone-beta.N` tag for it.
2. Copy the native build outputs from `release/standalone/` into a fresh `dist/`
   staging directory. Gather the signed installer, updater manifests, blockmaps,
   checksums, and validation files. Include the signed Mac DMG and ZIP when
   publishing both platforms. Keep each artifact's exact basename and verify the
   checksums before uploading.
3. Upload the files to the versioned Generic Package Registry. Create the
   GitLab release with all asset links in the same request so clients can find
   both the manifests and their installers as soon as the release is visible.
   In a same-project CI release job, the following Bash example uses GitLab's
   job token. Run this job only at the approved publication step.

```bash
set -euo pipefail
version=0.1.5-standalone-beta.1
tag="v$version"
base="$CI_API_V4_URL/projects/$CI_PROJECT_ID/packages/generic/osii-standalone/$version"
assets=(OSII-Standalone-Setup.exe standalone-beta.yml SHA256SUMS.txt validation.json)
if [[ -f dist/OSII-Standalone-Setup.exe.blockmap ]]; then
  assets+=(OSII-Standalone-Setup.exe.blockmap)
fi
if [[ -f dist/OSII-Standalone-macOS-arm64.dmg ]]; then
  assets+=(OSII-Standalone-macOS-arm64.dmg OSII-Standalone-macOS-arm64.zip
    standalone-beta-mac.yml SHA256SUMS-macOS.txt validation-macOS.json)
  for path in dist/OSII-Standalone-macOS-arm64.*.blockmap; do
    if [[ -f "$path" ]]; then assets+=("${path##*/}"); fi
  done
fi
for file in "${assets[@]}"; do test -s "dist/$file"; done
for file in "${assets[@]}"; do
  curl --fail-with-body --silent --show-error --header "JOB-TOKEN: $CI_JOB_TOKEN" \
    --upload-file "dist/$file" "$base/$file"
done

links=$(jq -n --arg base "$base" --args \
  '$ARGS.positional | map({name: ., url: ($base + "/" + .),
    direct_asset_path: ("/" + .), link_type: "package"})' "${assets[@]}")
jq -n --arg tag "$tag" --arg ref "$CI_COMMIT_SHA" --rawfile notes release-notes.md \
  --argjson links "$links" \
  '{tag_name: $tag, ref: $ref, name: ("OSII Standalone " + $tag),
    description: $notes, assets: {links: $links}}' |
  curl --fail-with-body --silent --show-error --request POST \
    --header "JOB-TOKEN: $CI_JOB_TOKEN" --header 'Content-Type: application/json' \
    --data-binary @- "$CI_API_V4_URL/projects/$CI_PROJECT_ID/releases"
```

Replace the example version with the version in the built manifests. Use the
Windows-only file list for a Windows-only feed. For a feed that serves both
platforms, publish neither platform until both sets are ready. If the release
tag already exists, verify it points to the tested commit before publication.
Each asset's `name` and `direct_asset_path` must match its filename.
[Generic Package Registry](https://docs.gitlab.com/user/packages/generic_packages/),
[release API](https://docs.gitlab.com/api/releases/),
[release links API](https://docs.gitlab.com/api/releases/links/).

From the managed network, verify
`GET /api/v4/projects/<id>/releases/permalink/latest` returns the intended tag
and the `assets.links` entries include the expected manifests and their
`direct_asset_url` values. Use a signed test installer against a staging
release project to rehearse an in-app upgrade before publishing on the tester
feed. Publish repairs under a higher version.

For a private project, give each tester an approved GitLab credential with
`read_api` and access to the release and its packages. Supply it as
`OSII_UPDATE_GITLAB_TOKEN` in the **desktop process environment** through the
approved launch or credential provisioning mechanism. The app sends it as
`PRIVATE-TOKEN` on requests to the configured GitLab HTTPS origin. Same-origin
package endpoints, or redirects to short-lived presigned storage URLs, work
without sharing the GitLab token with storage. Runner publishing tokens and
model API keys have separate purposes. A browser SSO session does not provide
background updater authentication. An internal feed readable by the installed
client without a token can leave this variable empty.

## Sign Windows packages with a corporate certificate

Ask the organization's PKI or software distribution team for a Windows
Authenticode **code-signing** certificate and the approved timestamp URL.
Have IT deploy the corporate root to **Trusted Root Certification Authorities**
and any issuing intermediates to **Intermediate Certification Authorities** on
managed Windows test devices. Have IT authorize the publisher under any App
Control or AppLocker policies in use. A certificate issued by a private CA
needs that CA chain on the machines that verify it. Certificate trust and
application allowlisting are separate checks. When
validating a build, also exercise the bundled OCR and embedding helpers under
the same policy as a tester.
[Microsoft guidance for code signing and App Control](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/app-control-for-business/deployment/use-code-signing-for-better-control-and-protection).

### Build on the managed Windows runner

Choose the credential mode approved by IT. The private key is needed only by
the runner account that signs the binaries.

- **Windows certificate store.** Provision the certificate and signing provider
  for the runner account in its Personal store or grant it access to the
  approved machine-store key. A token or hardware-backed key works through
  this path when the runner's Windows signing provider can sign unattended.
  Inspect the issuer, subject, and thumbprint with
  `Get-ChildItem Cert:\CurrentUser\My, Cert:\LocalMachine\My -CodeSigningCert`.
  Set `OSII_UPDATE_WINDOWS_CERT_THUMBPRINT` to the selected certificate's
  40-hex thumbprint. This selects a certificate. The file signature uses SHA-256.
- **Approved certificate file.** Use a protected, temporary `.pfx` or `.p12`
  path from your secret manager as `CSC_LINK`. Inject the passphrase as
  `CSC_KEY_PASSWORD`. If the certificate store is used, leave certificate-file
  variables unset. Keep the private key and passphrase out of the repository,
  CI artifacts, the desktop profile, and release assets.

Set `OSII_UPDATE_WINDOWS_PUBLISHER` to the exact signer Common Name and keep it
consistent for successive updates. Set `OSII_UPDATE_WINDOWS_TIMESTAMP_URL`
to the approved RFC 3161 service reachable from the runner. When this is
unset, electron-builder uses its default public timestamp service. The Windows
SDK `signtool` and timestamp service must be usable by the runner account.
[Electron Builder v26 signing settings](https://www.electron.build/v26/docs/api/app-builder-lib.interface.windowssigntoolconfiguration/),
[Microsoft SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool).

For example, after setting the GitLab feed variables above and provisioning the
certificate under the runner account, set the public signer settings and run
the signed build from the repository root. Substitute your approved values.

```powershell
$env:OSII_UPDATE_WINDOWS_PUBLISHER = 'Corporate OSII Signing'
$env:OSII_UPDATE_WINDOWS_CERT_THUMBPRINT = 'REPLACE_WITH_CERT_THUMBPRINT'
$env:OSII_UPDATE_WINDOWS_TIMESTAMP_URL = 'https://pki.example.corp/rfc3161'
uv run --no-sync python scripts/build_standalone.py --updates
```

### Verify on a managed tester machine

Use a standard-user test account with the managed trust and application
policies applied. On the build machine, run `signtool verify /pa /all /v` on
the installer, the unpacked desktop executable, and
`resources/runtime/osii-runtime.exe`. On the tester machine, run PowerShell in
the directory containing the downloaded installer to verify it before running it.

```powershell
$installer = '.\OSII-Standalone-Setup.exe'
$signature = Get-AuthenticodeSignature -FilePath $installer
$signature | Select-Object Status, StatusMessage, SignerCertificate, TimeStamperCertificate
if ($signature.Status -ne 'Valid' -or -not $signature.TimeStamperCertificate) {
    throw 'The installer requires a valid timestamped Authenticode signature.'
}
```

Check that the signer matches the publisher configured for the updater. Install
and rehearse an update before inviting testers. If IT changes the signer
identity, rehearse the transition before distributing it. Existing clients with
a different pinned publisher may need a new bootstrap installer. macOS uses an
Apple Developer ID Application certificate and notarization, with the credentials
listed in the signing table above.

## Configure corporate endpoints and trust

These settings assume **OSII Standalone with local sidecar storage**. Choose a
new library or explicitly open an existing one. Connect mapped drives or shares
before selecting them. Keep the profile config, library state, and SQLite data
on a writable local disk. The selected original document folder can be read-only.

### Installed desktop and source checkout files

| Location | What to change |
| --- | --- |
| Standalone, Windows `%LOCALAPPDATA%\OSII\profiles\<id>\config` | Edit the active library's `models.toml`, `secrets.env`, and optional `processors.toml`. |
| Standalone, Mac `~/Library/Application Support/OSII Standalone/profiles/<id>/config` | Edit the same three files. The profile's `profile.json` contains the effective `config` path if you chose an existing config folder. |
| Standalone, OS or managed launcher | Set TLS/proxy overrides and private GitLab read access in the app's process environment when needed. The desktop does not load a repository `.env`. |
| OSII-local source checkout | Copy `.env.example` to the repository-root `.env.corporate`. Set `OSII_SOURCE_DIR`, a local `OSII_RUNTIME_DIR`, and optional `OSII_CONFIG_DIR`, plus bootstrap trust settings. Start with `make dev ENV_FILE=.env.corporate` or `.\scripts\osii.ps1 dev -EnvFile .env.corporate`. |
| OSII-local active config directory | Defaults to `<OSII_RUNTIME_DIR>/config` or `osii-data/config`. Manage the same `models.toml`, `secrets.env`, and `processors.toml`. |

Stop OSII before manual edits, and reopen the same profile afterward. Keep these
files out of source control and retain them when replacing the application.
Keep the library's `.osii/root.toml` and sidecars as library data. Corporate URLs
belong in the settings listed here.
Use the [source startup guide](runbook-development.md) for source-only flags
and the [model provider reference](../reference/model-providers.md) for schemas.

### `models.toml` and `secrets.env`

Use **Intake & Setup** to connect and test the approved language model, or seed
`models.toml` with the corporate API base URL and exact allowed model ID. An
OpenAI-compatible gateway supplies its own API base, often ending in `/v1`.
For a new profile using the bundled embedder, the file can look like this:

```toml
version = 1

[defaults]
chat = "corporate-language"
synthesis = "corporate-language"

[models.corporate-language]
type = "openai-compatible"
base_url = "https://models.example.corp/v1"
model = "approved-language-model-id"
api_key_env = "OSII_CORPORATE_LANGUAGE_KEY"
capabilities = ["chat", "synthesis"]
enabled = true
```

Store `OSII_CORPORATE_LANGUAGE_KEY` in the same profile's `secrets.env`, or
enter the key through Setup. `models.toml` contains the key's name only. Leave
out `defaults.embedding` to use bundled EmbeddingGemma on Standalone. To use
a corporate embedder instead, add a separate `[models.corporate-embedding]`
entry with its exact `base_url`, `model`, `api_key_env`, and
`capabilities = ["embedding"]`, then set `embedding = "corporate-embedding"`
under `[defaults]`. Store its key under the declared name and rebuild the
semantic index when changing the embedding model. Existing selections in other
profiles remain independent. Use the local offline intake flow when document
text should stay on the workstation.

For a fresh **source** profile only, `.env.corporate` can seed the saved model
settings using `OPENAI_BASE_URL`, `OSII_CHAT_MODEL`, and optionally
`OSII_EMBEDDING_MODEL` for a shared endpoint. For separate endpoints use
`OSII_CHAT_BASE_URL` or `OSII_EMBEDDING_BASE_URL` and their matching credentials
as described in the [source startup guide](runbook-development.md). Edit a saved
profile in Setup or `models.toml` to switch its defaults.

### Optional `processors.toml`

Leave this file at its defaults if the bundled OCR, extraction, previews,
and enrichment meet your needs. To register a corporate **Processor API**
service, use **Advanced → Advanced setup → Register a processor service**. It
saves the endpoint and processor ID in `processors.toml`. Review the saved
`[tools.<id>]` registration, model bindings, and any processing flow that
selects it. Apply the needed `[[routes.extractor]]`, `[intake]`, and per-processor
settings only for processors you actually deploy. Keep the bundled reader and
embedding addresses under the desktop supervisor's control. They are assigned
loopback ports on each launch. A corporate model gateway is a model connection,
with API credentials in `secrets.env`. If a remote Processor API service needs
model access, configure its approved endpoint on that service. The desktop's
local model gateway is available on the workstation's loopback interface.

### TLS, proxies, and validation

- Install the approved corporate certificate chain in the OS trust store on
  build machines and tester machines. Chromium's updater uses the OS trust and
  system proxy. The installed Python runtime also uses system trust. If the
  Python model client needs a PEM bundle, provision `REQUESTS_CA_BUNDLE` and
  `SSL_CERT_FILE` as absolute paths in its launch environment. Use `HTTPS_PROXY`
  and `HTTP_PROXY` when IT requires them. Keep `127.0.0.1`, `localhost`, and
  `::1` in `NO_PROXY`. The desktop also adds loopback to its Python proxy bypass.
- For source builds or corporate packaging, supply `UV_SYSTEM_CERTS=true` and
  any required `NODE_EXTRA_CA_CERTS` in the shell or CI environment. Allow
  access to approved Python and npm indexes, Electron's build downloads, and
  the pinned OCR and model sources in the desktop lock files. Use an approved
  mirror when public downloads are restricted and retain the pinned checksum
  checks. The finished installers already include their runtimes and model data.
- On a managed test machine, verify DNS/proxy access to corporate GitLab and
  any asset storage it redirects to, the approved model gateway and optional
  processors, and the selected share. Confirm trust and allowlisting for both
  the installer and its helper executables. Check the language model in Intake
  before sending real documents to it. Run a synthetic document through local
  extraction, OCR, semantic search, and a signed update before inviting users.
