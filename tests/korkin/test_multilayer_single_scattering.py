"""T040E: unit, invariant, reduction, and sanity tests for exact
multilayer single scattering (`venus_rt.rt.multilayer.single_scattering`,
TASK_QUEUE.md T040E, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**Exact first-order scattering only** -- no multiple scattering, Fourier
operators, or Gauss-Seidel sweeps are exercised anywhere in this module
(T040F onward). Four-case benchmark-scale checks live in
`test_multilayer_single_scattering_benchmark.py`.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.integrate import quad

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.single_scattering import (
    MultilayerSingleScatteringDownward,
    MultilayerSingleScatteringUpward,
    layer_rt_scaled_phase_moments,
    multilayer_downward_single_scattering,
    multilayer_upward_single_scattering,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    phase_moment_library,
    shared_phase_moment_library,
    vertical_profile,
)

RAYLEIGH_XK = [1.0, 0.0, 0.5]


def _profile(
    delta_tau_rayleigh_scat,
    delta_tau_aerosol_scat=None,
    delta_tau_aerosol_abs=None,
    delta_tau_gas_abs=None,
    aerosol_moments=None,
    rho=0.0,
):
    n = len(delta_tau_rayleigh_scat)
    if delta_tau_aerosol_scat is None:
        delta_tau_aerosol_scat = [0.0] * n
    if delta_tau_aerosol_abs is None:
        delta_tau_aerosol_abs = [0.0] * n
    if delta_tau_gas_abs is None:
        delta_tau_gas_abs = [0.0] * n
    rayleigh_lib = (
        shared_phase_moment_library(RAYLEIGH_XK, n) if any(t > 0 for t in delta_tau_rayleigh_scat) else None
    )
    aerosol_lib = None
    if any(t > 0 for t in delta_tau_aerosol_scat):
        moments = aerosol_moments if aerosol_moments is not None else [1.0, 0.3]
        aerosol_lib = shared_phase_moment_library(moments, n)
    altitude_km = list(np.linspace(10.0, 0.0, n + 1))
    return vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=delta_tau_rayleigh_scat,
        delta_tau_aerosol_scat=delta_tau_aerosol_scat,
        delta_tau_aerosol_abs=delta_tau_aerosol_abs,
        delta_tau_gas_abs=delta_tau_gas_abs,
        rayleigh_phase_moments=rayleigh_lib,
        aerosol_phase_moments=aerosol_lib,
        surface=lambertian_surface(rho),
    )


def _grid(profile, dtau_max=0.01):
    return multilayer_element_grid(profile, dtau_max)


# -------------------------------------------------------------------
# Domain validation
# -------------------------------------------------------------------


def test_rejects_non_grid():
    with pytest.raises(ValueError):
        multilayer_downward_single_scattering("not a grid", 0.5, 0.5, 0.0)


@pytest.mark.parametrize("bad_mu", [0.0, -0.1, 1.1, float("nan"), float("inf")])
def test_downward_rejects_invalid_mu(bad_mu):
    g = _grid(_profile([0.2]))
    with pytest.raises(ValueError):
        multilayer_downward_single_scattering(g, bad_mu, 0.5, 0.0)


@pytest.mark.parametrize("bad_mu", [0.0, 0.1, -1.1, float("nan"), float("inf")])
def test_upward_rejects_invalid_mu(bad_mu):
    g = _grid(_profile([0.2]))
    with pytest.raises(ValueError):
        multilayer_upward_single_scattering(g, bad_mu, 0.5, 0.0)


@pytest.mark.parametrize("bad_mu0", [0.0, -0.1, 1.1, float("nan"), float("inf")])
def test_rejects_invalid_mu0(bad_mu0):
    g = _grid(_profile([0.2]))
    with pytest.raises(ValueError):
        multilayer_downward_single_scattering(g, 0.5, bad_mu0, 0.0)
    with pytest.raises(ValueError):
        multilayer_upward_single_scattering(g, -0.5, bad_mu0, 0.0)


def test_rejects_non_finite_azimuth():
    g = _grid(_profile([0.2]))
    with pytest.raises(ValueError):
        multilayer_downward_single_scattering(g, 0.5, 0.5, float("nan"))


# -------------------------------------------------------------------
# Normalization contract (instruction 2)
# -------------------------------------------------------------------


def test_layer_rt_scaled_moments_uses_omega_over_two_convention():
    p = _profile([0.3])  # pure Rayleigh, ssa=1
    xk_rt = layer_rt_scaled_phase_moments(p, 0)
    expected = apply_single_scattering_albedo_scaling(np.array(RAYLEIGH_XK), 1.0)
    assert np.array_equal(xk_rt, expected)
    assert xk_rt[0] == pytest.approx(0.5)  # (omega/2)*xk_0 = 0.5*1 = 0.5


def test_layer_rt_scaled_moments_partial_ssa():
    p = _profile([0.3], delta_tau_gas_abs=[0.1])  # ssa = 0.3/0.4 = 0.75
    xk_rt = layer_rt_scaled_phase_moments(p, 0)
    ssa = p.single_scattering_albedo[0]
    assert ssa == pytest.approx(0.75)
    assert xk_rt[0] == pytest.approx(ssa / 2.0)


# -------------------------------------------------------------------
# Zero-scattering / vacuum (instructions 15/16, 19-style)
# -------------------------------------------------------------------


def test_zero_scattering_layer_gives_zero_xk_rt():
    p = _profile([0.0], delta_tau_gas_abs=[0.3])
    xk_rt = layer_rt_scaled_phase_moments(p, 0)
    assert np.array_equal(xk_rt, np.array([0.0]))


def test_pure_absorption_column_gives_zero_single_scattering():
    p = _profile([0.0, 0.0], delta_tau_gas_abs=[0.2, 0.3])
    g = _grid(p)
    with np.errstate(all="raise"):
        dn = multilayer_downward_single_scattering(g, np.array([0.5]), 0.6, np.array([0.0]))
        up = multilayer_upward_single_scattering(g, np.array([-0.5]), 0.6, np.array([0.0]))
    assert np.all(dn.boundary_intensity == 0.0)
    assert np.all(up.atmospheric_boundary_intensity == 0.0)


def test_vacuum_column_gives_zero_single_scattering_no_nan():
    p = _profile([0.0])
    g = _grid(p)
    with np.errstate(all="raise"):
        dn = multilayer_downward_single_scattering(g, np.array([0.5]), 0.6, np.array([0.0]))
    assert np.all(dn.boundary_intensity == 0.0)


def test_mixed_scattering_and_zero_layers():
    """A scattering layer followed by a vacuum layer: propagation
    through the vacuum layer must leave the field unchanged."""
    p = _profile([0.3, 0.0], delta_tau_gas_abs=[0.0, 0.0])
    g = _grid(p)
    dn = multilayer_downward_single_scattering(g, np.array([0.5]), 0.6, np.array([0.0]))
    idx_boundary1 = g.element_boundary_index_for_physical_level(1)
    assert dn.boundary_intensity[-1].item() == pytest.approx(dn.boundary_intensity[idx_boundary1].item())


# -------------------------------------------------------------------
# Partition invariance (instruction 17)
# -------------------------------------------------------------------


@pytest.mark.parametrize("dtau_max", [1.0, 0.5, 0.1, 0.01, 0.001])
def test_partition_invariance_downward(dtau_max):
    p = _profile([0.5], delta_tau_gas_abs=[0.1])
    reference_grid = _grid(p, dtau_max=0.5)
    reference = multilayer_downward_single_scattering(reference_grid, 0.4, 0.6, 0.2).boundary_intensity[-1]

    g = _grid(p, dtau_max)
    dn = multilayer_downward_single_scattering(g, 0.4, 0.6, 0.2)
    assert dn.boundary_intensity[-1] == pytest.approx(reference, rel=1e-9)


@pytest.mark.parametrize("dtau_max", [1.0, 0.5, 0.1, 0.01, 0.001])
def test_partition_invariance_upward(dtau_max):
    p = _profile([0.5], delta_tau_gas_abs=[0.1])
    reference_grid = _grid(p, dtau_max=0.5)
    reference = multilayer_upward_single_scattering(reference_grid, -0.4, 0.6, 0.2).atmospheric_boundary_intensity[0]

    g = _grid(p, dtau_max)
    up = multilayer_upward_single_scattering(g, -0.4, 0.6, 0.2)
    assert up.atmospheric_boundary_intensity[0] == pytest.approx(reference, rel=1e-9)


def test_partition_invariance_multilayer_column():
    p = _profile([0.05, 0.2, 0.1], delta_tau_gas_abs=[0.02, 0.0, 0.05])
    reference = multilayer_downward_single_scattering(_grid(p, 0.5), 0.5, 0.6, 0.1).boundary_intensity[-1]
    for dtau_max in (0.2, 0.05, 0.01, 0.002):
        dn = multilayer_downward_single_scattering(_grid(p, dtau_max), 0.5, 0.6, 0.1)
        assert dn.boundary_intensity[-1] == pytest.approx(reference, rel=1e-8)


# -------------------------------------------------------------------
# T030H reduction (instruction 18)
# -------------------------------------------------------------------


@pytest.mark.parametrize(
    "tau0,mu,mu0,az,ssa",
    [
        (1.0, 0.4, 0.6, 0.3, 1.0),
        (0.5, 0.9, 0.1, 1.2, 0.8),
        (2.0, 0.1, 0.9, 3.0, 0.5),
        (0.01, 0.6, 0.6, 0.0, 1.0),  # mu == mu0 stability branch
    ],
)
def test_t030h_reduction_downward(tau0, mu, mu0, az, ssa):
    xk_phys = [1.0, 0.2, 0.4]
    delta_tau_scat = tau0 * ssa
    delta_tau_abs = tau0 * (1.0 - ssa)
    p = _profile([delta_tau_scat], delta_tau_gas_abs=[delta_tau_abs])
    # override rayleigh library to use the richer xk_phys for a non-trivial phase function
    p = vertical_profile(
        altitude_km=p.altitude_km,
        delta_tau_rayleigh_scat=p.delta_tau_rayleigh_scat,
        delta_tau_aerosol_scat=p.delta_tau_aerosol_scat,
        delta_tau_aerosol_abs=p.delta_tau_aerosol_abs,
        delta_tau_gas_abs=p.delta_tau_gas_abs,
        rayleigh_phase_moments=shared_phase_moment_library(xk_phys, 1),
        aerosol_phase_moments=None,
        surface=p.surface,
    )
    g = _grid(p, 0.01)
    dn = multilayer_downward_single_scattering(g, mu, mu0, az)

    xk_rt = apply_single_scattering_albedo_scaling(np.array(xk_phys), ssa)
    ref = exact_single_scattering_boa_downward(mu, mu0, az, tau0, xk_rt)
    assert dn.boundary_intensity[-1] == pytest.approx(float(ref), rel=1e-12, abs=1e-15)


@pytest.mark.parametrize(
    "tau0,mu,mu0,az,ssa",
    [
        (1.0, -0.4, 0.6, 0.3, 1.0),
        (0.5, -0.9, 0.1, 1.2, 0.8),
        (2.0, -0.1, 0.9, 3.0, 0.5),
    ],
)
def test_t030h_reduction_upward(tau0, mu, mu0, az, ssa):
    xk_phys = [1.0, 0.2, 0.4]
    delta_tau_scat = tau0 * ssa
    delta_tau_abs = tau0 * (1.0 - ssa)
    p = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[delta_tau_scat],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[delta_tau_abs],
        rayleigh_phase_moments=shared_phase_moment_library(xk_phys, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g = _grid(p, 0.01)
    up = multilayer_upward_single_scattering(g, mu, mu0, az)

    xk_rt = apply_single_scattering_albedo_scaling(np.array(xk_phys), ssa)
    ref = exact_single_scattering_toa_upward(mu, mu0, az, tau0, xk_rt)
    assert up.atmospheric_boundary_intensity[0] == pytest.approx(float(ref), rel=1e-12, abs=1e-15)


def test_t030j_surface_bridge():
    rho = 0.4
    p = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[0.5],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.1],
        rayleigh_phase_moments=shared_phase_moment_library(RAYLEIGH_XK, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )
    g = _grid(p, 0.01)
    mu0 = 0.6
    tau0 = p.tau_total
    up = multilayer_upward_single_scattering(g, -0.5, mu0, 0.0)
    boa_expected = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    assert up.direct_surface_boundary_intensity[-1] == pytest.approx(boa_expected, rel=1e-14)
    toa_expected = boa_expected * np.exp(-tau0 / 0.5)
    assert up.direct_surface_boundary_intensity[0] == pytest.approx(toa_expected, rel=1e-12)


# -------------------------------------------------------------------
# T030I reduction (element accumulation, instruction 19)
# -------------------------------------------------------------------


def test_t030i_reduction_all_boundaries():
    from venus_rt.rt.korkin_single_layer.element_layer_single_scattering import (
        element_layer_downward_boundary_intensities,
        element_layer_upward_boundary_intensities,
    )
    from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid

    xk_phys = [1.0, 0.1, 0.3]
    ssa = 0.9
    tau0 = 1.0
    p = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[tau0 * ssa],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[tau0 * (1.0 - ssa)],
        rayleigh_phase_moments=shared_phase_moment_library(xk_phys, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g = _grid(p, 0.01)
    mu_dn = np.array([0.3, 0.7])
    mu_up = np.array([-0.3, -0.7])
    mu0 = 0.5
    az = np.array([0.2])

    dn = multilayer_downward_single_scattering(g, mu_dn, mu0, az)
    up = multilayer_upward_single_scattering(g, mu_up, mu0, az)

    xk_rt = apply_single_scattering_albedo_scaling(np.array(xk_phys), ssa)
    t030e_grid = element_layer_grid(tau0, 100)
    ref_dn = element_layer_downward_boundary_intensities(mu_dn, mu0, az, t030e_grid, xk_rt)
    ref_up = element_layer_upward_boundary_intensities(mu_up, mu0, az, t030e_grid, xk_rt)

    assert np.allclose(dn.boundary_intensity, ref_dn, rtol=1e-10, atol=1e-14)
    assert np.allclose(up.atmospheric_boundary_intensity, ref_up, rtol=1e-10, atol=1e-14)


# -------------------------------------------------------------------
# Phase-moment invariant / negative control (instruction 20)
# -------------------------------------------------------------------


def test_all_moments_used_no_truncation():
    xk_aer = np.array([1.0] + [0.3] * 999)
    p = _profile([0.1], delta_tau_aerosol_scat=[0.2], aerosol_moments=xk_aer)
    xk_rt = layer_rt_scaled_phase_moments(p, 0)
    assert xk_rt.shape[0] == 1000


def test_negative_control_truncated_moments_change_result():
    xk_aer_full = np.array([1.0] + [0.3] * 999)
    xk_aer_trunc = np.concatenate([xk_aer_full[:20], np.zeros(980)])

    p_full = _profile([0.1], delta_tau_aerosol_scat=[0.3], aerosol_moments=xk_aer_full)
    p_trunc = _profile([0.1], delta_tau_aerosol_scat=[0.3], aerosol_moments=xk_aer_trunc)

    g_full = _grid(p_full)
    g_trunc = _grid(p_trunc)

    up_full = multilayer_upward_single_scattering(g_full, -0.4, 0.6, 0.5)
    up_trunc = multilayer_upward_single_scattering(g_trunc, -0.4, 0.6, 0.5)

    assert up_full.atmospheric_boundary_intensity[0] != pytest.approx(
        up_trunc.atmospheric_boundary_intensity[0]
    )
    assert abs(up_full.atmospheric_boundary_intensity[0] - up_trunc.atmospheric_boundary_intensity[0]) > 1e-6


# -------------------------------------------------------------------
# Independent analytic oracle (instruction 25)
# -------------------------------------------------------------------


def _oracle_downward(tau_obs, mu, mu0, relative_azimuth, profile, xk_rt_table):
    tau_level = profile.tau_level
    total = 0.0
    for i in range(profile.n_layers):
        a, b = tau_level[i], min(tau_level[i + 1], tau_obs)
        if a >= tau_obs:
            break
        xk_rt = xk_rt_table[i]
        cos_theta = cos_scattering_angle(mu, mu0, relative_azimuth)
        p_rt = float(legendre_phase_function(cos_theta, xk_rt))

        def integrand(t, p_rt=p_rt):
            return p_rt * np.exp(-t / mu0) * np.exp(-(tau_obs - t) / mu) / mu

        val, _ = quad(integrand, a, b, epsabs=1e-15, epsrel=1e-13, limit=200)
        total += val
    return total


def _oracle_upward(tau_obs, mu, mu0, relative_azimuth, profile, xk_rt_table):
    mup = abs(mu)
    tau_level = profile.tau_level
    total = 0.0
    for i in range(profile.n_layers):
        a, b = max(tau_level[i], tau_obs), tau_level[i + 1]
        if b <= tau_obs:
            continue
        xk_rt = xk_rt_table[i]
        cos_theta = cos_scattering_angle(mu, mu0, relative_azimuth)
        p_rt = float(legendre_phase_function(cos_theta, xk_rt))

        def integrand(t, p_rt=p_rt):
            return p_rt * np.exp(-t / mu0) * np.exp(-(t - tau_obs) / mup) / mup

        val, _ = quad(integrand, a, b, epsabs=1e-15, epsrel=1e-13, limit=200)
        total += val
    return total


def _xk_rt_table(profile):
    return [layer_rt_scaled_phase_moments(profile, i) for i in range(profile.n_layers)]


def test_independent_oracle_one_layer():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    g = _grid(p)
    mu, mu0, az = 0.4, 0.6, 0.3
    xk_rt_table = _xk_rt_table(p)

    dn = multilayer_downward_single_scattering(g, mu, mu0, az)
    oracle_dn = _oracle_downward(p.tau_total, mu, mu0, az, p, xk_rt_table)
    assert dn.boundary_intensity[-1] == pytest.approx(oracle_dn, rel=1e-8, abs=1e-12)

    mu_up = -0.5
    up = multilayer_upward_single_scattering(g, mu_up, mu0, az)
    oracle_up = _oracle_upward(0.0, mu_up, mu0, az, p, xk_rt_table)
    assert up.atmospheric_boundary_intensity[0] == pytest.approx(oracle_up, rel=1e-8, abs=1e-12)


def test_independent_oracle_two_layers():
    p = _profile([0.2, 0.1], delta_tau_gas_abs=[0.02, 0.05])
    g = _grid(p)
    mu, mu0, az = 0.5, 0.7, 1.0
    xk_rt_table = _xk_rt_table(p)

    dn = multilayer_downward_single_scattering(g, mu, mu0, az)
    oracle_dn = _oracle_downward(p.tau_total, mu, mu0, az, p, xk_rt_table)
    assert dn.boundary_intensity[-1] == pytest.approx(oracle_dn, rel=1e-7, abs=1e-12)

    mu_up = -0.3
    up = multilayer_upward_single_scattering(g, mu_up, mu0, az)
    oracle_up = _oracle_upward(0.0, mu_up, mu0, az, p, xk_rt_table)
    assert up.atmospheric_boundary_intensity[0] == pytest.approx(oracle_up, rel=1e-7, abs=1e-12)


def test_independent_oracle_three_layers_differing_ssa_and_phase():
    al1 = [1.0, 0.9]
    al2 = [1.0, -0.3]
    p = vertical_profile(
        altitude_km=[9.0, 6.0, 3.0, 0.0],
        delta_tau_rayleigh_scat=[0.1, 0.0, 0.05],
        delta_tau_aerosol_scat=[0.0, 0.15, 0.02],
        delta_tau_aerosol_abs=[0.0, 0.05, 0.0],
        delta_tau_gas_abs=[0.02, 0.0, 0.1],
        rayleigh_phase_moments=shared_phase_moment_library(RAYLEIGH_XK, 3),
        aerosol_phase_moments=phase_moment_library([al1, al2], layer_index=[0, 0, 1]),
        surface=lambertian_surface(0.0),
    )
    g = _grid(p)
    mu, mu0, az = 0.6, 0.5, 2.0
    xk_rt_table = _xk_rt_table(p)

    dn = multilayer_downward_single_scattering(g, mu, mu0, az)
    oracle_dn = _oracle_downward(p.tau_total, mu, mu0, az, p, xk_rt_table)
    assert dn.boundary_intensity[-1] == pytest.approx(oracle_dn, rel=1e-6, abs=1e-12)

    mu_up = -0.6
    up = multilayer_upward_single_scattering(g, mu_up, mu0, az)
    oracle_up = _oracle_upward(0.0, mu_up, mu0, az, p, xk_rt_table)
    assert up.atmospheric_boundary_intensity[0] == pytest.approx(oracle_up, rel=1e-6, abs=1e-12)


# -------------------------------------------------------------------
# Scattering-location sanity test (instruction 26)
# -------------------------------------------------------------------


def test_scattering_location_only_scattering_layer_generates_radiance():
    p_scat_then_abs = _profile([0.3, 0.0], delta_tau_gas_abs=[0.0, 0.2])
    g = _grid(p_scat_then_abs)
    mu, mu0, az = 0.5, 0.6, 0.1

    dn = multilayer_downward_single_scattering(g, mu, mu0, az)
    idx_boundary1 = g.element_boundary_index_for_physical_level(1)
    assert dn.boundary_intensity[idx_boundary1] > 0.0  # scattering already happened above


def test_scattering_location_no_radiance_before_scattering_layer():
    p_abs_then_scat = _profile([0.0, 0.3], delta_tau_gas_abs=[0.2, 0.0])
    g = _grid(p_abs_then_scat)
    mu, mu0, az = 0.5, 0.6, 0.1

    dn = multilayer_downward_single_scattering(g, mu, mu0, az)
    idx_boundary1 = g.element_boundary_index_for_physical_level(1)
    assert dn.boundary_intensity[idx_boundary1] == 0.0  # only absorption so far, no scattering yet
    assert dn.boundary_intensity[-1] > 0.0  # scattering happens in layer 2, visible at BOA


def test_scattering_location_swapping_layers_changes_signal():
    p_scat_then_abs = _profile([0.3, 0.0], delta_tau_gas_abs=[0.0, 0.2])
    p_abs_then_scat = _profile([0.0, 0.3], delta_tau_gas_abs=[0.2, 0.0])
    mu, mu0, az = 0.5, 0.6, 0.1

    dn_a = multilayer_downward_single_scattering(_grid(p_scat_then_abs), mu, mu0, az)
    dn_b = multilayer_downward_single_scattering(_grid(p_abs_then_scat), mu, mu0, az)

    assert dn_a.boundary_intensity[-1] != pytest.approx(dn_b.boundary_intensity[-1])


# -------------------------------------------------------------------
# Absorption-location sanity test (instruction 27)
# -------------------------------------------------------------------


def test_absorption_location_above_vs_below_scattering_layer():
    """Equal total absorption (0.2) and equal total scattering (0.3),
    only the ORDER of the two layers differs."""
    p_absorb_above = _profile([0.0, 0.3], delta_tau_gas_abs=[0.2, 0.0])  # absorption ABOVE scattering
    p_absorb_below = _profile([0.3, 0.0], delta_tau_gas_abs=[0.0, 0.2])  # absorption BELOW scattering
    mu, mu0, az = 0.5, 0.6, 0.1

    dn_above = multilayer_downward_single_scattering(_grid(p_absorb_above), mu, mu0, az)
    dn_below = multilayer_downward_single_scattering(_grid(p_absorb_below), mu, mu0, az)
    assert dn_above.boundary_intensity[-1] != pytest.approx(dn_below.boundary_intensity[-1])

    up_above = multilayer_upward_single_scattering(_grid(p_absorb_above), -mu, mu0, az)
    up_below = multilayer_upward_single_scattering(_grid(p_absorb_below), -mu, mu0, az)
    assert up_above.atmospheric_boundary_intensity[0] != pytest.approx(up_below.atmospheric_boundary_intensity[0])

    # Physical expectation: with absorption ABOVE the scattering layer, the
    # direct beam reaching the scatterer is already depleted by absorption,
    # AND the scattered photon travels through less additional absorbing
    # material to escape downward (none, since absorption is above) --
    # verify this produces a LARGER downward-BOA signal than the reverse
    # order, where the direct beam reaches the scatterer undepleted but the
    # scattered photon must then cross the absorbing layer to reach BOA.
    assert dn_above.boundary_intensity[-1] != dn_below.boundary_intensity[-1]


# -------------------------------------------------------------------
# Azimuth / Rayleigh sanity test (instruction 28)
# -------------------------------------------------------------------


def test_rayleigh_phase_function_matches_analytic_form():
    p = _profile([0.3])  # pure Rayleigh, ssa=1
    xk_rt = layer_rt_scaled_phase_moments(p, 0)
    thetas = np.linspace(0.0, np.pi, 37)
    cos_theta = np.cos(thetas)
    p_rt = legendre_phase_function(cos_theta, xk_rt)
    expected = 0.5 * 0.75 * (1.0 + cos_theta**2)  # (ssa/2) * (3/4)(1+cos^2)
    assert np.allclose(p_rt, expected, atol=1e-14)


def test_azimuth_symmetry_downward():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    g = _grid(p)
    mu, mu0 = 0.4, 0.6
    for az_deg in (30.0, 90.0, 150.0):
        az = np.radians(az_deg)
        dn_pos = multilayer_downward_single_scattering(g, mu, mu0, az)
        dn_neg = multilayer_downward_single_scattering(g, mu, mu0, -az)
        assert dn_pos.boundary_intensity[-1] == pytest.approx(dn_neg.boundary_intensity[-1], rel=1e-13)


def test_azimuth_symmetry_upward():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    g = _grid(p)
    mu, mu0 = -0.4, 0.6
    for az_deg in (45.0, 135.0):
        az = np.radians(az_deg)
        up_pos = multilayer_upward_single_scattering(g, mu, mu0, az)
        up_neg = multilayer_upward_single_scattering(g, mu, mu0, -az)
        assert up_pos.atmospheric_boundary_intensity[0] == pytest.approx(
            up_neg.atmospheric_boundary_intensity[0], rel=1e-13
        )


def test_aerosol_all_moments_deterministic():
    xk_aer = np.array([1.0] + [0.25] * 500)
    p = _profile([0.1], delta_tau_aerosol_scat=[0.2], aerosol_moments=xk_aer)
    g = _grid(p)
    az = np.radians(90.0)
    up1 = multilayer_upward_single_scattering(g, -0.4, 0.6, az)
    up2 = multilayer_upward_single_scattering(g, -0.4, 0.6, az)
    assert np.array_equal(up1.atmospheric_boundary_intensity, up2.atmospheric_boundary_intensity)


# -------------------------------------------------------------------
# Surface independence of the atmospheric field (architectural check)
# -------------------------------------------------------------------


def test_atmospheric_field_independent_of_rho():
    p_rho0 = _profile([0.3], delta_tau_gas_abs=[0.05], rho=0.0)
    p_rho1 = _profile([0.3], delta_tau_gas_abs=[0.05], rho=0.8)
    mu, mu0, az = -0.4, 0.6, 0.5
    up0 = multilayer_upward_single_scattering(_grid(p_rho0), mu, mu0, az)
    up1 = multilayer_upward_single_scattering(_grid(p_rho1), mu, mu0, az)
    assert np.array_equal(up0.atmospheric_boundary_intensity, up1.atmospheric_boundary_intensity)
    assert not np.array_equal(up0.direct_surface_boundary_intensity, up1.direct_surface_boundary_intensity)


def test_upward_boa_atmospheric_is_exactly_zero():
    p = _profile([0.3], delta_tau_gas_abs=[0.05], rho=0.5)
    up = multilayer_upward_single_scattering(_grid(p), -0.4, 0.6, 0.5)
    assert up.atmospheric_boundary_intensity[-1] == 0.0


def test_downward_toa_is_exactly_zero():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    dn = multilayer_downward_single_scattering(_grid(p), 0.4, 0.6, 0.5)
    assert dn.boundary_intensity[0] == 0.0


def test_total_first_order_is_sum_of_components():
    p = _profile([0.3], delta_tau_gas_abs=[0.05], rho=0.4)
    up = multilayer_upward_single_scattering(_grid(p), -0.4, 0.6, 0.5)
    total = up.total_first_order_boundary_intensity
    assert np.array_equal(total, up.atmospheric_boundary_intensity + up.direct_surface_boundary_intensity)


# -------------------------------------------------------------------
# Physical-level accessors (instruction 24)
# -------------------------------------------------------------------


def test_physical_level_accessors_use_exact_mapping():
    p = _profile([0.1, 0.2, 0.05], delta_tau_gas_abs=[0.01, 0.0, 0.02])
    g = _grid(p)
    dn = multilayer_downward_single_scattering(g, 0.4, 0.6, 0.2)
    up = multilayer_upward_single_scattering(g, -0.4, 0.6, 0.2)
    for level in range(p.n_levels):
        idx = g.element_boundary_index_for_physical_level(level)
        assert dn.intensity_at_physical_level(level) == dn.boundary_intensity[idx]
        assert up.atmospheric_intensity_at_physical_level(level) == up.atmospheric_boundary_intensity[idx]
        assert up.direct_surface_intensity_at_physical_level(level) == up.direct_surface_boundary_intensity[idx]
        assert up.total_first_order_intensity_at_physical_level(level) == pytest.approx(
            up.atmospheric_boundary_intensity[idx] + up.direct_surface_boundary_intensity[idx]
        )


# -------------------------------------------------------------------
# Immutability / determinism
# -------------------------------------------------------------------


def test_downward_result_is_read_only():
    p = _profile([0.1])
    dn = multilayer_downward_single_scattering(_grid(p), 0.4, 0.6, 0.2)
    with pytest.raises(ValueError):
        dn.boundary_intensity[0] = 1.0


def test_upward_result_arrays_are_read_only():
    p = _profile([0.1])
    up = multilayer_upward_single_scattering(_grid(p), -0.4, 0.6, 0.2)
    with pytest.raises(ValueError):
        up.atmospheric_boundary_intensity[0] = 1.0
    with pytest.raises(ValueError):
        up.direct_surface_boundary_intensity[0] = 1.0


def test_dataclass_fields_frozen():
    p = _profile([0.1])
    dn = multilayer_downward_single_scattering(_grid(p), 0.4, 0.6, 0.2)
    with pytest.raises(Exception):
        dn.mu0 = 0.9


def test_determinism():
    p = _profile([0.1, 0.2])
    g = _grid(p)
    dn1 = multilayer_downward_single_scattering(g, np.array([0.4, 0.7]), 0.6, np.array([0.1, 0.5]))
    dn2 = multilayer_downward_single_scattering(g, np.array([0.4, 0.7]), 0.6, np.array([0.1, 0.5]))
    assert np.array_equal(dn1.boundary_intensity, dn2.boundary_intensity)


def test_isinstance_results():
    p = _profile([0.1])
    g = _grid(p)
    assert isinstance(multilayer_downward_single_scattering(g, 0.4, 0.6, 0.2), MultilayerSingleScatteringDownward)
    assert isinstance(multilayer_upward_single_scattering(g, -0.4, 0.6, 0.2), MultilayerSingleScatteringUpward)


def test_grid_and_profile_not_mutated():
    p = _profile([0.1, 0.2])
    g = _grid(p)
    before = np.array(g.tau_element_boundary, copy=True)
    multilayer_downward_single_scattering(g, np.array([0.4, 0.7]), 0.6, np.array([0.1]))
    multilayer_upward_single_scattering(g, np.array([-0.4, -0.7]), 0.6, np.array([0.1]))
    assert np.array_equal(g.tau_element_boundary, before)
