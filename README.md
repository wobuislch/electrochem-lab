# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.8 preview. Windows binaries, internal acceptance artifacts, research/project files and private local Git history are not included. Use synthetic inputs only when developing.

- **Correct one explicit curve association:** Select a previously linked curve and another confirmed, available acquisition of the same execution. Review before/after identities, affected outputs and reason, then confirm. No raw values, measurements, or sample records are rewritten.
- **Keep lineage:** A correction adds an audit event and retires dependent historical comparisons from regular publishing. Different fits from the same run are handled according to their actual inputs. Old results remain viewable; undisturbed evidence is not invalidated by a badge or title change alone.
- **Fail closed:** Independent labels and unclear legacy imports are not overwritten. One attached curve, confirmed identities and an intact stored archive are required. A later manual correction does not erase history.

Run `python -B -m electrochem_lab.workstation.launch58` with the pinned Windows scientific dependencies (see requirements files). Use a separate `ELECTROCHEM_LAB58_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the synthetic tests. Packaged verification tools are not distributed here.

Open older projects only as explicit copies. Never commit real projects, documents, attachments, raw files, screenshots, or exports to this repository.
