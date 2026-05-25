#!/usr/bin/env python3
"""Parallel PyBDSF batch processor.

Walks a folder tree, finds every .fits file, and runs PyBDSF on each in
parallel. For input X.fits, creates a sibling folder X/ holding every
output PyBDSF can produce (image maps as FITS, PNG previews, all catalog
formats, log) plus three derived images and a no-axis model PNG.

Usage:
    python run_pybdsf.py <folder_path> [pybdsf_kwargs...] [--flags...]

Examples:
    python run_pybdsf.py /data/fields
    python run_pybdsf.py /data/fields thresh_isl=3.0 thresh_pix=5.0 \\
        adaptive_rms_box=True mean_map=zero rms_map=True
    python run_pybdsf.py /data/fields --output gaus_model,rms --opfile csv,fits \\
        --catalogs srl --cmap inferno --scale asinh

See README.md for full documentation.
"""

import argparse
import contextlib
import multiprocessing as mp
import os
import sys
import traceback
from pathlib import Path


PYBDSF_IMG_TYPES = [
    "ch0", "rms", "mean",
    "gaus_resid", "gaus_model",
    "shap_resid", "shap_model",
    "polygon", "island_mask",
    "psf_major", "psf_minor", "psf_pa", "psf_ratio", "psf_ratio_aper",
]

PYBDSF_CATALOG_TYPES = ["srl", "gaul", "shap"]

PYBDSF_CATALOG_FORMATS = ["fits", "ascii", "csv", "ds9", "kvis", "star", "bbs"]

CATALOG_EXT = {
    "fits": "fits",
    "ascii": "txt",
    "csv": "csv",
    "ds9": "reg",
    "kvis": "ann",
    "star": "star",
    "bbs": "skymodel",
}

OUTPUT_SUBDIRS = {"fits", "png", "catalogs", "logs"}


def coerce(val):
    """Coerce a CLI string token to bool / int / float / tuple / str."""
    v = val.strip()
    low = v.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("none", "null"):
        return None
    if (v.startswith("(") and v.endswith(")")) or (v.startswith("[") and v.endswith("]")):
        inner = v[1:-1].strip()
        if not inner:
            return ()
        return tuple(coerce(x) for x in inner.split(","))
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        pass
    return v


def print_help():
    print(__doc__)
    print("Flags:")
    print("  --output a,b,c          restrict PyBDSF image exports")
    print(f"                          (defaults: {','.join(PYBDSF_IMG_TYPES)})")
    print("  --catalogs srl,gaul     restrict catalog types")
    print(f"                          (defaults: {','.join(PYBDSF_CATALOG_TYPES)})")
    print("  --opfile fits,csv       restrict catalog formats")
    print(f"                          (defaults: {','.join(PYBDSF_CATALOG_FORMATS)})")
    print("  --cmap NAME             matplotlib colormap (default: viridis)")
    print("  --scale linear|log|asinh   PNG intensity scaling (default: linear)")
    print("  --workers N             override worker count (default: cpu_count - 4)")
    print("  --overwrite             re-process even if output folder exists")
    print()
    print("Any other 'key=value' token is passed straight through to bdsf.process_image().")


def parse_cli(argv):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--output", default=None)
    parser.add_argument("--catalogs", default=None)
    parser.add_argument("--opfile", default=None)
    parser.add_argument("--cmap", default="viridis")
    parser.add_argument("--scale", default="linear", choices=["linear", "log", "asinh"])
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("-h", "--help", action="store_true")

    args, rest = parser.parse_known_args(argv)

    if args.help or not rest:
        print_help()
        sys.exit(0)

    folder = None
    kwargs = {}
    for tok in rest:
        if tok.startswith("-"):
            print(f"Unrecognized flag: {tok}", file=sys.stderr)
            sys.exit(2)
        if "=" in tok:
            k, _, v = tok.partition("=")
            kwargs[k.strip()] = coerce(v)
        elif folder is None:
            folder = tok
        else:
            print(f"Unexpected positional argument: {tok}", file=sys.stderr)
            sys.exit(2)

    if folder is None:
        print_help()
        sys.exit(2)

    def _split(s, default):
        return default if s is None else [t.strip() for t in s.split(",") if t.strip()]

    return {
        "folder": Path(folder),
        "kwargs": kwargs,
        "img_types": _split(args.output, PYBDSF_IMG_TYPES),
        "cat_types": _split(args.catalogs, PYBDSF_CATALOG_TYPES),
        "cat_formats": _split(args.opfile, PYBDSF_CATALOG_FORMATS),
        "cmap": args.cmap,
        "scale": args.scale,
        "workers": args.workers,
        "overwrite": args.overwrite,
    }


def discover_fits(root: Path):
    """Recursive .fits walk, skipping files that live inside a prior output folder."""
    seen = set()
    candidates = []
    for pattern in ("*.fits", "*.FITS", "*.fit", "*.FIT"):
        for p in root.rglob(pattern):
            rp = p.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            candidates.append(p)
    return sorted(p for p in candidates if p.parent.name not in OUTPUT_SUBDIRS)


def _squeeze2d(arr):
    """Reduce an N-D array to 2D by indexing leading axes (PyBDSF maps are often NAXIS=4)."""
    import numpy as np
    a = np.asarray(arr)
    while a.ndim > 2:
        a = a[0]
    return a


def _scale_arr(arr, scale):
    import numpy as np
    a = arr.astype("float64", copy=True)
    a = np.where(np.isfinite(a), a, np.nan)
    if scale == "log":
        mn = np.nanmin(a)
        if mn is not None and not np.isnan(mn) and mn <= 0:
            a = a - mn + 1e-12
        return np.log10(a)
    if scale == "asinh":
        return np.arcsinh(a)
    return a


def _save_png(arr2d, outpath, cmap, scale):
    import matplotlib.pyplot as plt
    a = _scale_arr(_squeeze2d(arr2d), scale)
    fig = plt.figure(frameon=False)
    ax = plt.Axes(fig, [0.0, 0.0, 1.0, 1.0])
    ax.set_axis_off()
    fig.add_axes(ax)
    ax.imshow(a, cmap=cmap, origin="lower", interpolation="nearest")
    fig.savefig(str(outpath), bbox_inches="tight", pad_inches=0, dpi=150)
    plt.close(fig)


def _read_data(path):
    from astropy.io import fits
    with fits.open(path) as hdul:
        for hdu in hdul:
            if hdu.data is not None:
                return hdu.data, hdu.header
    return None, None


def _make_2d_header(hdr):
    """Strip axis-3/4 WCS keys so a 2D array writes cleanly with a copy of the input header."""
    h = hdr.copy()
    drop_prefixes = ("NAXIS", "CTYPE", "CRVAL", "CRPIX", "CDELT", "CUNIT", "CROTA", "PC", "CD")
    for key in list(h.keys()):
        for suffix in ("3", "4"):
            if key.endswith(suffix) and any(key.startswith(p) for p in drop_prefixes):
                try:
                    del h[key]
                except KeyError:
                    pass
    h["NAXIS"] = 2
    return h


def _write_derived(data, header, outpath):
    from astropy.io import fits
    fits.PrimaryHDU(data=data.astype("float32"), header=header).writeto(outpath, overwrite=True)


def process_one(args):
    fits_path_str, kwargs, opts = args

    import matplotlib
    matplotlib.use("Agg")

    fits_path = Path(fits_path_str)
    out_dir = fits_path.parent / fits_path.stem

    if out_dir.exists() and not opts["overwrite"]:
        return (str(fits_path), "skipped", None)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "fits").mkdir(exist_ok=True)
    (out_dir / "png").mkdir(exist_ok=True)
    (out_dir / "catalogs").mkdir(exist_ok=True)
    (out_dir / "logs").mkdir(exist_ok=True)

    log_path = out_dir / "logs" / f"{fits_path.stem}.pybdsf.log"
    stem = fits_path.stem

    try:
        import bdsf

        bdsf_kwargs = dict(kwargs)
        bdsf_kwargs.setdefault("quiet", True)

        with open(log_path, "a") as logfp, \
             contextlib.redirect_stdout(logfp), \
             contextlib.redirect_stderr(logfp):
            img = bdsf.process_image(str(fits_path), **bdsf_kwargs)

        autolog = fits_path.with_suffix(fits_path.suffix + ".pybdsf.log")
        if autolog.exists():
            try:
                with open(log_path, "ab") as dst, open(autolog, "rb") as src:
                    dst.write(b"\n--- pybdsf auto-log ---\n")
                    dst.write(src.read())
                autolog.unlink()
            except Exception:
                pass

        for img_type in opts["img_types"]:
            outfile = out_dir / "fits" / f"{stem}.{img_type}.fits"
            try:
                img.export_image(outfile=str(outfile), img_type=img_type, clobber=True)
            except Exception as e:
                with open(log_path, "a") as f:
                    f.write(f"[export_image {img_type}] skipped: {e}\n")

        for img_type in opts["img_types"]:
            fits_file = out_dir / "fits" / f"{stem}.{img_type}.fits"
            if not fits_file.exists():
                continue
            try:
                data, _ = _read_data(fits_file)
                if data is None:
                    continue
                _save_png(data, out_dir / "png" / f"{stem}.{img_type}.png",
                          opts["cmap"], opts["scale"])
            except Exception as e:
                with open(log_path, "a") as f:
                    f.write(f"[png {img_type}] failed: {e}\n")

        for ct in opts["cat_types"]:
            for fmt in opts["cat_formats"]:
                ext = CATALOG_EXT.get(fmt, fmt)
                outfile = out_dir / "catalogs" / f"{stem}.{ct}.{ext}"
                try:
                    img.write_catalog(outfile=str(outfile), catalog_type=ct,
                                      format=fmt, clobber=True)
                except Exception as e:
                    with open(log_path, "a") as f:
                        f.write(f"[catalog {ct}/{fmt}] skipped: {e}\n")

        try:
            input_data, input_hdr = _read_data(fits_path)
            resid_file = out_dir / "fits" / f"{stem}.gaus_resid.fits"
            rms_file = out_dir / "fits" / f"{stem}.rms.fits"
            resid_data, _ = _read_data(resid_file) if resid_file.exists() else (None, None)
            rms_data, _ = _read_data(rms_file) if rms_file.exists() else (None, None)

            if input_data is not None and resid_data is not None:
                if input_data.shape == resid_data.shape:
                    d, r = input_data, resid_data
                    m = rms_data if (rms_data is not None and rms_data.shape == input_data.shape) else None
                    out_hdr = input_hdr
                else:
                    d = _squeeze2d(input_data)
                    r = _squeeze2d(resid_data)
                    m = _squeeze2d(rms_data) if rms_data is not None else None
                    out_hdr = _make_2d_header(input_hdr)

                imr = d - r
                _write_derived(imr, out_hdr,
                               out_dir / "fits" / f"{stem}.input_minus_residual.fits")
                _save_png(imr, out_dir / "png" / f"{stem}.input_minus_residual.png",
                          opts["cmap"], opts["scale"])

                if m is not None:
                    iml = d - m
                    _write_derived(iml, out_hdr,
                                   out_dir / "fits" / f"{stem}.input_minus_rms.fits")
                    _save_png(iml, out_dir / "png" / f"{stem}.input_minus_rms.png",
                              opts["cmap"], opts["scale"])

                    imrs = d - r - m
                    _write_derived(imrs, out_hdr,
                                   out_dir / "fits" / f"{stem}.input_minus_residual_minus_rms.fits")
                    _save_png(imrs, out_dir / "png" / f"{stem}.input_minus_residual_minus_rms.png",
                              opts["cmap"], opts["scale"])
        except Exception as e:
            with open(log_path, "a") as f:
                f.write(f"[derived images] failed: {e}\n{traceback.format_exc()}\n")

        return (str(fits_path), "ok", None)

    except Exception as e:
        tb = traceback.format_exc()
        try:
            with open(log_path, "a") as f:
                f.write(f"[FATAL] {e}\n{tb}\n")
        except Exception:
            pass
        return (str(fits_path), "failed", str(e))


def main():
    opts = parse_cli(sys.argv[1:])

    if not opts["folder"].exists() or not opts["folder"].is_dir():
        print(f"Folder not found or not a directory: {opts['folder']}", file=sys.stderr)
        sys.exit(2)

    files = discover_fits(opts["folder"])
    if not files:
        print(f"No .fits files found under {opts['folder']}")
        return

    if opts["workers"]:
        workers = max(1, opts["workers"])
    else:
        workers = max(1, (os.cpu_count() or 1) - 4)
    workers = min(workers, len(files))

    print(f"Found {len(files)} FITS file(s). Using {workers} worker(s).")
    if opts["kwargs"]:
        print(f"PyBDSF kwargs: {opts['kwargs']}")

    ctx = mp.get_context("spawn")
    worker_opts = {
        "img_types": opts["img_types"],
        "cat_types": opts["cat_types"],
        "cat_formats": opts["cat_formats"],
        "cmap": opts["cmap"],
        "scale": opts["scale"],
        "overwrite": opts["overwrite"],
    }
    tasks = [(str(p), opts["kwargs"], worker_opts) for p in files]

    ok = skipped = failed = 0
    failed_paths = []

    try:
        with ctx.Pool(workers, maxtasksperchild=1) as pool:
            for i, (path, status, err) in enumerate(
                pool.imap_unordered(process_one, tasks), 1
            ):
                tag = {"ok": "OK", "skipped": "SKIP", "failed": "FAIL"}[status]
                try:
                    rel = os.path.relpath(path, str(opts["folder"]))
                except ValueError:
                    rel = path
                suffix = f"  -- {err}" if err else ""
                print(f"[{tag:4s}] ({i}/{len(files)}) {rel}{suffix}")
                if status == "ok":
                    ok += 1
                elif status == "skipped":
                    skipped += 1
                else:
                    failed += 1
                    failed_paths.append((path, err))
    except KeyboardInterrupt:
        print("\nInterrupted. Shutting down workers.", file=sys.stderr)
        sys.exit(130)

    print(f"\nSummary: ok={ok}  skipped={skipped}  failed={failed}")
    if failed_paths:
        print("Failures:")
        for p, e in failed_paths:
            print(f"  {p}: {e}")


if __name__ == "__main__":
    main()
