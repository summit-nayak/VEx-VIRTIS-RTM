"""Alias package for the Multilayer Korkin GSIT solver (T250).

All production symbols live in `venus_rt.rt.multilayer.solver`. This
package re-exports them unchanged so that callers can import from either
location without change:

    from venus_rt.rt.korkin_multilayer.solver import solve_multilayer_gsit
    # OR
    from venus_rt.rt.multilayer.solver import solve_multilayer_gsit
"""
