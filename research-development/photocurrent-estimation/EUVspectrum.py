import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from scipy.interpolate import PchipInterpolator

from ResponsivityData import responsivityWavelengths, responsivitySamples

# ── Spectrum loader ───────────────────────────────────────────────────────────
def load_ssi_spectrum(csv_filename: str, date: str) -> tuple[np.ndarray, np.ndarray]:
    """
    Load solar EUV spectrum for a specific date from a TIMED/SEE CSV file.

    Parameters
    ----------
    csv_filename : str
        Path to the CSV file with columns:
        time (yyyyDDD), wavelength (nm), irradiance (W/m^2/nm)
    date : str
        Date string in yyyyDDD format (e.g. '2005014' for Jan 14 2005)

    Returns
    -------
    wavelengths : np.ndarray
        Wavelength values in nm, sorted ascending, invalid bins excluded
    irradiance : np.ndarray
        Irradiance values in W/m^2/nm corresponding to each wavelength
    """
    wavelengths, irradiances = [], []
    with open(csv_filename, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.lower().startswith('time'):
                continue
            parts = line.split(',')
            if len(parts) < 3:
                continue
            row_date, wl, irr = parts[0].strip(), parts[1].strip(), parts[2].strip()
            if row_date != date:
                continue
            wl, irr = float(wl), float(irr)
            if irr <= 0:          # -1.0 flags invalid/below-threshold bins
                continue
            wavelengths.append(wl)
            irradiances.append(irr)

    if not wavelengths:
        raise ValueError(f"No valid data found for date '{date}' in '{csv_filename}'")
    order = np.argsort(wavelengths)
    return np.array(wavelengths)[order], np.array(irradiances)[order]


def load_filter_curve(txt_filename: str) -> tuple[np.ndarray, np.ndarray]:
    wavelengths, transmissions = [], []
    with open(txt_filename, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            pair = line.split()
            wl, tr = float(pair[0]), float(pair[1])
            wavelengths.append(wl)
            transmissions.append(tr)
    order = np.argsort(wavelengths)
    return np.array(wavelengths)[order], np.array(transmissions)[order]


def interp_filter_onto_grid(filter_wl: np.ndarray, filter_tr: np.ndarray,
                             grid: np.ndarray) -> np.ndarray:
    """
    Linearly interpolate a filter transmission curve onto an arbitrary wavelength
    grid.  Any grid point outside the filter's sampled range is set to 0.0
    (i.e. fully blocking) rather than extrapolated.
    """
    return np.interp(grid, filter_wl, filter_tr, left=0.0, right=0.0)


# ── Settings ──────────────────────────────────────────────────────────────────
DISPLAY_WL_MIN = 10      # nm  – left edge of all plots
DISPLAY_WL_MAX = 200     # nm  – right edge of all plots
FILTER_END     = 10      # nm  – short-wavelength integration limit
FILTER_BEGIN   = 150     # nm  – long-wavelength integration limit
SENSOR_AREA    = 5e-6    # m²  – SXUV5 active area

# ── EUV reference lines ───────────────────────────────────────────────────────
EUV_LINES = {
    "Ly-α\n(121.6 nm)": 121.6,
    "He II\n(30.4 nm)":  30.4,
    "Fe IX\n(17.1 nm)":  17.1,
    "C III\n(97.7 nm)":  97.7,
    "O VI\n(103.2 nm)": 103.2,
}
EUV_COLORS = ["#e63946", "#2196F3", "#9C27B0", "#FF9800", "#4CAF50"]

# ── Axis helpers ──────────────────────────────────────────────────────────────
def nm_fmt(x, _):
    if x >= 1000: return f"{int(x):,} nm"
    if x == int(x): return f"{int(x)} nm"
    return f"{x:g} nm"

nm_formatter = ticker.FuncFormatter(nm_fmt)
LOG_TICKS    = [10, 20, 50, 100, 200]

def apply_linear_xticks(ax):
    ax.set_xlim(DISPLAY_WL_MIN, DISPLAY_WL_MAX)
    ax.xaxis.set_major_locator(ticker.FixedLocator(LOG_TICKS))
    ax.xaxis.set_major_formatter(nm_formatter)
    ax.xaxis.set_minor_formatter(ticker.NullFormatter())

def add_euv_lines(ax, ymin, ymax, log_y=False):
    for (label, wl), color in zip(EUV_LINES.items(), EUV_COLORS):
        if not (DISPLAY_WL_MIN <= wl <= DISPLAY_WL_MAX):
            continue
        ax.axvline(wl, color=color, linewidth=1.2, linestyle='--', alpha=0.8)
        ytxt = 10 ** (np.log10(ymax) * 1.3) if log_y else ymax * 0.6
        ax.text(wl, ytxt, label, fontsize=7, color=color,
                ha='center', va='bottom', rotation=90,
                bbox=dict(boxstyle='round,pad=0.15', fc='white', alpha=0.5, ec='none'))

# ── Load data ─────────────────────────────────────────────────────────────────
irradianceWavelengths, irradianceSamples = load_ssi_spectrum(
    "timed_see_ssi_l3.csv", "2014350"
)
filterWavelengths, filterSamples = load_filter_curve("filter_data.txt")

# ── Build common wavelength grid from irradiance bins ────────────────────────
# Irradiance is already at 1 nm spacing — use its bin centres as the grid
# directly to avoid any resampling artefacts.
margin = 5   # nm – extra margin for PCHIP edge stability
irr_mask     = (irradianceWavelengths >= DISPLAY_WL_MIN - margin) & \
               (irradianceWavelengths <= DISPLAY_WL_MAX + margin)
irr_wl_full  = irradianceWavelengths[irr_mask]
irr_val_full = irradianceSamples[irr_mask]

disp_mask      = (irr_wl_full >= DISPLAY_WL_MIN) & (irr_wl_full <= DISPLAY_WL_MAX)
wavelengthGrid = irr_wl_full[disp_mask]   # e.g. 10, 11, 12 … 200 nm
irradiance     = irr_val_full[disp_mask]  # W/m²/nm — no interpolation needed

# ── Interpolate responsivity (sparse → PCHIP) ────────────────────────────────
resp_interp    = PchipInterpolator(responsivityWavelengths, responsivitySamples,
                                   extrapolate=False)
responsitivity = np.clip(resp_interp(wavelengthGrid), 0, None)

# Sample points for scatter markers (display window only)
resp_disp_mask = (responsivityWavelengths >= DISPLAY_WL_MIN) & \
                 (responsivityWavelengths <= DISPLAY_WL_MAX)
resp_wl_plot   = responsivityWavelengths[resp_disp_mask]
resp_val_plot  = responsivitySamples[resp_disp_mask]

# ── Interpolate filter curve (linear; zero outside sampled range) ─────────────
filterCurve = interp_filter_onto_grid(filterWavelengths, filterSamples, wavelengthGrid)

# ── Photocurrent ──────────────────────────────────────────────────────────────
# I(λ) = R(λ) [A/W] × H(λ) [W/W] × E(λ) [W/m²/nm] × A [m²]  →  nA/nm
photocurrent_na = responsitivity * filterCurve * irradiance * SENSOR_AREA * 1e9

# filt_mask          = (wavelengthGrid >= FILTER_END) & (wavelengthGrid <= FILTER_BEGIN)
# wavelengthFiltered = wavelengthGrid[filt_mask]
# photocurrentFilt   = photocurrent_na[filt_mask]
TotalCurrent       = np.trapezoid(photocurrent_na, wavelengthGrid)
print(f"Total Current: {TotalCurrent:.6f} nA")

lyman_alpha_idx = np.abs(wavelengthGrid - 121.6).argmin()
print(f"Responsivity at Ly-α (121.6 nm): {responsitivity[lyman_alpha_idx]:.5f} A/W")

# ── Plot ──────────────────────────────────────────────────────────────────────
fig, (ax1, ax2, ax3, ax4) = plt.subplots(4, 1, figsize=(10, 10))
fig.suptitle('Solar EUV Sensor Analysis', fontsize=13, fontweight='bold')

# Subplot 1 – Solar spectral irradiance
ax1.semilogy(wavelengthGrid, irradiance, color='steelblue', linewidth=1.2,
             label='TIMED/SEE data (1 nm bins)')
ax1.grid(True, which='both', alpha=0.4)
ax1.legend(loc='upper right', fontsize=8)
ax1.set_title('Solar Spectral Irradiance')
ax1.set_ylabel(r'W/m²/nm')
apply_linear_xticks(ax1)
add_euv_lines(ax1, irradiance.min(), irradiance.max(), log_y=True)

# Subplot 2 – Sensor responsivity
ax2.plot(wavelengthGrid, responsitivity, color='darkorange', linewidth=1.2,
         label='Interpolated (PCHIP)')
ax2.plot(resp_wl_plot, resp_val_plot, 'o', color='darkorange',
         markersize=4, label='Extracted samples', zorder=5)
ax2.grid(True, which='both', alpha=0.4)
ax2.legend(loc='upper right', fontsize=8)
ax2.set_title('Sensor Responsivity (SXUV5)')
ax2.set_ylabel('A/W')
apply_linear_xticks(ax2)
add_euv_lines(ax2, resp_val_plot.min(), resp_val_plot.max())

# Subplot 3 – Filter transmission curve
ax3.plot(wavelengthGrid, filterCurve, color='mediumpurple', linewidth=1.2,
         label='Interpolated (linear)')
ax3.plot(filterWavelengths, filterSamples, 'o', color='mediumpurple',
         markersize=4, label='Filter samples', zorder=5)
ax3.set_ylim(bottom=0)
ax3.grid(True, which='both', alpha=0.4)
ax3.legend(loc='upper right', fontsize=8)
ax3.set_title('Filter Transmission')
ax3.set_ylabel('Transmission (W/W)')
apply_linear_xticks(ax3)
add_euv_lines(ax3, 0, max(filterSamples.max(), 0.01))

# Subplot 4 – Photocurrent spectral density
ax4.plot(wavelengthGrid, photocurrent_na, color='seagreen', linewidth=1.2)
ax4.grid(True, which='both', alpha=0.4)
ax4.set_title('Photocurrent Spectral Density')
ax4.set_xlabel('Wavelength')
ax4.set_ylabel('Current density (nA/nm)')
apply_linear_xticks(ax4)

ymax_pc = photocurrent_na.max()
# ax4.axvspan(FILTER_END, FILTER_BEGIN, alpha=0.12, color='red',
#             label=f'Integration band ({FILTER_END}–{FILTER_BEGIN} nm)')
#ax4.axvline(FILTER_BEGIN, color='red', linewidth=1.5)
#ax4.axvline(FILTER_END,   color='red', linewidth=1.5)
# ax4.text(FILTER_BEGIN + 1, ymax_pc * 0.92, f'{FILTER_BEGIN} nm',
#          fontsize=8, color='red', va='top')
# ax4.text(FILTER_END - 1,   ymax_pc * 0.92, f'{FILTER_END} nm',
#          fontsize=8, color='red', ha='right', va='top')
ax4.text((FILTER_END + FILTER_BEGIN) / 2, ymax_pc * 0.5,
         f'∫ = {TotalCurrent:.4f} nA', fontsize=9, color='red',
         ha='center', va='center',
         bbox=dict(boxstyle='round,pad=0.3', fc='white', ec='red', alpha=0.8))
# ax4.legend(loc='upper right', fontsize=8)
add_euv_lines(ax4, photocurrent_na.min(), ymax_pc)

fig.tight_layout()
plt.show()