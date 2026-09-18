"""Vertically inhomogeneous (multilayer) scalar radiative-transfer package
(T040, TASK_QUEUE.md, DECISIONS.md D038).

Built independently from ``tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`` (a
read-only specification of ``korkins/gsit_multilayer``, never vendored --
CLAUDE.md §5; DECISIONS.md D038) and this project's own already-validated
``venus_rt.rt.korkin_single_layer`` primitives (T030, VALIDATION_MATRIX.md
V2 PASS) -- never a translation or port of upstream source.

T040B (this stage) provides only the vertical PROFILE / LAYER data model
(``vertical_profile.py``) and a small benchmark-input adapter
(``korkin_multilayer_benchmark_adapter.py``). No element-layer splitting
(T040C), direct-beam propagation (T040D), single scattering (T040E),
Fourier scattering operators (T040F), Gauss-Seidel sweeps (T040G+), or
benchmark-comparison RT solution exists in this package yet -- see
TASK_QUEUE.md for the full decomposition.
"""
