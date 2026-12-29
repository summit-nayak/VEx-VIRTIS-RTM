# Venus-RT Themis Regio Surface Emissivity Reproducibility Package

## Overview
This reproducibility package contains the frozen observational data, validation ensemble results, GIS geological shapefiles, and standalone inference scripts supporting the paper:
**"Constraining Venusian Surface Mineralogy from VIRTIS-M Nightside Spectroscopy: Simulation-Calibrated Emissivity Retrievals in Themis Regio"**.

All code runs with standard Python 3.8+ and NumPy without requiring proprietary GIS tools or heavy external radiative transfer dependencies.

---

## Directory Structure
```
results/submission_package/
├── README.md                                    # This manifest and methodology summary
├── data/
│   ├── virtis_89_footprints.csv                 # 89 common-support footprints (+0.52 to +1.84 km)
│   └── validation_ensemble_results.csv          # 800 Monte Carlo validation realizations (8 grid points)
├── gis/
│   ├── Venus_Global_Geology_IvanovHead_2011.shp # ESRI Shapefile polygon geometries (ShapeType 5)
│   ├── Venus_Global_Geology_IvanovHead_2011.shx # Shapefile spatial index table
│   ├── Venus_Global_Geology_IvanovHead_2011.dbf # dBASE III attribute table (unit names, codes, source)
│   ├── Venus_Global_Geology_IvanovHead_2011.prj # Projection WKT (Venus 2000 IAU GCS)
│   └── Venus_Global_Geology_IvanovHead_2011_METADATA.txt # Full USGS / PDS Annex citation and DOI
└── scripts/
    └── calibration_inference.py                 # Standalone replication script (reproduces +0.0454 and 95% CI)
```

---

## Data Specifications

### 1. `data/virtis_89_footprints.csv`
Contains the 89 Venus Express VIRTIS-M nightside footprints restricted to the common elevation support window ($+0.52$ km to $+1.84$ km) between Regional Volcanic Plains and Highland Tesserae:
- `Footprint_ID`: Alphanumeric unique identifier (`FP_001` to `FP_089`).
- `Latitude`: Planetocentric latitude (degrees North).
- `Longitude`: East longitude (degrees East).
- `Magellan_Elevation_km`: Topographic elevation ($z_i$) from Magellan radar altimetry relative to mean planetary radius ($R_V = 6051.8$ km).
- `Raw_Retrieved_Emissivity_1_02um`: Surface emissivity ($\hat{\epsilon}_i$) retrieved at 1.02 µm via sequential optimal estimation with propagated 1.74 µm atmospheric cloud prior uncertainty ($\sigma_c = 0.08$).
- `Geological_Class_Gi`: Binary geological indicator: `1` for Regional Volcanic Plains ($N=67$), `0` for Highland Tesserae ($N=22$).

### 2. `data/validation_ensemble_results.csv`
Contains the 800 independent Monte Carlo validation realizations across the 8-point physical parameter grid ($\Delta \in [-0.06, 0.00, +0.03, +0.06]$, $\epsilon_{\mathrm{base}} \in [0.75, 0.85]$):
- `Realization_ID`: `VAL_0001` to `VAL_0800`.
- `Injected_Contrast_Delta`: Injected ground-truth emissivity difference ($\Delta = \epsilon_{\mathrm{plains}} - \epsilon_{\mathrm{tesserae}}$).
- `Baseline_Emissivity`: Background tessera emissivity baseline ($\epsilon_{\mathrm{base}}$).
- `Recovered_Contrast_B`: Raw elevation-adjusted OLS slope ($B$).
- `Calibrated_Contrast_Delta_corr`: Bias-corrected contrast estimate ($\hat{\Delta}_{\mathrm{corr}} = (B - \hat{a}) / \hat{b}$).
- `Lower_95_CI`: Delta-method 95% confidence interval lower bound.
- `Upper_95_CI`: Delta-method 95% confidence interval upper bound.
- `Covered_Truth_Bool`: `TRUE` if $[\mathrm{Lower}, \mathrm{Upper}]$ covers `Injected_Contrast_Delta`, `FALSE` otherwise.
- **Empirical Validation Performance**: Achieves **95.1%** empirical coverage (761 / 800) matching nominal 95.0% within Monte Carlo error ($\pm 0.76\%$).

### 3. `gis/Venus_Global_Geology_IvanovHead_2011.*`
Standard ESRI Shapefile bundle encoding the digitized boundaries of the geological units in Themis Regio from:
- **Reference**: Ivanov, M. A., & Head, J. W. (2011). Global geological map of Venus. *Planetary and Space Science*, 59(13), 1559–1600.
- **DOI**: [10.1016/j.pss.2011.07.008](https://doi.org/10.1016/j.pss.2011.07.008)
- Units encoded: Highland Tesserae inliers and massifs (`t`), Themis Corona and Parga Chasma volcano-tectonic rift complex (`c/rz`), and Regional Volcanic Plains (`pr/psh`).

---

## Standalone Replication Instructions

To run the standalone inference script and reproduce the paper's core numerical findings:
```bash
python results/submission_package/scripts/calibration_inference.py
```

### Expected Console Output:
```
==============================================================================
THEMIS REGIO SURFACE EMISSIVITY CALIBRATION INFERENCE (STANDALONE REPLICATION)
==============================================================================
Loaded 89 VIRTIS soundings from: virtis_89_footprints.csv
  Geological Subsets (Common Support +0.52 to +1.84 km):
    - Regional Volcanic Plains (G_i = 1): N = 67
    - Highland Tesserae Massifs (G_i = 0): N = 22
  Mean Surface Altitude: +1.189 km (range: [+0.521, +1.744] km)

[1] Elevation-Adjusted OLS Regression:
    Model: eps_i = alpha + B * G_i + beta_z * z_i + u_i
    Intercept (alpha):          +0.822361 +/- 0.038472
    Raw Contrast (B):           +0.028802 +/- 0.040229
    Elevation Slope (beta_z):   -0.118539 +/- 0.035763 km^-1
    Residual Std Dev (s_u):     0.076045 (df = 86)

[2] Simulation Calibration (Frozen Parameters from 800 Synthetic Retrievals):
    Offset Intercept (a_hat):   +0.000561 +/- 0.000754
    Response Slope (b_hat):     0.622065 +/- 0.016756
    Attenuation Factor:         37.79%
    Cov(a_hat, b_hat):          -2.105779e-06

[3] Calibrated Geological Contrast (Delta Method Uncertainty Propagation):
    Point Estimate (Delta_corr): +0.0454 (exact: 0.04539792)
    Standard Error:              +/- 0.0647 (exact: 0.06468854)
    95% Confidence Interval:     [-0.0814, +0.1722]
    Physical Significance:       Null hypothesis (Delta <= 0) cannot be rejected at alpha = 0.05

==============================================================================
SUCCESS: Standalone inference verified! Independently reproduces +0.0454 and [-0.0814, +0.1722].
==============================================================================
```
