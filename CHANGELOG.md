# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- The source server depends on `idfkit` 1.3.0 (previously 1.2.0) (#58). Its loaders return
  `AnyIDFDocument`, a subclass of `IDFDocument`; `new_document` states its return only in
  `@overload` declarations; and `ParseResult` holds its document in a type variable. The source
  server now anchors on the root document class, reads overloads from the library's source and
  stubs, and reads a generic result's fields through its arguments, so it recognises the same
  documents it did at 1.2.0.
- Annotations naming one of idfkit 1.3.0's document types now infer a document: `AnyIDFDocument`
  and its alias `IDFDocumentAllVersions`, a release's stand-in such as `IDFDocumentV24_1`, and a
  union of them such as `IDFDocumentSince24_1`. The names are read from the library, not written
  here.

### Fixed

- `parse_idf` and `parse_epjson` are recognised as returning a document. A parameter typed with a
  name idfkit imports only for type checkers had hidden their return annotations, which resolve
  on their own.
- Publishing a release now offers its idfkit level to the consumers that deliver this server
  (idfkit-plugin): `release.yml` calls `notify-dependents.yml` after the PyPI job, as idfkit-mcp's
  release does. Nothing called it before, so v0.5.0 and v0.5.1 were never offered and the plugin
  kept `idfkit-lsp==0.4.0`. A prerelease is not offered.

## [0.5.1] - 2026-11-13

The VS Code extension gains its Marketplace icon. Neither server changes; the Python and npm
packages are republished at this version only because the three artifacts share one tag.

### Added

- The VS Code extension carries an icon on the Marketplace listing: `marks/tile.png` from
  idfkit-brand at `identity-2026.5`, the tile the README header already uses.

## [0.5.0] - 2026-11-13

The VS Code extension is now packaged with the language service it needs, published to the Visual
Studio Marketplace, and no longer starts the source server on an interpreter that cannot run it.
The minimum versions rise to VS Code 1.90 and Node 20. Neither server gains or loses a capability.

### Added

- The README opens with the idfkit identity header at `identity-2026.5`: the mark, the
  repository's one sentence, the family links and the badge row. The `Identity` workflow
  (`.github/workflows/check-identity.yml`) holds the header to that tag on every pull request.
- `@idfkit/language-server` on npm and `idfkit-lsp` on PyPI open with the package header. The PyPI
  package gains a README, since its page had no description.
- `python -m idfkit_lsp --version` prints the source server's level and exits. It answers only
  after the server and its libraries have loaded, so its exit status says whether an interpreter
  can run the server.
- The release workflow packages the VS Code extension, checks the VSIX, attaches it to the GitHub
  release, and publishes that file to the Visual Studio Marketplace through Trusted Publishing, with
  no stored token, from a separate job that installs no project dependency. Prereleases are skipped.
  Publishing requires a Marketplace publisher and a Trusted Publishing policy, neither of which
  exists yet.
- Comment toggling for `.idf` files in VS Code, through a `language-configuration.json` holding the
  line comment marker and nothing else. No server can supply the marker, because the protocol has no
  such request, so it is recorded in `capabilities.json` as an editor-specific limitation and a
  protocol test holds it against the language service. Other editors configure their own marker.
- `make package` builds the VS Code extension from a clean checkout after `make install`, which now
  installs the root and client dependencies as well. `@vscode/vsce` is an exact-pinned development
  dependency.
- The `vsix` CI job builds the extension, unzips it outside the checkout, and fails if its model
  server does not advertise what `capabilities.json` marks present or warns on start.
  `tools/check_vsix.py` performs the check, and the protocol suite then runs against the packaged
  server.
- CI type-checks the client in a job of its own, and runs the protocol suite on Node 20.9.0.

### Changed

- The Marketplace listing is written for users. The extension description is one sentence, the
  manifest carries `keywords`, `homepage` and `bugs`, and the readme states what the extension does
  and how to install it before the capability tables. Development material moved to
  `CONTRIBUTING.md`.
- `make install` refuses a `server/uv.lock` that is out of date rather than rewriting it.
- The source server depends on `idfkit` 1.2.0 (previously 1.1.1) (#31).
- The minimum VS Code version is now 1.90 (previously 1.86). VS Code 1.90 is the first release on
  Electron 29, whose Node 20 runtime is the one the model server runs on by default. VS Code 1.86
  to 1.89 run Node 18, which the `engines.node` of the idfkit packages the model server depends
  on excludes.
- The minimum Node version of the npm package `@idfkit/language-server` is now 20 (previously 18),
  which matches `engines.node` in `@idfkit/core`, `@idfkit/idfkit` and `@idfkit/language` 0.4.0.
  `capabilities.json` and the readme state the same floor, and the bundle targets `node20`.
- `.vscodeignore` is an allowlist, so a new file in the repository stays out of the VSIX unless a
  line names it. Agent instructions, the Python server's source, tool configuration, `levels.json`
  and the source maps of the two bundles no longer ship, and neither does anything under `.claude/`,
  including a git worktree there.

### Fixed

- The client no longer passes `--stdio` to the model server twice. `TransportKind.stdio` adds the
  argument, so it is no longer also written in `args`.
- `idfkit-lsp/versions` from the model server no longer reports `null` for `vscode-languageserver`
  and `vscode-languageserver-textdocument` in a VSIX. Both are compiled into the bundle, so the build
  now records each level from the installed manifest and the server reports that level. An npm
  install previously reported the copy in `node_modules`, which the bundle does not load.
- The bundles in the VSIX and the npm package no longer end in a `sourceMappingURL` comment naming a
  map neither ships. `tools/check_vsix.py` and `tools/check_package.py` now fail on such a comment.
  `make build` and `npm run watch` keep the linked source map for debugging a checkout. `make package`
  and `npm pack` overwrite the local bundles without it, so run `make build` again before debugging.
- The packaged VS Code extension now carries the language service. A VSIX built with `vsce package`
  contained no `@idfkit` package, so the model server could not resolve `@idfkit/idfkit` and
  advertised no model text capability. The prepublish step now installs the locked dependencies of
  the client and the model server, and `.vscodeignore` keeps `@idfkit/idfkit`, `@idfkit/core`,
  `@idfkit/language` and `@idfkit/schemas` while leaving every other package in
  `model-server/node_modules` out. The npm package `@idfkit/language-server` is unchanged.
- The extension asks the configured interpreter that question before starting the source server.
  When the interpreter cannot run it, the server is not started, the reason goes to the output
  channel, and one information message appears per interpreter when a Python file is open. This
  replaces the error notification, the five restarts, and the unhandled rejections that every Python
  file used to cause on a machine without the server. The model server is not affected.
- A source server that closes during startup is no longer restarted.
- **idfkit: Restart Language Servers** now reads `idfkitLsp.pythonPath` again, so a corrected setting
  takes effect without reloading the window. **idfkit: Open Documentation** now says why it cannot
  answer when the source server is not running.
- Clearing `idfkitLsp.pythonPath` now means `python3`, as the setting's comment in the client always
  said, rather than an empty command.

## [0.4.0] - 2026-10-30

The model server can now be installed from npm, so editors other than VS Code can run it without
cloning this repository. Neither server gains or loses a capability.

### Added

- The model server is published to npm as `@idfkit/language-server`, so an editor other than VS Code
  can install it without cloning this repository. Installing it puts `idfkit-language-server` on
  the path; run it with `--stdio`. The package carries its own copy of `capabilities.json`, made
  from the root file each time it is packed. Releases publish it beside the PyPI package, from the
  same tag (#33, #34).

### Changed

- The model server depends on `@idfkit/idfkit` 0.4.0, pinned exactly, and reaches the library and
  its language service only through that name. It no longer falls back to `@idfkit/core` and
  `@idfkit/language` under their own names, which it did while the facade was not on npm. A
  missing install now asks for `@idfkit/idfkit` and `@idfkit/language` (#34).
- The model server's package was renamed from `@idfkit/lsp-model-server` to
  `@idfkit/language-server`, which is also the name it reports in `serverInfo` (#34).

## [0.3.0] - 2026-10-19

This release moves both servers to the current library levels. Neither server gains or loses a
capability.

### Changed

- The source server now requires idfkit 1.1.1, pinned exactly (0.2.0 required 1.0.0rc1). Give it an
  environment of its own if your project runs a different idfkit.
- The model server now resolves `@idfkit/core` and `@idfkit/language` at 0.4.0 (0.2.0 resolved
  0.2.0).
- The model server looks for the idfkit facade as `@idfkit/idfkit`, and its subpaths as
  `@idfkit/idfkit/language` and `@idfkit/idfkit/node`, instead of `idfkit`. npm refused the unscoped
  name. Until the facade is published, the model server still falls back to `@idfkit/core` and
  `@idfkit/language` under their own names.

## [0.2.0] - 2026-09-11

The first release published to PyPI. `pip install idfkit-lsp` installs the source server, the
language server for Python code that uses idfkit.

### Added

- A second language server for EnergyPlus model text. It runs on the editor's own Node runtime,
  wraps `@idfkit/language`, and answers token classification, findings, completion, explanations and
  declaration lookup. It ships inside the editor extension; the PyPI package is the source server
  only.
- `capabilities.json`, the single declaration of what each server advertises. It travels inside the
  Python package, and the test suite holds both servers to it in both directions.
- An `idfkit-lsp/versions` request, which reports the server's version and the library levels it
  read.
- An MIT licence file, included in the published wheel.

### Changed

- The source server reads the calls that produce a document, and the type names it recognises, from
  the installed idfkit rather than from a table kept in this repository. A new idfkit release no
  longer needs a matching edit here.
- The source server now requires idfkit 1.0.0rc1, pinned exactly (0.1.0 used idfkit 0.8.0). Give it
  an environment of its own if your project runs a different idfkit.

### Fixed

- The package can be built and published. Building it previously failed, because the source
  distribution could not carry the `capabilities.json` the server reads at start-up.
- `idfkit_lsp.__version__` reported `0.1.0` in the 0.2.0 sources. It is now read from the installed
  distribution.
- When the language service is missing, the message now names `@idfkit/language`, which can be
  installed, instead of the `idfkit` npm package, which has not been published.

## [0.1.0] - 2026-04-16

The first release, published on GitHub with a VS Code extension.

### Added

- A language server for Python code that uses idfkit, and a VS Code extension that starts it.
- Completion for object type names, field attributes and keyword arguments, with each field's
  documentation, units and constraints.
- Hover documentation for object types, field attributes and inferred variables, with links to the
  EnergyPlus documentation.
- Signature help for `doc.add()` calls, listing required and optional fields.
- Type inference that follows `IDFDocument`, `IDFCollection` and `IDFObject` through assignments,
  subscripts, method calls and loops.
- An "Open Documentation" command in the VS Code extension.

[unreleased]: https://github.com/idfkit/idfkit-lsp/compare/v0.5.0...HEAD
[0.5.1]: https://github.com/idfkit/idfkit-lsp/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/idfkit/idfkit-lsp/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/idfkit/idfkit-lsp/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/idfkit/idfkit-lsp/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/idfkit/idfkit-lsp/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/idfkit/idfkit-lsp/releases/tag/v0.1.0
