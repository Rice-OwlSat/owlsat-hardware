"""
CubeSat EUV Mission — Orbit Reconstruction Simulator
=====================================================
Parametrically constructs a LEO orbit, samples GPS-like measurements with
configurable noise, reconstructs the orbit via least-squares Keplerian fit,
and visualises original / reconstructed / deviation in 3-D.

Optionally adds a simple atmospheric-drag perturbation (~42 nG level).

Usage
-----
    python cubesat_orbit_sim.py [--help]
    python cubesat_orbit_sim.py --sample-rate 60 --noise 15 --orbits 3 --drag
    python cubesat_orbit_sim.py --sweep
"""

import argparse
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from mpl_toolkits.mplot3d import Axes3D   # registers 3-D projection
from scipy.optimize import least_squares
from scipy.integrate import solve_ivp
from dataclasses import dataclass
from typing import List, Tuple

# ---------------------------------------------------------------------------
# Physical / mission constants
# ---------------------------------------------------------------------------
MU          = 3.986004418e14   # Earth gravitational parameter  [m³/s²]
R_EARTH     = 6_371_000.0      # Mean Earth radius               [m]

# Typical 1-U CubeSat defaults
DEFAULT_ALT_KM   = 550.0
DEFAULT_INC_DEG  = 97.6        # sun-synchronous
DEFAULT_ECC      = 0.001

# 42 nanogee drag deceleration
DEFAULT_DRAG_ACCEL = 4.12e-7   # m/s²


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------
@dataclass
class OrbitalElements:
    a:    float   # semi-major axis   [m]
    e:    float   # eccentricity
    i:    float   # inclination       [rad]
    raan: float   # RAAN              [rad]
    argp: float   # arg of perigee    [rad]
    nu0:  float   # true anomaly      [rad]


@dataclass
class GPSMeasurement:
    t:   float
    pos: np.ndarray   # true ECI pos  [m]
    raw: np.ndarray   # noisy GPS pos [m]


# ---------------------------------------------------------------------------
# Orbital mechanics helpers
# ---------------------------------------------------------------------------
def elements_to_state(oe: OrbitalElements) -> Tuple[np.ndarray, np.ndarray]:
    a, e, i, raan, argp, nu = oe.a, oe.e, oe.i, oe.raan, oe.argp, oe.nu0
    p = a * (1 - e**2)
    r_mag = p / (1 + e * np.cos(nu))
    r_peri = r_mag * np.array([np.cos(nu), np.sin(nu), 0.0])
    v_peri = np.sqrt(MU / p) * np.array([-np.sin(nu), e + np.cos(nu), 0.0])
    R = _perifocal_to_eci(raan, argp, i)
    return R @ r_peri, R @ v_peri


def _perifocal_to_eci(raan, argp, inc):
    cO, sO = np.cos(raan), np.sin(raan)
    cw, sw = np.cos(argp), np.sin(argp)
    ci, si = np.cos(inc),  np.sin(inc)
    return np.array([
        [ cO*cw - sO*sw*ci,  -cO*sw - sO*cw*ci,  sO*si],
        [ sO*cw + cO*sw*ci,  -sO*sw + cO*cw*ci, -cO*si],
        [ sw*si,               cw*si,              ci  ],
    ])


def state_to_elements(r: np.ndarray, v: np.ndarray) -> OrbitalElements:
    r_mag = np.linalg.norm(r)
    v_mag = np.linalg.norm(v)
    h_vec = np.cross(r, v)
    h_mag = np.linalg.norm(h_vec)
    e_vec = np.cross(v, h_vec) / MU - r / r_mag
    e = np.linalg.norm(e_vec)
    energy = v_mag**2 / 2 - MU / r_mag
    a = -MU / (2 * energy)
    inc = np.arccos(np.clip(h_vec[2] / h_mag, -1, 1))
    N = np.cross([0, 0, 1], h_vec)
    N_mag = np.linalg.norm(N)
    if N_mag < 1e-9:
        raan, argp, nu = 0.0, 0.0, 0.0
    else:
        raan = np.arccos(np.clip(N[0] / N_mag, -1, 1))
        if N[1] < 0: raan = 2*np.pi - raan
        if e < 1e-9:
            argp, nu = 0.0, 0.0
        else:
            argp = np.arccos(np.clip(np.dot(N, e_vec) / (N_mag * e), -1, 1))
            if e_vec[2] < 0: argp = 2*np.pi - argp
            nu = np.arccos(np.clip(np.dot(e_vec, r) / (e * r_mag), -1, 1))
            if np.dot(r, v) < 0: nu = 2*np.pi - nu
    return OrbitalElements(a=a, e=e, i=inc, raan=raan, argp=argp, nu0=nu)


def kepler_period(a: float) -> float:
    return 2 * np.pi * np.sqrt(a**3 / MU)


# ---------------------------------------------------------------------------
# Propagator
# ---------------------------------------------------------------------------
def propagate_twobody(
    r0: np.ndarray,
    v0: np.ndarray,
    times: np.ndarray,
    drag_accel: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Integrate two-body EOM (+ optional constant drag). Returns (N,3),(N,3)."""

    def eom(t, y):
        pos, vel = y[:3], y[3:]
        r = np.linalg.norm(pos)
        acc = -MU / r**3 * pos
        if drag_accel > 0:
            v_spd = np.linalg.norm(vel)
            if v_spd > 0:
                acc = acc - drag_accel * vel / v_spd
        return np.hstack([vel, acc])

    times = np.asarray(times, dtype=float)
    y0 = np.hstack([r0, v0])

    # Sort unique times, solve, then remap to original order
    sort_idx = np.argsort(times)
    t_sorted = times[sort_idx]
    # Remove near-duplicates to avoid step-size → 0
    mask = np.concatenate([[True], np.diff(t_sorted) > 1e-9])
    t_eval = t_sorted[mask]

    sol = solve_ivp(
        eom, (t_eval[0], t_eval[-1]), y0,
        t_eval=t_eval,
        method='DOP853',
        rtol=1e-9, atol=1e-3,
        dense_output=True,
    )

    if not sol.success:
        raise RuntimeError(f"ODE solver failed: {sol.message}")

    # Interpolate back at *all* requested times (handles duplicates cleanly)
    y_all = sol.sol(times)   # dense_output lets us eval at any t
    pos_out = y_all[:3].T    # (N,3)
    vel_out = y_all[3:].T
    return pos_out, vel_out


# ---------------------------------------------------------------------------
# Orbit reconstruction
# ---------------------------------------------------------------------------
def _circular_velocity(r_vec: np.ndarray) -> np.ndarray:
    """Crude circular velocity perpendicular to r in the XY plane."""
    r_mag = np.linalg.norm(r_vec)
    v_circ = np.sqrt(MU / r_mag)
    # tangent direction: z × r̂
    r_hat = r_vec / r_mag
    z = np.array([0, 0, 1])
    tang = np.cross(z, r_hat)
    tang_mag = np.linalg.norm(tang)
    if tang_mag < 1e-9:
        tang = np.array([1, 0, 0])
    else:
        tang /= tang_mag
    return v_circ * tang


def reconstruct_orbit(measurements: List[GPSMeasurement]) -> Tuple[OrbitalElements, np.ndarray, np.ndarray]:
    """Fit a Keplerian orbit to noisy position measurements."""
    raws  = np.array([m.raw for m in measurements])   # (N,3)
    times = np.array([m.t   for m in measurements])   # (N,)
    N = len(times)

    # --- Better initial velocity via finite differences on true positions ---
    # Use a centred difference at index ~N/4 to capture curvature early
    i_mid = max(2, N // 4)
    dt1 = times[i_mid] - times[i_mid - 2]
    dt2 = times[i_mid + 2] - times[i_mid] if i_mid + 2 < N else dt1
    if dt1 > 0:
        v0_est = (raws[i_mid + min(2, N-i_mid-1)] - raws[i_mid - 2]) / (dt1 + dt2)
    else:
        v0_est = _circular_velocity(raws[0])

    # Propagate that estimate back to t=0
    t_back = np.array([times[i_mid], times[0]])
    try:
        pos_b, vel_b = propagate_twobody(raws[i_mid], v0_est, t_back)
        r0_init = pos_b[1]
        v0_init = vel_b[1]
    except Exception:
        r0_init = raws[0].copy()
        v0_init = _circular_velocity(raws[0])

    # --- Least-squares refinement -------------------------------------------
    def residuals(x):
        try:
            pos_pred, _ = propagate_twobody(x[:3], x[3:], times)
            return (pos_pred - raws).ravel()
        except Exception:
            return np.ones(N * 3) * 1e12

    x0 = np.hstack([r0_init, v0_init])
    res = least_squares(
        residuals, x0,
        method='lm',
        ftol=1e-12, xtol=1e-12, gtol=1e-12,
        max_nfev=8000,
    )
    r_fit, v_fit = res.x[:3], res.x[3:]
    oe_fit = state_to_elements(r_fit, v_fit)
    return oe_fit, r_fit, v_fit


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def compute_metrics(
    measurements: List[GPSMeasurement],
    r_fit: np.ndarray,
    v_fit: np.ndarray,
) -> dict:
    times    = np.array([m.t   for m in measurements])
    raw_pos  = np.array([m.raw for m in measurements])
    true_pos = np.array([m.pos for m in measurements])

    pos_fit, _ = propagate_twobody(r_fit, v_fit, times)
    err_true = np.linalg.norm(pos_fit - true_pos, axis=1)
    err_meas = np.linalg.norm(pos_fit - raw_pos,  axis=1)

    return {
        "rms_vs_true_m":  float(np.sqrt(np.mean(err_true**2))),
        "max_vs_true_m":  float(np.max(err_true)),
        "rms_vs_meas_m":  float(np.sqrt(np.mean(err_meas**2))),
        "max_vs_meas_m":  float(np.max(err_meas)),
        "err_vs_true":    err_true,
        "err_vs_meas":    err_meas,
        "pos_fit":        pos_fit,
        "times":          times,
        "worst_idx":      int(np.argmax(err_true)),
    }


# ---------------------------------------------------------------------------
# Main simulation
# ---------------------------------------------------------------------------
def run_simulation(
    alt_km:      float = DEFAULT_ALT_KM,
    inc_deg:     float = DEFAULT_INC_DEG,
    ecc:         float = DEFAULT_ECC,
    n_orbits:    float = 2.0,
    sample_rate: float = 60.0,
    noise_m:     float = 10.0,
    use_drag:    bool  = False,
    raan_deg:    float = 0.0,
    argp_deg:    float = 0.0,
    nu0_deg:     float = 0.0,
    seed:        int   = 42,
    plot:        bool  = True,
) -> dict:

    rng = np.random.default_rng(seed)
    a  = R_EARTH + alt_km * 1e3
    T  = kepler_period(a)
    t_end = n_orbits * T

    oe_true = OrbitalElements(
        a=a, e=ecc,
        i=np.radians(inc_deg), raan=np.radians(raan_deg),
        argp=np.radians(argp_deg), nu0=np.radians(nu0_deg),
    )
    r0, v0 = elements_to_state(oe_true)
    drag_val = DEFAULT_DRAG_ACCEL if use_drag else 0.0

    sample_times = np.arange(0.0, t_end, sample_rate)

    print(f"\n  Orbital period          : {T/60:.2f} min")
    print(f"  Mission duration        : {t_end/3600:.2f} hr  ({n_orbits} orbit(s))")
    print(f"  GPS sample interval     : {sample_rate:.0f} s")
    print(f"  Number of GPS fixes     : {len(sample_times)}")
    print(f"  Position noise 1σ       : {noise_m:.1f} m")
    print(f"  Drag perturbation       : {'ON  (~42 nG)' if use_drag else 'OFF'}")

    # True positions + noise
    true_pos, _ = propagate_twobody(r0, v0, sample_times, drag_accel=drag_val)
    noisy_pos   = true_pos + rng.normal(0, noise_m, true_pos.shape)

    measurements = [
        GPSMeasurement(t=float(t), pos=tp.copy(), raw=rp.copy())
        for t, tp, rp in zip(sample_times, true_pos, noisy_pos)
    ]

    # Reconstruction
    print("\n  Fitting orbit to measurements …", end='', flush=True)
    oe_fit, r_fit, v_fit = reconstruct_orbit(measurements)
    print(" done.")

    # Metrics
    m = compute_metrics(measurements, r_fit, v_fit)

    print(f"\n  ── Reconstruction quality ──────────────────────────────")
    print(f"  RMS position error  (vs true orbit)   : {m['rms_vs_true_m']:>10.3f} m")
    print(f"  Max position error  (vs true orbit)   : {m['max_vs_true_m']:>10.3f} m")
    print(f"  RMS fit residual    (vs measurements) : {m['rms_vs_meas_m']:>10.3f} m")
    print(f"  Max fit residual    (vs measurements) : {m['max_vs_meas_m']:>10.3f} m")

    print(f"\n  ── Orbital element comparison ───────────────────────────")
    rows = [
        ("Semi-major axis [m]",   oe_true.a,               oe_fit.a),
        ("Eccentricity",           oe_true.e,               oe_fit.e),
        ("Inclination [deg]",      np.degrees(oe_true.i),   np.degrees(oe_fit.i)),
        ("RAAN [deg]",             np.degrees(oe_true.raan), np.degrees(oe_fit.raan)),
        ("Arg of perigee [deg]",   np.degrees(oe_true.argp), np.degrees(oe_fit.argp)),
    ]
    for label, vtrue, vfit in rows:
        print(f"  {label:<25s}: true={vtrue:>14.4f}  fit={vfit:>14.4f}  Δ={vfit-vtrue:>+12.4f}")

    # Dense orbit lines for plotting
    n_plot = 1500
    t_plot = np.linspace(0, n_orbits * T, n_plot)
    pos_true_dense, _ = propagate_twobody(r0,    v0,    t_plot, drag_accel=drag_val)
    pos_fit_dense,  _ = propagate_twobody(r_fit, v_fit, t_plot, drag_accel=0.0)

    # Worst deviation markers
    n_worst = min(5, len(measurements))
    worst_idx = np.argsort(m["err_vs_true"])[-n_worst:][::-1]

    if plot:
        _plot(
            pos_true_dense, pos_fit_dense,
            noisy_pos, measurements, worst_idx, m,
            sample_rate, noise_m, n_orbits, use_drag, alt_km,
        )

    return m


# ---------------------------------------------------------------------------
# Visualisation
# ---------------------------------------------------------------------------
def _earth_sphere(n: int = 72):
    u = np.linspace(0, 2*np.pi, n)
    v = np.linspace(0, np.pi, n)
    x = R_EARTH * np.outer(np.cos(u), np.sin(v))
    y = R_EARTH * np.outer(np.sin(u), np.sin(v))
    z = R_EARTH * np.outer(np.ones(n), np.cos(v))
    return x, y, z


def _plot(pos_true, pos_fit, noisy_pos, measurements, worst_idx, metrics,
          sample_rate, noise_m, n_orbits, use_drag, alt_km):

    fig = plt.figure(figsize=(18, 10), facecolor='#0d0f1a')
    gs  = gridspec.GridSpec(
        2, 3, figure=fig,
        left=0.03, right=0.97, top=0.92, bottom=0.08,
        wspace=0.35, hspace=0.42,
    )
    ax3d  = fig.add_subplot(gs[:, :2], projection='3d')
    ax_err  = fig.add_subplot(gs[0, 2])
    ax_hist = fig.add_subplot(gs[1, 2])

    C_TRUE  = '#00e5ff'
    C_FIT   = '#ff6b35'
    C_DATA  = '#b2ff59'
    C_WORST = '#ff1744'
    C_EARTH = '#1a3a5c'
    C_TEXT  = '#e0e8f0'
    BG      = '#0d0f1a'
    PANEL   = '#111827'

    # ── 3-D ─────────────────────────────────────────────────────────────────
    ax3d.set_facecolor(BG)
    for pane in [ax3d.xaxis.pane, ax3d.yaxis.pane, ax3d.zaxis.pane]:
        pane.fill = False
        pane.set_edgecolor('#1e2a3a')
    ax3d.grid(False)

    xe, ye, ze = _earth_sphere()
    ax3d.plot_surface(xe, ye, ze, color=C_EARTH, alpha=0.55, linewidth=0, antialiased=True)

    theta = np.linspace(0, 2*np.pi, 360)
    ax3d.plot(R_EARTH*np.cos(theta), R_EARTH*np.sin(theta), np.zeros(360),
              color='#2244aa', lw=0.6, alpha=0.5)

    ax3d.plot(*pos_true.T, color=C_TRUE, lw=1.5, alpha=0.9, label='True orbit')
    ax3d.plot(*pos_fit.T,  color=C_FIT,  lw=1.5, alpha=0.9,
              linestyle='--', label='Reconstructed orbit')

    step = max(1, len(measurements) // 80)
    ax3d.scatter(*noisy_pos[::step].T, c=C_DATA, s=4, alpha=0.55,
                 label=f'GPS fixes (every {step}th shown)')

    ax3d.scatter(*noisy_pos[worst_idx].T, c=C_WORST, s=80,
                 marker='*', zorder=6, label='Worst deviations')

    fit_pts = metrics['pos_fit']
    for wi in worst_idx:
        ax3d.plot(
            [noisy_pos[wi,0], fit_pts[wi,0]],
            [noisy_pos[wi,1], fit_pts[wi,1]],
            [noisy_pos[wi,2], fit_pts[wi,2]],
            color=C_WORST, lw=0.9, alpha=0.7,
        )

    for axis in [ax3d.xaxis, ax3d.yaxis, ax3d.zaxis]:
        axis.label.set_color(C_TEXT)
    ax3d.set_xlabel('X [m]', color=C_TEXT, labelpad=5, fontsize=8)
    ax3d.set_ylabel('Y [m]', color=C_TEXT, labelpad=5, fontsize=8)
    ax3d.set_zlabel('Z [m]', color=C_TEXT, labelpad=5, fontsize=8)
    ax3d.tick_params(colors=C_TEXT, labelsize=6)
    ax3d.legend(loc='upper left', fontsize=8,
                facecolor=PANEL, edgecolor='#334155', labelcolor=C_TEXT)
    drag_str = '  +drag (~42 nG)' if use_drag else ''
    ax3d.set_title(
        f'CubeSat LEO Orbit Reconstruction  |  {alt_km:.0f} km alt{drag_str}\n'
        f'Δt={sample_rate:.0f} s   noise={noise_m:.0f} m 1σ   '
        f'RMS={metrics["rms_vs_true_m"]:.2f} m   orbits={n_orbits}',
        color=C_TEXT, fontsize=10, pad=8,
    )

    # ── Error vs time ────────────────────────────────────────────────────────
    t_min = metrics['times'] / 60
    ax_err.set_facecolor(PANEL)
    ax_err.plot(t_min, metrics['err_vs_true'], color=C_TRUE,  lw=1.2, label='vs true orbit')
    ax_err.plot(t_min, metrics['err_vs_meas'],  color=C_FIT, lw=1.0, ls='--',
                alpha=0.8, label='vs measurements')
    ax_err.scatter(t_min[worst_idx], metrics['err_vs_true'][worst_idx],
                   color=C_WORST, s=55, zorder=5, marker='*')
    ax_err.axhline(metrics['rms_vs_true_m'], color='#aaaaaa', lw=0.8, ls=':',
                   label=f"RMS = {metrics['rms_vs_true_m']:.2f} m")
    ax_err.set_xlabel('Time [min]', color=C_TEXT, fontsize=8)
    ax_err.set_ylabel('Error [m]',  color=C_TEXT, fontsize=8)
    ax_err.set_title('Reconstruction Error vs Time', color=C_TEXT, fontsize=9)
    ax_err.tick_params(colors=C_TEXT, labelsize=7)
    ax_err.spines[:].set_color('#334155')
    ax_err.legend(fontsize=7, facecolor=PANEL, edgecolor='#334155', labelcolor=C_TEXT)

    # ── Error histogram ───────────────────────────────────────────────────────
    ax_hist.set_facecolor(PANEL)
    ax_hist.hist(metrics['err_vs_true'], bins=30, color=C_TRUE, alpha=0.75,
                 edgecolor=BG)
    ax_hist.axvline(metrics['rms_vs_true_m'], color='#aaaaaa', lw=1.3, ls='--',
                    label=f"RMS = {metrics['rms_vs_true_m']:.2f} m")
    ax_hist.axvline(metrics['max_vs_true_m'], color=C_WORST, lw=1.3, ls=':',
                    label=f"Max = {metrics['max_vs_true_m']:.2f} m")
    ax_hist.set_xlabel('Error [m]', color=C_TEXT, fontsize=8)
    ax_hist.set_ylabel('Count',     color=C_TEXT, fontsize=8)
    ax_hist.set_title('Error Distribution', color=C_TEXT, fontsize=9)
    ax_hist.tick_params(colors=C_TEXT, labelsize=7)
    ax_hist.spines[:].set_color('#334155')
    ax_hist.legend(fontsize=7, facecolor=PANEL, edgecolor='#334155', labelcolor=C_TEXT)

    fig.suptitle(
        'CubeSat EUV Mission — Orbit Reconstruction Simulator',
        color='#90caf9', fontsize=13, fontweight='bold', y=0.975,
    )

    out = '/mnt/user-data/outputs/cubesat_orbit_reconstruction.png'
    plt.savefig(out, dpi=150, bbox_inches='tight', facecolor=BG)
    print(f"\n  Plot saved → {out}")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Sample-rate sweep
# ---------------------------------------------------------------------------
def sweep_sample_rates(
    rates: List[float] = None,
    noise_m: float = 10.0,
    n_orbits: float = 2.0,
    use_drag: bool = False,
):
    if rates is None:
        rates = [10, 30, 60, 120, 300, 600]

    print("\n  ╔══ Sample-rate sweep ════════════════════════════════════════╗")
    print(f"  {'Rate [s]':>10}  {'# fixes':>8}  {'RMS [m]':>10}  {'Max [m]':>10}  {'RMS [km]':>10}")
    print(f"  {'─'*10}  {'─'*8}  {'─'*10}  {'─'*10}  {'─'*10}")

    a = R_EARTH + DEFAULT_ALT_KM * 1e3
    T = kepler_period(a)
    r0, v0 = elements_to_state(OrbitalElements(
        a=a, e=DEFAULT_ECC, i=np.radians(DEFAULT_INC_DEG),
        raan=0.0, argp=0.0, nu0=0.0,
    ))
    drag_val = DEFAULT_DRAG_ACCEL if use_drag else 0.0

    results = []
    for rate in rates:
        sample_times = np.arange(0, n_orbits*T, rate)
        n_fixes = len(sample_times)
        true_pos, _ = propagate_twobody(r0, v0, sample_times, drag_accel=drag_val)
        rng = np.random.default_rng(99)
        noisy_pos = true_pos + rng.normal(0, noise_m, true_pos.shape)
        meas = [
            GPSMeasurement(t=float(t), pos=tp.copy(), raw=rp.copy())
            for t, tp, rp in zip(sample_times, true_pos, noisy_pos)
        ]
        try:
            oe_fit, r_fit, v_fit = reconstruct_orbit(meas)
            m = compute_metrics(meas, r_fit, v_fit)
            rms, mx = m['rms_vs_true_m'], m['max_vs_true_m']
            print(f"  {rate:>10.0f}  {n_fixes:>8d}  {rms:>10.3f}  {mx:>10.3f}  {rms/1000:>10.6f}")
            results.append((rate, n_fixes, rms, mx))
        except Exception as exc:
            print(f"  {rate:>10.0f}  {n_fixes:>8d}  {'FAILED':>10}  ({exc})")

    print("  ╚═════════════════════════════════════════════════════════════╝")
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse():
    p = argparse.ArgumentParser(
        description="CubeSat EUV mission – orbit reconstruction simulator",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument('--alt',         type=float, default=DEFAULT_ALT_KM,  help='Altitude [km]')
    p.add_argument('--inc',         type=float, default=DEFAULT_INC_DEG, help='Inclination [deg]')
    p.add_argument('--ecc',         type=float, default=DEFAULT_ECC,     help='Eccentricity')
    p.add_argument('--orbits',      type=float, default=2.0,             help='Number of orbits')
    p.add_argument('--sample-rate', type=float, default=60.0,            help='GPS sample interval [s]')
    p.add_argument('--noise',       type=float, default=10.0,            help='GPS 1σ noise [m]')
    p.add_argument('--drag',        action='store_true',                  help='Enable ~42 nG drag')
    p.add_argument('--sweep',       action='store_true',                  help='Run sample-rate sweep')
    p.add_argument('--seed',        type=int,   default=42)
    return p.parse_args()


if __name__ == '__main__':
    args = _parse()
    print("=" * 60)
    print("  CubeSat EUV Mission – Orbit Reconstruction Simulator")
    print("=" * 60)

    if args.sweep:
        sweep_sample_rates(noise_m=args.noise, n_orbits=args.orbits, use_drag=args.drag)
    else:
        run_simulation(
            alt_km=args.alt, inc_deg=args.inc, ecc=args.ecc,
            n_orbits=args.orbits, sample_rate=args.sample_rate,
            noise_m=args.noise, use_drag=args.drag, seed=args.seed,
        )
