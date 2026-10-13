"""Independent implementation of the Korkin single-layer GSIT benchmark
(T030, DECISIONS.md D011/D012/D013).

This subpackage is built directly from the frozen benchmark specification
(``tests/korkin/BENCHMARK_SPEC.md``,
``experiments/configs/t030_korkin_single_layer_benchmark.yaml``) and
published radiative-transfer/numerical-analysis mathematics — never from
the unlicensed upstream ``korkins/gsit`` repository's code structure
(CLAUDE.md §5; DECISIONS.md D011 "Implementation independence").

Coordinate/sign convention (DECISIONS.md D011/D012 — deliberately
independent of, and NOT the same as, ``venus_rt.rt.absorbing_slab``'s
convention, DECISIONS.md D009):

    tau  anchored at TOA (tau=0), increasing toward BOA (tau=tau0)
    mu < 0   ascending / upward-propagating / TOA-observed radiation
    mu > 0   descending / downward-propagating / BOA-observed radiation

This subpackage never imports from ``venus_rt.rt.absorbing_slab``, and
that module is never modified by anything here.

Modules are added incrementally as T030's subtasks (T030C onward)
complete; see TASK_QUEUE.md for the full decomposition. No RT physics
beyond what is listed there exists yet.
"""

from venus_rt.rt.korkin_single_layer.solver import (
    SingleLayerGSITConfig,
    SingleLayerGSITResult,
    solve_single_layer_gsit,
)

__all__ = [
    "SingleLayerGSITConfig",
    "SingleLayerGSITResult",
    "solve_single_layer_gsit",
]
