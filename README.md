# canton-darctl

`darctl` is a command-line tool for Canton node operators. It checks a published Daml package against its [CIP-168](https://github.com/canton-foundation/cips/pull/168) metadata and deploys it to a participant in steps the operator approves:

```
darctl inspect  <package-dir>                       what the DAR contains, compared with its metadata
darctl validate <package-dir> --keys <key-file>     schema, hashes, package ID, dependencies, signature
darctl plan     <package-dir> --participant <url>   read-only: what to upload and vet on this participant
darctl apply    plan.json --approve upload          upload the DAR, without vetting
darctl apply    plan.json --approve vet             vet the packages, after a dry run and confirmation
darctl status   --participant <url>                 what is uploaded and vetted
```

Nothing on the participant changes before `apply`, and `apply` only runs the groups of a plan that the operator names. Uploading and vetting are separate approvals.

## Install

Python 3.10 or later, and `ssh-keygen` (OpenSSH) for signature checks.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/darctl --help
```

## Walkthrough

To try every step on a local Canton sandbox with a ready-made signed package, follow [`example/demo`](example/demo/README.md).

### 1. The package

`darctl` reads a package directory in the layout of an App Provider repository from CIP-168:

```
apps/<app>/packages/<package_name>-<package_version>_<package_id>/
├── package.dar
├── metadata.json          package ID, DAR hash, publisher, dependencies
├── metadata.json.sig      publisher's SSH signature over metadata.json
├── audit-reports.json     optional: attestations published for this package
└── build-config.json      optional: external build verification
```

The publisher's public keys come in a CIP-168 key file, for example from `https://<publisher-domain>/.well-known/canton-package-keys.json`.

### 2. Inspect and validate

```bash
darctl inspect  apps/example/packages/example-app-1.0.0_3650c07b…
darctl validate apps/example/packages/example-app-1.0.0_3650c07b… --keys publisher-keys.json
```

```
PASS        package.files          package.dar and metadata.json present
PASS        dar.read               main package example-app-1.0.0 (3650c07b…), 32 packages, package IDs match archive hashes
PASS        dar.lf-version         Daml-LF 2.1, 2.3
PASS        dar.self-contained     every imported package is in the DAR
PASS        metadata.schema        valid against the metadata schema 1.0
PASS        metadata.dar-sha256    package.dar matches dar_sha256 68f29df5…
PASS        metadata.package       example-app 1.0.0 3650c07b… matches the main package
PASS        layout.directory       directory name matches the package
PASS        metadata.dependencies  1 dependencies match the DAR (standard library excluded)
PASS        metadata.signature     signed by Example App Provider with SHA256:tM+o6Cxy… (key file publisher-keys.json)
PASS        audit-reports.schema   audit-reports.json not present (no audits listed)

result: PASS (11 pass)
```

`validate` works offline. Add `--json` for a machine-readable report (`darctl.report/1`).

### 3. Plan

```bash
export DARCTL_TOKEN=…            # read access to the Ledger API; not needed for a local sandbox
darctl plan apps/example/packages/example-app-1.0.0_3650c07b… \
    --keys publisher-keys.json --participant http://localhost:7575 -o plan.json
```

```
participant  sandbox::1220b488…
synchronizer synchronizer-1::12204633…
serial       2
package      example-app 1.0.0  3650c07b…  (validation: pass)

[upload] …/package.dar
         2 packages not yet on the participant
[vet]    4 packages
         + example-app-1.0.0 (3650c07bcae4)
         + example-lib-1.0.0 (0b58b4abb141)
         + daml-prim-0.0.0 (c83d32184fae)
         + daml-stdlib-3.8.1 (ed6931b864b9)
```

`plan` validates the package first and builds no plan if a check fails or is unsupported. If a check needs manual review (for example no `--keys` were given), it builds one only with `--allow-review`, and records the open items in the plan.

The plan (`darctl.plan/1`) is a JSON file for review, for example in a pull request. It holds two groups:

- **upload**: the DAR, when any of its packages is missing on the participant;
- **vet**: every package of the DAR that is not vetted yet, including the parts of the Daml standard library the DAR was built with. Canton does not reject vetting a package whose dependencies are not vetted, so `darctl` keeps the vetted set complete itself.

It also records the participant ID, the synchronizer and the serial of the participant's last vetting change.

### 4. Apply

```bash
export DARCTL_ADMIN_TOKEN=…      # rights to upload and vet
darctl apply plan.json --approve upload
darctl status --participant http://localhost:7575 --plan plan.json     # uploaded, unvetted
darctl apply plan.json --approve vet
darctl status --participant http://localhost:7575 --plan plan.json     # uploaded, vetted
```

- `--approve upload` checks that the DAR still has the hash recorded in the plan and uploads it with `vetAllPackages=false`.
- `--approve vet` refuses to run before the packages are uploaded. It sends the vetting request as a dry run, shows the change and asks for confirmation (`--yes` in CI; without a terminal and without `--yes` it does not vet). It then sends the request with the serial from the plan, so if the participant's vetting changed after the plan was built, the participant rejects it and `darctl` asks for a new plan.
- Every run is appended to `plan.applied.json`.

## Outcomes and exit codes

Every check ends in one of four outcomes:

| Outcome | Meaning |
|---|---|
| pass | the check succeeded |
| fail | the package does not match its metadata or the standard |
| manual review | the tool cannot decide, for example the signature without trusted keys |
| unsupported | a Daml-LF or schema version the tool does not know; never treated as a pass |

Exit codes: `0` everything passed or the command succeeded, `1` a check failed or was unsupported, or `apply` was refused, `2` usage or connection error, `3` only manual review is left.

## Participant access

`darctl` talks to the participant's JSON Ledger API v2 and has been tested against Canton 3.8. It uses:

| Endpoint | Used by |
|---|---|
| `GET /v2/version`, `/v2/parties/participant-id`, `/v2/state/connected-synchronizers` | plan, apply, status |
| `GET /v2/packages` | plan, apply, status |
| `POST /v2/package-vetting/list` | plan, status |
| `POST /v2/dars?vetAllPackages=false` | apply upload |
| `POST /v2/package-vetting/update` (dry run, expected serial) | apply vet |

Tokens are passed as bearer tokens: `--token` or `DARCTL_TOKEN` for reading, `DARCTL_ADMIN_TOKEN` for `apply`. The JSON API gateway limits a request to about 20 seconds, which a very large DAR upload can exceed.

## Architecture

The tool is a library with a thin command line on top (`darctl/cli.py`):

| Module | Role |
|---|---|
| `lf` | reads Daml-LF archive headers: package ID (recomputed from the payload), LF version, name, version, imports |
| `dar` | reads a DAR, separates the main package, its dependencies and the standard library |
| `sources` | where a package comes from; `gitdir` reads the CIP-168 repository layout |
| `schemas` | the CIP-168 JSON Schemas, by major version |
| `trust` | key files and SSH signature verification |
| `checks` | the offline checks, each a function with a stable name, run in order |
| `participant` | `ParticipantReader` and `ParticipantAdmin` interfaces; `json_api` implements them |
| `plan` | the plan model, building a plan, applying approved groups |
| `report` | text output; every model also has a JSON form |

Extension points: a new package source goes next to `sources/gitdir.py`, a new check into `checks.CHECKS`, a new participant transport (such as gRPC) implements the interfaces in `participant/base.py`, and a new schema major version gets its own directory in `schemas/`.

## Tests

```bash
.venv/bin/pytest                    # unit tests, no participant needed
./scripts/sandbox-test.sh           # starts a fresh Canton sandbox with dpm and runs the end-to-end test
```

The end-to-end test validates a signed fixture package, builds a plan, checks that vetting before upload is refused, uploads, checks the packages are uploaded but not vetted, vets, checks they are vetted, and checks that the stale plan is rejected afterwards. It needs `dpm` (the Daml package manager) and runs against its active SDK.

The fixture DARs in `tests/fixtures/dars/` are built from `tests/fixtures/daml/` with `tests/fixtures/build.sh`. The JSON Schemas and their examples come from CIP-168.

## License

Apache-2.0
