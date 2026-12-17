# ElectroChem Lab 5.12 · Source snapshot

This repository contains the generic source and selected synthetic tests of the independent 0.5.12 preview. It does not include Windows binaries, private acceptance materials, local Git history, research datasets, or project files.

- **Register an explicit comparison CSV:** A current, verified saved comparison can produce a new CSV and a receipt for its exact saved entry. A receipt does not establish independent replicates, statistical significance, or publication eligibility.
- **Keep output and project persistence distinct:** The exported file is separate from the project. Save the project explicitly to retain its receipt. A later identity correction can flag a recorded result for review without scanning, rewriting, or replacing external files.
- **Preserve historical provenance:** Old comparisons stay read-only. File receipts and raw source copies do not create a new scientific result, and older exports are not automatically discovered.

With the pinned Windows scientific dependencies installed (see the requirements files), run `python -B -m electrochem_lab.workstation.launch5_12`. Use a separate `ELECTROCHEM_LAB5_12_STATE` and `MPLCONFIGDIR` when developing. Run `python -B -m unittest discover -s tests -v` for the included synthetic tests. Packaged acceptance tools and binaries are not distributed in this source snapshot.

Open older projects only as explicit copies. Never commit research files, attachments, original instrument CSVs, exports, screenshots, repositories, or credentials to this source mirror.
