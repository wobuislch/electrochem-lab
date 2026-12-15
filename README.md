# ElectroChem Lab: Source snapshot

This source-only snapshot matches the independent local 0.5.5 preview. Windows binaries, internal acceptance artifacts, full workstation checkout, research files, and private local Git history are not included. Use synthetic inputs only for development.

- **Continue work:** Home can route to a particular deferred matrix row or missing evidence item.
- **Correct and trace:** Record an explicit correction after previewing its impact. Old results and files are not rewritten. Open analysis-time source data and the current record separately.
- **Plan the next study:** Record observations, possible explanations, evidence gaps, and next actions next to a saved A/B comparison. Choose just one open action with eligible evidence to create a C plan, then reopen that plan to trace the exact original comparison. A plan is not an execution record; it does not inherit raw files, measured conditions, sample/electrode/acquisition IDs, or A/B results. Historical evidence remains readable but is not automatically promoted.

From this checkout, run `python -B -m electrochem_lab.workstation.launch55` with the pinned Windows scientific dependencies installed (see the requirements files). Use a separate `ELECTROCHEM_LAB55_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the included synthetic regression subset. Packaged verification helpers are not distributed in this snapshot.

Open older projects only as explicit copies. Do not commit real research projects, drafts, attachments, raw files, or exports here.
