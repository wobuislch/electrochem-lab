# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.7 preview. Windows binaries, internal acceptance artifacts, research/project files and private local Git history are not included. Use synthetic inputs only when developing.

- **Rejoin a specific execution:** Review the original planning question and current C record without substituting a same-name experiment or historical A/B result.
- **Check evidence separately:** Planned, legacy text, partial, confirmed and conflicting actual conditions appear separately. Exact samples, electrodes, acquisitions and curves are shown through their recorded links; unresolved data do not gain a guessed identity.
- **Verify one selected archive:** Check the stored copy and mapped curve digest without reading the external original or validating scientific readiness. Minimum recorded information is not comparison or publication eligibility.

From this checkout, run `python -B -m electrochem_lab.workstation.launch57` with the pinned Windows scientific dependencies (see requirements files). Use a separate `ELECTROCHEM_LAB57_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the included synthetic tests. Packaged verification tools are not distributed in this snapshot.

Open older projects only as explicit copies. Do not commit real research projects, unpublished documents, attachments, raw files or exports here.
