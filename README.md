# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.8 preview. Windows binaries, internal acceptance artifacts, research/project files and private local Git history are not included. Use synthetic inputs only when developing.

- **Keep the provenance of explicit comparison revisions:** Save a reviewed new comparison and one append-only relation together, pointing to the exact historical comparison and the confirmed rerun.
- **Preserve history:** Read the original comparison and rerun receipt after reopening without updating previous results, treating historical evidence as currently publishable, or altering already exported files. Identical snapshots with distinct annotations retain separate identities.
- **Never infer missing lineage:** Ordinary comparison saves and older projects do not gain links automatically.

Run `python -B -m electrochem_lab.workstation.launch5_11` with the pinned Windows scientific dependencies (see requirements files). Use a separate `ELECTROCHEM_LAB5_11_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the synthetic tests. Packaged verification tools are not distributed here.

Open older projects only as explicit copies. Never commit real projects, documents, attachments, raw files, screenshots, or exports to this repository.
