# Development changes

## 0.1.0.dev1 (unreleased)

- Migration 0005 uses exact comparisons for MySQL identifiers. See SECURITY.md before upgrading.
- Freeze the six-field archive envelope and enforce its 64 MiB encoded limit at construction. Earlier oversized rows need separate handling before upgrading.
- Declare the Python API, make the retry helper private and verify installed wheels.
- The recovery projection takes a single-pass iterator. Existing schema 1 manifests and schema 2 pages remain readable.
