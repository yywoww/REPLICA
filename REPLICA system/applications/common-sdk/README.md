# Shared Telemetry Components

This directory contains the schema, writer, privacy filter, and adapters used by
the released application instrumentation. REPLICA constructs its fingerprints
from Input events and business-level Action events.

The public schema contains only Input events, business-level Action events, and
non-feature metadata. It intentionally excludes internal route and application-state records.

The privacy filter rejects credential-like and raw-content fields. Public
application adapters additionally emit edit lengths and nonlexical key classes
instead of entered text or character-level key values.

From the artifact root, install the package locally with:

```bash
python3 -m pip install -e "REPLICA system/applications/common-sdk"
```

The Electron and Qt integration excerpts are under the sibling application
directories. The canonical feature extractor is `analysis/build-window-features.py`.
