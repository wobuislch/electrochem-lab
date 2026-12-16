# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.8 preview. Windows binaries, internal acceptance artifacts, research/project files and private local Git history are not included. Use synthetic inputs only when developing.

- **Recompute one explicitly selected affected fit:** After a confirmed curve association correction, choose the original fit and review its full input group, original window, units and method. Reuse the existing scientific kernel only when the original recipe and other evidence still agree.
- **Keep old evidence read-only:** Store a new linked run and fit without changing previous runs, unrelated fits, comparison state, notes or existing files. This does not automatically compare or export anything.
- **Reject ambiguity:** Stale previews, different preparation batches, changed scientific metadata and invalid embedded raw or mapped-curve checks block the update. Cancellation before the commit does not append results.

Run `python -B -m electrochem_lab.workstation.launch59` with the pinned Windows scientific dependencies (see requirements files). Use a separate `ELECTROCHEM_LAB59_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the synthetic tests. Packaged verification tools are not distributed here.

Open older projects only as explicit copies. Never commit real projects, documents, attachments, raw files, screenshots, or exports to this repository.
