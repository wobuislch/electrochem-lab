# ElectroChem Lab 5.13 · Source snapshot

This private repository stores the generic source and selected synthetic tests for the independent 5.13 preview, not scientific data, saved projects, research exports, local history, logs, packaged executables, or personal settings.

- **Resume an exact figure.** An explicitly chosen formally saved comparison can become a versioned figure layout. Reopening restores the same frozen A/B observations, model curves, residuals, units and source IDs without a new fit. A layout can be reused without inheriting samples or results.
- **Keep provenance and publication distinct.** Exporting a current eligible figure creates a new SVG; an exact file receipt is separate and requires a project save. A corrected source can make the old figure historical without changing any previous file. A receipt is not a signature or a scientific conclusion.
- **Protect earlier work.** Open an .ecl5_12 project only as an explicit independent .ecl5_13 copy. Older stable entries are not replaced by this preview.

With the pinned Windows scientific dependencies installed (see the requirements files), run: python -B -m electrochem_lab.workstation.launch5_13. Use isolated ELECTROCHEM_LAB5_13_STATE and MPLCONFIGDIR directories during development. Run: python -B -m unittest discover -s tests -v. The included tests use synthetic data. Packaged acceptance helpers and the Windows distribution are not part of this source snapshot.

Keep all research datasets, project archives, screenshots, outputs, private paths, and credentials out of this repository.
