"""Data models for optimal estimation spectral retrieval."""

from dataclasses import dataclass, field
import numpy as np


@dataclass(frozen=True)
class RetrievalState:
    """State vector x = [epsilon_surf, ln(s_cloud)]."""

    emissivity: float             # Surface emissivity in [0.05, 1.0]
    ln_cloud_scale: float         # ln(s_cloud) in [-3.0, 3.0]

    @property
    def cloud_scale(self) -> float:
        """Exponentiated cloud optical depth scaling factor s_cloud > 0."""
        return float(np.exp(self.ln_cloud_scale))

    def as_array(self) -> np.ndarray:
        """Return 2-element NumPy array [epsilon, ln(s_cloud)]."""
        return np.array([self.emissivity, self.ln_cloud_scale], dtype=np.float64)

    @classmethod
    def from_array(cls, arr: np.ndarray) -> "RetrievalState":
        """Instantiate from 2-element array."""
        return cls(emissivity=float(arr[0]), ln_cloud_scale=float(arr[1]))


@dataclass
class RetrievalConfig:
    """Configuration, priors, and tolerances for optimal estimation inversion."""

    prior_state: RetrievalState = field(
        default_factory=lambda: RetrievalState(emissivity=0.85, ln_cloud_scale=0.0)
    )
    prior_emissivity_std: float = 0.15     # 1-sigma a priori emissivity uncertainty
    prior_ln_cloud_std: float = 0.40       # 1-sigma a priori ln(cloud scale) uncertainty
    ner_floor: float = 1.0e-3              # Absolute noise floor [W m^-2 sr^-1 um^-1]
    relative_radiometric_err: float = 0.10 # Relative calibration error (10%)
    max_iterations: int = 15               # Maximum Levenberg-Marquardt iterations
    initial_gamma: float = 10.0            # Initial LM damping factor
    convergence_step_tol: float = 0.01     # Normalized step tolerance dx^T S^-1 dx
    convergence_cost_tol: float = 1e-3     # Relative cost reduction tolerance dchi^2 / chi^2

    def build_prior_covariance(self) -> np.ndarray:
        """Return 2x2 diagonal a priori covariance matrix S_a."""
        return np.diag([self.prior_emissivity_std ** 2, self.prior_ln_cloud_std ** 2])

    def build_measurement_covariance(self, y_obs: np.ndarray) -> np.ndarray:
        """Return MxM diagonal measurement error covariance matrix S_eps.

        Combines an absolute noise floor (NER) and a relative radiometric uncertainty in quadrature:
            sigma_j^2 = ner_floor^2 + (relative_err * y_obs_j)^2
        """
        y_val = np.asarray(y_obs, dtype=np.float64)
        var = self.ner_floor ** 2 + (self.relative_radiometric_err * y_val) ** 2
        return np.diag(var)


@dataclass
class RetrievalResult:
    """Complete posterior state estimate and Bayesian diagnostic metrics."""

    retrieved_state: RetrievalState
    posterior_covariance: np.ndarray       # 2x2 matrix S_hat
    gain_matrix: np.ndarray                # 2xM matrix G = S_hat K^T S_eps^-1
    averaging_kernel: np.ndarray           # 2x2 matrix A = G K
    dofs: float                            # Degrees of freedom for signal tr(A)
    initial_cost: float                    # Initial total chi^2
    final_cost: float                      # Final total chi^2
    iterations_run: int
    converged: bool
    modeled_radiance: np.ndarray           # F(x_hat) in W m^-2 sr^-1 um^-1
    residuals: np.ndarray                  # y_obs - F(x_hat)
    chi2_history: list[float] = field(default_factory=list)

    @property
    def emissivity_uncertainty(self) -> float:
        """1-sigma posterior surface emissivity error."""
        return float(np.sqrt(self.posterior_covariance[0, 0]))

    @property
    def ln_cloud_uncertainty(self) -> float:
        """1-sigma posterior ln(cloud scale) error."""
        return float(np.sqrt(self.posterior_covariance[1, 1]))

    @property
    def posterior_correlation(self) -> float:
        """Posterior parameter correlation coefficient r(eps, ln_s) between emissivity and cloud scaling."""
        denom = float(np.sqrt(self.posterior_covariance[0, 0] * self.posterior_covariance[1, 1]))
        if denom <= 0.0 or not np.isfinite(denom):
            return 0.0
        return float(np.clip(self.posterior_covariance[0, 1] / denom, -1.0, 1.0))
