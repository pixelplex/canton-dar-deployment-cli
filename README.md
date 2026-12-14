# canton-darctl

Operator tooling for the [CIP-168](https://github.com/canton-foundation/cips/pull/168) package metadata standard. It checks a published Daml package against its metadata and deploys it to a Canton participant in steps that the operator approves.

```
darctl inspect  <package-dir>                      what the DAR contains, compared with its metadata
darctl validate <package-dir> --keys <key-file>    schema, hashes, package ID, dependencies, signature
darctl plan     <package-dir> --participant <url>  read-only: which packages to upload and vet
darctl apply    plan.json --approve upload         upload the DAR, without vetting
darctl apply    plan.json --approve vet            vet the packages, as a separate approved step
darctl status   --participant <url>                what is uploaded and vetted
```

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
```

## License

Apache-2.0
