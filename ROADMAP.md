# Roadmap

This is a high-level, non-authoritative overview. TASK_QUEUE.md is authoritative for what is actively being worked on; VALIDATION_MATRIX.md is authoritative for validation status. CLAUDE.md §26 says to read this file only when necessary — the day-to-day state lives in AGENT_STATE.md.

The roadmap mirrors the scientific development hierarchy in CLAUDE.md §3:

1. Elementary mathematical/physical invariants — `tests/invariants/`
2. Analytic radiative-transfer solutions — `tests/analytic/`
3. Original Korkin GSIT benchmarks — `tests/korkin/`
4. Korkin multilayer benchmarks — `tests/multilayer/`
5. Thermal atmospheric emission
6. Thermally emitting and reflecting lower boundary
7. Multilayer Venus atmosphere
8. Line-by-line gas absorption
9. Venus-specific continuum/far-wing absorption
10. Molecular scattering
11. H2SO4 aerosol/cloud scattering
12. Coupled surface-atmosphere solution
13. VIRTIS geometry and spectral response
14. Published Venus atmospheric spectra
15. Comparison with an independent RT implementation (ARTS) — `tests/arts/`
16. Multi-spectrum retrieval — `tests/retrieval/`
17. Atmospheric/cloud uncertainty propagation
18. Surface emissivity retrieval
19. Validation on held-out VIRTIS observations
20. Geological and compositional interpretation

Each numbered stage corresponds to one or more entries in VALIDATION_MATRIX.md (V0–V10) and must satisfy its validation gate before the next stage is trusted (CLAUDE.md §3, §18). Do not reorder stages because a later one looks more scientifically interesting.

Current position: Stage 0 (infrastructure/scaffold). No stage above has started.
