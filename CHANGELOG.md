# Changelog

This file follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org). Before 1.0, a minor version may break things, and says so here.

A change that can alter a verdict is always listed, under **Verdicts**.

## [Unreleased]

What will be 0.1.0, the first release.

### Added

- Strength checks of one solid STEP part: safety factor, displacement and first natural frequency, with
  a verdict of pass, fail or inconclusive based on at least three meshes.
- Check files in YAML with units, and a JSON Schema for editors.
- The commands `run`, `inspect`, `materials` and `doctor`.
- A pytest plugin that collects `*.partcheck.yaml`, and the `partcheck_run` fixture.
- `partcheck mcp`, an MCP server for AI agents, with the `mcp` extra.
- `check` and `CheckFile.run` take `on_progress`, which is called before each slow step.
