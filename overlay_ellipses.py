#!/usr/bin/env python3
"""Overlay PyBDSF-fitted ellipses on (input - rms) images.

For every PyBDSF source folder under <folder>, draw the
input_minus_rms FITS as a background and overlay:
  - one red   ellipse per fitted Gaussian   (from <source>.gaul.fits)
  - one cyan  ellipse per detected source   (from <source>.srl.fits)

Each ellipse is drawn at 1x FWHM of the convolved fit (Maj, Min, PA).
PyBDSF reports PA in degrees east of north (standard astronomical
convention); the script reprojects that to the image plane via the
FITS WCS, so ellipses come out correct regardless of image rotation.

Usage:
    python overlay_ellipses.py <folder_path> [--workers N] [--overwrite]

Output is saved to <source>/png/<source>.input_minus_rms_ellipses.png
and the path is printed for every source as it completes.
"""

import argparse
import multiprocessing as mp
import os
import sys
import traceback
from pathlib import Path


def parse_args(argv):
    p = argparse.ArgumentParser(
        description="Overlay PyBDSF ellipses on input-minus-rms images.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("folder", help="Root folder to scan for PyBDSF source folders (recursive)")
    p.add_argument("--workers", type=int, default=None,
                   help="Worker count (default: cpu_count - 4)")
    p.add_argument("--overwrite", action="store_true",
                   help="Regenerate even if the output PNG already exists")
    return p.parse_args(argv)


def discover_sources(root: Path):
    """Find every <source>/fits/<source>.input_minus_rms.fits below root."""
    sources = []
    seen = set()
    for f in root.rglob("*.input_minus_rms.fits"):
        rp = f.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        if f.parent.name != "fits":
            continue
        src_dir = f.parent.parent
        sources.append((src_dir.name, src_dir, f))
    return sorted(sources, key=lambda t: str(t[1]))


def _squeeze2d(arr):
    import numpy as np
    a = np.asarray(arr)
    while a.ndim > 2:
        a = a[0]
    return a


def _read_table(path):
    if not path.exists():
        return None
    try:
        from astropy.table import Table
        return Table.read(str(path))
    except Exception as e:
        print(f"warning: could not read {path}: {e}", file=sys.stderr)
        return None


def _col_to_deg(col):
    """Return column data converted to degrees if a unit is present, else assume deg."""
    import numpy as np
    try:
        if getattr(col, "unit", None) is not None:
            import astropy.units as u
            return np.asarray(col.to(u.deg).value)
    except Exception:
        pass
    return np.asarray(col)


def _sky_pa_to_image_angle(wcs, ra, dec, pa_deg):
    """Convert PA (deg east of north) to matplotlib angle (deg CCW from +x axis).

    Robust to arbitrary WCS rotation: samples small offsets in RA and Dec
    around the source position to recover the pixel directions of celestial
    north and east, then rotates the major axis accordingly.
    """
    import numpy as np
    delta = 1.0 / 3600.0  # 1 arcsec
    x0, y0 = wcs.world_to_pixel_values(ra, dec)
    x_n, y_n = wcs.world_to_pixel_values(ra, dec + delta)
    theta_north = np.degrees(np.arctan2(y_n - y0, x_n - x0))
    cos_dec = max(float(np.cos(np.radians(dec))), 1e-12)
    x_e, y_e = wcs.world_to_pixel_values(ra + delta / cos_dec, dec)
    theta_east = np.degrees(np.arctan2(y_e - y0, x_e - x0))
    diff = ((theta_east - theta_north + 180.0) % 360.0) - 180.0
    sign = 1.0 if diff > 0 else -1.0
    return theta_north + sign * pa_deg


def _deg_per_pixel(wcs):
    import numpy as np
    return float(np.sqrt(np.abs(np.linalg.det(wcs.pixel_scale_matrix))))


def _add_ellipses(ax, wcs, table, pix_scale, color):
    """Add Ellipse patches for every row of a PyBDSF catalog table. Returns count drawn."""
    import numpy as np
    from matplotlib.patches import Ellipse

    if table is None or len(table) == 0:
        return 0

    required = ("RA", "DEC", "Maj", "Min", "PA")
    if not all(c in table.colnames for c in required):
        return 0

    ras = _col_to_deg(table["RA"])
    decs = _col_to_deg(table["DEC"])
    majs = _col_to_deg(table["Maj"])
    mins = _col_to_deg(table["Min"])
    pas = _col_to_deg(table["PA"])

    n = 0
    for ra, dec, maj_d, min_d, pa_d in zip(ras, decs, majs, mins, pas):
        if not (np.isfinite(maj_d) and np.isfinite(min_d) and np.isfinite(pa_d)):
            continue
        if maj_d <= 0 or min_d <= 0:
            continue
        x, y = wcs.world_to_pixel_values(ra, dec)
        if not (np.isfinite(x) and np.isfinite(y)):
            continue
        angle = _sky_pa_to_image_angle(wcs, float(ra), float(dec), float(pa_d))
        e = Ellipse(
            (float(x), float(y)),
            width=float(maj_d) / pix_scale,
            height=float(min_d) / pix_scale,
            angle=angle,
            edgecolor=color,
            facecolor="none",
            linewidth=1.0,
        )
        ax.add_patch(e)
        n += 1
    return n


def process_source(args):
    src_name, src_dir, img_path, overwrite = args

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from astropy.io import fits
    from astropy.wcs import WCS

    out_path = src_dir / "png" / f"{src_name}.input_minus_rms_ellipses.png"
    if out_path.exists() and not overwrite:
        return (src_name, "skipped", out_path, None)

    try:
        with fits.open(img_path) as hdul:
            hdu = next((h for h in hdul if h.data is not None), None)
            if hdu is None:
                return (src_name, "failed", out_path, "no data in FITS")
            data = _squeeze2d(hdu.data)
            wcs = WCS(hdu.header).celestial

        gaul = _read_table(src_dir / "catalogs" / f"{src_name}.gaul.fits")
        srl = _read_table(src_dir / "catalogs" / f"{src_name}.srl.fits")

        fig = plt.figure(figsize=(8, 8))
        ax = plt.subplot(projection=wcs)
        ax.imshow(data, cmap="viridis", origin="lower")
        ax.coords[0].set_axislabel("RA")
        ax.coords[1].set_axislabel("Dec")

        pix_scale = _deg_per_pixel(wcs)
        n_gaul = _add_ellipses(ax, wcs, gaul, pix_scale, color="red")
        n_srl = _add_ellipses(ax, wcs, srl, pix_scale, color="cyan")

        ax.set_title(f"{src_name} — {n_gaul} Gaussians, {n_srl} Sources",
                     fontsize=12)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(out_path), dpi=150, bbox_inches="tight")
        plt.close(fig)

        return (src_name, "ok", out_path, None)
    except Exception as e:
        return (src_name, "failed", out_path, f"{e}\n{traceback.format_exc()}")


def main():
    args = parse_args(sys.argv[1:])
    root = Path(args.folder)
    if not root.exists() or not root.is_dir():
        print(f"Folder not found: {root}", file=sys.stderr)
        sys.exit(2)

    sources = discover_sources(root)
    if not sources:
        print(f"No PyBDSF source folders found under {root}")
        print("(Looking for files at <source>/fits/<source>.input_minus_rms.fits)")
        return

    if args.workers:
        workers = max(1, args.workers)
    else:
        workers = max(1, (os.cpu_count() or 1) - 4)
    workers = min(workers, len(sources))

    print(f"Found {len(sources)} source folder(s). Using {workers} worker(s).")

    tasks = [(name, src_dir, img_path, args.overwrite)
             for (name, src_dir, img_path) in sources]

    ctx = mp.get_context("spawn")
    ok = skipped = failed = 0
    try:
        with ctx.Pool(workers, maxtasksperchild=1) as pool:
            for i, (name, status, out_path, err) in enumerate(
                pool.imap_unordered(process_source, tasks), 1
            ):
                tag = {"ok": "OK", "skipped": "SKIP", "failed": "FAIL"}[status]
                if status == "ok":
                    print(f"[{tag:4s}] ({i}/{len(sources)}) saved: {out_path}")
                    ok += 1
                elif status == "skipped":
                    print(f"[{tag:4s}] ({i}/{len(sources)}) {name} "
                          f"(exists; --overwrite to redo)")
                    skipped += 1
                else:
                    short_err = (err or "").splitlines()[0] if err else "unknown"
                    print(f"[{tag:4s}] ({i}/{len(sources)}) {name}: {short_err}",
                          file=sys.stderr)
                    failed += 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)

    print(f"\nSummary: ok={ok}  skipped={skipped}  failed={failed}")


if __name__ == "__main__":
    main()
