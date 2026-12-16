# ElectroChem Lab: Source snapshot

This source-only snapshot corresponds to the independent local 0.5.8 preview. Windows binaries, internal acceptance artifacts, research/project files and private local Git history are not included. Use synthetic inputs only when developing.

- **Open a comparison from one verified rerun:** Choose a saved historical comparison and inspect its two exact fit identities. Pass only the one replacement, the original unaffected side, the original order and the original target concentration to ordinary Compare.
- **Require fresh scientific review:** The handoff neither saves nor exports; old notes and confirmations are not reused. Ordinary Compare still requires an explicit build, fresh review where applicable, and separate confirmation to save or export.
- **Keep the original record:** Reject stale or ambiguous parents and broken archive proofs rather than substituting a fit with the same label or numbers.

Run `python -B -m electrochem_lab.workstation.launch510` with the pinned Windows scientific dependencies (see requirements files). Use a separate `ELECTROCHEM_LAB510_STATE` and `MPLCONFIGDIR` when testing. Run `python -B -m unittest discover -s tests -v` for the synthetic tests. Packaged verification tools are not distributed here.

Open older projects only as explicit copies. Never commit real projects, documents, attachments, raw files, screenshots, or exports to this repository.
