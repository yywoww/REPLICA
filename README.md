# REPLICA Anonymous Artifact

## Included material

- `instrumentation/`: application-side Input and Action instrumentation for five desktop applications.
- `instrumentation/common-sdk/`: the shared event schema, writer, privacy helpers, and Electron/Qt adapters.
- `analysis/`: interaction construction, normalized behavioral-feature extraction, Action exposure analysis, cross-validation, ablation, and seen/unseen-task evaluation.
- `tasks/`: the routine desktop-task prompts used by the experiment harness.
- `samples/`: five sanitized traces, one per application. Each trace contains five consecutive interactions from one public composite-task example.
- `scripts/`: deterministic trace sanitization and anonymity auditing.

The upstream application source trees, compiled applications, dependency directories, login-state baselines, backend databases, controller transcripts, screenshots, and complete raw traces are intentionally excluded.

## Applications

| Application | Framework | Public instrumentation entry points |
|---|---|---|
| Element | Electron | main-process input bridge, preload Input events, business Action catalog |
| OpenIM | Electron | renderer Input events, IPC bridge, messaging Actions |
| Litemall | Electron | preload Input events and commerce Actions |
| Store-POS | Electron | preload Input events and POS Actions |
| Tokodon | Qt/Kirigami | Qt event filter, signals, and social Actions |

## Quick checks

```bash
python3 -m pip install -r config/analysis-requirements.txt
bash scripts/audit-anonymity.sh
python3 analysis/build-window-features.py \
  --interactions samples/element.jsonl \
  --out /tmp/replica-public-features \
  --k 5
```

The sample data are deliberately small and are not intended to reproduce the paper's reported classification scores. They verify the public schema and analysis path without releasing private account state or raw user content.

## Rebuilding sanitized samples

Artifact maintainers can regenerate the public sample from a private interaction file:

```bash
node scripts/sanitize-interactions.mjs PRIVATE_INTERACTIONS.jsonl samples/
bash scripts/audit-anonymity.sh
```

The sanitizer pseudonymizes run and interaction identifiers, removes absolute timestamps and source paths, maps UI targets to generic categories, replaces keyboard values with nonlexical key classes, removes entered text, and normalizes pointer coordinates to the application view.

The released schema, adapters, analysis scripts, and samples use only Input events, business-level Action events, and non-feature metadata. Route changes, renderer readiness, generic focus events, and internal application state transitions are not Action boundaries.

## Configuration

No endpoint or credential is embedded in this repository. Copy `config/env.example` to a local ignored file and provide only the values required by the component being tested. Do not commit fixture credentials or authenticated application profiles.

## Double-blind notice

Repository history and artifact-specific authorship metadata are intentionally absent. Copyright notices already present in excerpts of upstream open-source applications are retained because they identify the upstream projects, not the anonymous artifact authors.
