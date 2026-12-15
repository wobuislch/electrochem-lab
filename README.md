# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.4 preview. The Windows binaries, full private workstation checkout, installation profiles, real measurements, research reports, audit artifacts, and previous local Git history are not included. Use minimal synthetic inputs for development.

- **Continue work:** Home can direct you to a specific deferred matrix row or evidence item.
- **Correct conditions:** Preview the impact before approving a correction to confirmed conditions or the method. Old results remain readable; they cannot be republished using the new record, and previous exports are not rewritten. Explicit reanalysis uses the original selected acquisition cohort and window.
- **Trace results:** View the stored analysis-time source and the current record separately. A label is not acquisition, sample, or electrode identity. The comparison is descriptive and does not establish independent replication or significance.

From this checkout, run `python -B -m electrochem_lab.workstation.launch54` with the NumPy, SciPy, Matplotlib, PySide6 Essentials and PyQtGraph dependencies installed. The adjacent requirements files record the Windows preview’s pinned versions. Use a separate `ELECTROCHEM_LAB54_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the included synthetic regression subset. Packaged Windows verification helpers are not distributed in this source-only repository.

Only explicit copies of older projects should be opened in the new version. Do not commit research project files, raw instrument files, reports, drafts, attachments or exports here.
