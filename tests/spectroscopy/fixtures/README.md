# Spectroscopy test fixtures

`synthetic_co2_hitran160.par` — 5 SYNTHETIC HITRAN 160-character records
(T130, DECISIONS.md D052). Every value was invented to exercise the
parser's field positions (all isotopologue codes incl. `0`, `A`, `B`;
Fortran forms such as `.0712` and `-.005432`; a full-width 12-character
wavenumber; blank reference fields; a non-blank line-mixing flag). The
quanta strings are prefixed `SYN`/`SYNTH` to make the synthetic origin
obvious.

These are NOT HITRAN/HITEMP data and carry no physical meaning. No
third-party database content is copied here.

SHA-256: `7a5290e43cf547b3c5c8ac163e798b0c4a79d9ac9be90c282ae40e69a1d83c9c`
