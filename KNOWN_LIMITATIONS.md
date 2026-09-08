# Known Limitations

This document tracks known, currently-unresolved limitations of the Venus-RT solver, retrieval pipeline and datasets. It is updated as validation work proceeds (CLAUDE.md §42 requires assumptions to be documented before a task is DONE).

Entries should state: the limitation, its scientific consequence, current evidence, and whether it is EVIDENCE REQUIRED, SENSITIVITY TEST REQUIRED, or accepted with justification.

## Status

No implementation exists yet, so no solver-specific limitations have been characterized.

## Assumptions inherited from CLAUDE.md §7 that require evidence before Venus-specific work begins

* LTE — EVIDENCE REQUIRED
* Plane-parallel geometry — EVIDENCE REQUIRED
* One-dimensional atmospheric structure — EVIDENCE REQUIRED
* Scalar vs. vector radiative transfer — EVIDENCE REQUIRED
* Lambertian surface treatment — EVIDENCE REQUIRED
* Atmospheric horizontal homogeneity — EVIDENCE REQUIRED
* Cloud particle size distributions — EVIDENCE REQUIRED
* H2SO4 optical constants — EVIDENCE REQUIRED
* Surface temperature treatment — EVIDENCE REQUIRED
* CO2 line shapes and far wings — EVIDENCE REQUIRED
* Continuum/CIA parameterizations — EVIDENCE REQUIRED
* Gas mixing-ratio profiles — EVIDENCE REQUIRED
* Vertical discretization — SENSITIVITY TEST REQUIRED
* Angular quadrature — SENSITIVITY TEST REQUIRED
* Spectral sampling — SENSITIVITY TEST REQUIRED
* VIRTIS spectral response — EVIDENCE REQUIRED
* Wavelength calibration — EVIDENCE REQUIRED
* Observational geometry filters — EVIDENCE REQUIRED

Each item should be resolved (with evidence, a sensitivity-test run ID, or an explicit accepted-limitation note) as the corresponding development-hierarchy stage (CLAUDE.md §3) is reached, not before.
