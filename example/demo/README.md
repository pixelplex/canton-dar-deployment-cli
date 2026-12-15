# darctl demo

A hands-on walkthrough of `darctl` on a local Canton sandbox. You check a published Daml package, then deploy it to a participant step by step: plan, upload, vet. It takes about ten minutes.

The demo comes with everything it needs: a signed package in the CIP-168 layout, the publisher's key file, and a tampered copy that fails validation. Steps 1 and 2 work offline. Steps 3 to 8 need a running sandbox.

## Requirements

- Python 3.10 or later
- `ssh-keygen` (OpenSSH), used to verify signatures
- for the sandbox:
  - `dpm`, the Daml package manager, with SDK 3.8 active (`dpm version` marks the active SDK with `*`)
  - a Java runtime on `PATH`; `dpm` runs Canton on it (tested with OpenJDK 21)

## What is in this directory

```
example/demo/
├── README.md                  this file
├── sandbox.sh                 starts a local Canton sandbox
├── build.py                   rebuilds the demo files below
├── publisher-keys.json        the publisher's public key file (CIP-168)
├── repo/                      the publisher's repository, CIP-168 layout
│   └── apps/example/packages/example-app-1.0.0_3650c07b…/
│       ├── package.dar        the DAR: example-app, which depends on example-lib
│       ├── metadata.json      package ID, DAR hash, publisher, dependencies
│       └── metadata.json.sig  the publisher's SSH signature over metadata.json
└── tampered/
    └── example-app-1.0.0_3650c07b…/   metadata.json changed after signing
```

In real use, the package directory comes from an App Provider's repository and the key file from the publisher, for example from `https://<publisher-domain>/.well-known/canton-package-keys.json`. Here both are test data, and the key belongs to a made-up "Example App Provider".

## Setup

Run all commands from the repository root.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
source .venv/bin/activate          # fish: source .venv/bin/activate.fish

PKG=$(ls -d example/demo/repo/apps/example/packages/*)
KEYS=example/demo/publisher-keys.json
URL=http://localhost:7575
```

The variables are only shortcuts for the commands below. In fish, set them with `set PKG (ls -d example/demo/repo/apps/example/packages/*)`, `set KEYS …` and `set URL …`, and read exit codes with `echo $status` instead of `echo $?`.

## Step 1. Inspect the package

```bash
darctl inspect $PKG
```

`inspect` opens the DAR and shows what it contains: its hash, the SDK it was built with, the main package `example-app`, its dependency `example-lib` and the standard library packages. Below that it shows the publisher from `metadata.json`, followed by the offline checks.

```
main         example-app 1.0.0  3650c07b…  (LF 2.3)
dependencies 1
  example-lib 1.0.0  0b58b4ab…  (LF 2.3)
stdlib       30 packages
...
result: PASS (9 pass)
```

`inspect` does not check the signature. Look at `$PKG/metadata.json` too: `darctl` compares its `package_id`, `dar_sha256` and `dependencies` with the DAR itself.

## Step 2. Validate it

`validate` decides whether the package can be trusted: the metadata schema, the DAR hash, the package ID (recomputed from the archive), the dependencies and the publisher's signature. It works offline.

```bash
darctl validate $PKG --keys $KEYS; echo $?
```

```
...
PASS        metadata.signature     signed by Example App Provider with SHA256:… (key file example/demo/publisher-keys.json)
PASS        audit-reports.schema   audit-reports.json not present (no audits listed)

result: PASS (11 pass)
0
```

Without the key file, the tool cannot tell who signed the package. That is not a failure, but a person has to decide:

```bash
darctl validate $PKG; echo $?
```

```
result: REVIEW (10 pass, 1 review)
3
```

The `tampered` copy has a different publisher name in `metadata.json`, and the signature no longer matches:

```bash
darctl validate example/demo/tampered/* --keys $KEYS; echo $?
```

```
FAIL        metadata.signature     signature does not verify with key SHA256:…
result: FAIL (10 pass, 1 fail)
1
```

Break a copy yourself and watch which check catches it:

```bash
cp -r $PKG /tmp/broken-package
echo garbage >> /tmp/broken-package/package.dar
darctl validate /tmp/broken-package --keys $KEYS     # metadata.dar-sha256 fails
rm -rf /tmp/broken-package
```

Add `--json` to any `validate` to get the report in a machine-readable form.

## Step 3. Start the sandbox

In a second terminal, from the repository root:

```bash
./example/demo/sandbox.sh
```

Wait for `Canton sandbox is ready.` (about a minute). Keep this terminal open: Ctrl+C stops the sandbox, and the next start is empty again. If ports 7575 or 6865–6869 are taken, pick others, for example `JSON_PORT=27575 BASE_PORT=26865 ./example/demo/sandbox.sh`, and set `URL` to match.

Back in the first terminal, look at the participant:

```bash
darctl status --participant $URL
```

```
participant  sandbox::1220…  (Canton 3.8.0)
synchronizer synchronizer-1::1220…
serial       1
uploaded     34 packages, vetted 34
...
```

These 34 packages come with Canton itself. Note the `serial`: it is the version of the participant's vetting state and goes up with every vetting change.

Deployment comes in two steps on Canton:

- **upload** puts the DAR on the participant. Its code is stored there but not used yet.
- **vet** declares to the synchronizer that the participant accepts transactions using these packages. Vetting changes what the node does, so `darctl` asks for it separately.

## Step 4. Build a plan

```bash
darctl plan $PKG --keys $KEYS --participant $URL -o example/demo/plan.json
```

```
participant  sandbox::1220…
synchronizer synchronizer-1::1220…
serial       1
package      example-app 1.0.0  3650c07b…  (validation: pass)

[upload] …/package.dar
         4 packages not yet on the participant
[vet]    4 packages
         + example-app-1.0.0 (3650c07bcae4)
         + example-lib-1.0.0 (0b58b4abb141)
         + daml-prim-0.0.0 (c83d32184fae)
         + daml-stdlib-3.8.1 (ed6931b864b9)
```

`plan` does not change the participant. It validates the package first (a failed package gets no plan) and then compares the package with what the participant has. The vet group also lists the parts of the standard library the DAR was built with, because Canton would accept vetting `example-app` without its dependencies.

Open `example/demo/plan.json`. In practice this file goes into a pull request for review. It records the participant, the synchronizer, the DAR hash and `topology_serial: 1`.

## Step 5. Try to vet first

```bash
darctl apply example/demo/plan.json --approve vet; echo $?
```

```
darctl apply: 4 packages to vet are not on the participant (first: example-app-1.0.0 (3650c07bcae4)); apply the upload group first
1
```

`apply` runs only the groups named with `--approve`, and it will not vet packages the participant does not have.

## Step 6. Upload

```bash
darctl apply example/demo/plan.json --approve upload
darctl status --participant $URL --plan example/demo/plan.json
```

```
serial       1
uploaded     38 packages, vetted 34

uploaded unvetted  example-app-1.0.0 (3650c07bcae4)
uploaded unvetted  example-lib-1.0.0 (0b58b4abb141)
uploaded unvetted  daml-prim-0.0.0 (c83d32184fae)
uploaded unvetted  daml-stdlib-3.8.1 (ed6931b864b9)
```

Before uploading, `apply` checks that the DAR still has the hash recorded in the plan. The packages are now on the participant but not vetted, and the serial has not moved. With `--plan`, `status` shows only the plan's packages.

## Step 7. Vet

```bash
darctl apply example/demo/plan.json --approve vet
```

```
vet 4 packages on sandbox::1220… / synchronizer-1::1220… (topology serial 1 -> 2):
  + example-app-1.0.0 (3650c07bcae4)
  ...
```

`darctl` sends the request to the participant as a dry run first, shows the change it would make and asks for confirmation. Answer `n` once and check with `status` that nothing changed, then run the command again and answer `y`. In CI, where nobody can answer, pass `--yes`. Without a terminal and without `--yes`, `darctl` does not vet.

```bash
darctl status --participant $URL --plan example/demo/plan.json
```

```
serial       2
uploaded     38 packages, vetted 38

uploaded vetted    example-app-1.0.0 (3650c07bcae4)
...
```

## Step 8. A stale plan is refused

The vetting request carries the serial from the plan. If the participant's vetting changed after the plan was reviewed, the participant rejects the request. Your own vet in step 7 was such a change:

```bash
darctl apply example/demo/plan.json --approve vet --yes; echo $?
```

```
darctl apply: the participant's vetting state changed after the plan was built (serial in plan: 1); build a new plan
1
```

A new plan has nothing left to do:

```bash
darctl plan $PKG --keys $KEYS --participant $URL -o example/demo/plan.json
```

```
nothing to do: the package and its dependencies are uploaded and vetted
```

Every `apply` run is recorded next to the plan, in `example/demo/plan.applied.json`.

## Start over

Stop the sandbox with Ctrl+C and start it again with `./example/demo/sandbox.sh`. It comes up empty, so steps 3 to 8 can be repeated. `plan.json`, `plan.applied.json` and `keys/` in this directory are ignored by git.

To rebuild the demo files with a new publisher key:

```bash
python example/demo/build.py
```

The private key is written to `example/demo/keys/` and is not committed. Each run creates a new key and re-signs the package, so the signature, the key file and the key fingerprint in `metadata.json` change together. `build.py` takes the DAR from `tests/fixtures/dars/`. Those DARs are built from the Daml sources in `tests/fixtures/daml/`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | everything passed, or the command succeeded |
| 1 | a check failed or is unsupported, or `apply` refused |
| 2 | usage or connection error |
| 3 | only manual review is left |

## On a real participant

The commands are the same. Pass a token with read access to the Ledger API in `DARCTL_TOKEN` (or `--token`) for `plan` and `status`, and a token with rights to upload and vet in `DARCTL_ADMIN_TOKEN` for `apply`. The sandbox does not need tokens. See the [main README](../../README.md) for the endpoints `darctl` uses.
