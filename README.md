# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.6 preview. Windows binaries, internal acceptance artifacts, research/project files and private local Git history are not included. Use synthetic inputs only when developing.

- **Continue an exact plan:** Home can identify a follow-on C plan by its stable source, even when other plans share its title. Review the generating A/B comparison, research task, source status and current plan alongside its original intent.
- **First execution:** Preview before explicit confirmation. Only one blank execution is registered. Planned conditions remain separate from measurements; sample, electrode, batch and acquisition identities are not inherited. Reopen the saved record by exact ID.
- **Trace without promoting history:** Existing corrections, evidence links and research notes stay readable, but historic or unverified evidence does not silently become current. No automatic research conclusions are generated.

From this checkout, run `python -B -m electrochem_lab.workstation.launch56` with the pinned Windows scientific dependencies installed (see requirements files). Use a separate `ELECTROCHEM_LAB56_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the included synthetic tests. Packaged verification tools are not distributed in the snapshot.

Open older projects only as explicit copies. Do not commit real research projects, unpublished documents, attachments, raw files or exports here.
