# Parallel PyBDSF batch processor
YOU JUST GIVE FOLDER TO IT AS INPUT, AND IT AUTOMATICALLY DIGS DEEP INSIDE THAT FOLDER AND WHEREVER IT FINDS FITS IT CREATES OUTPUT FOLDER AND APPLIES PYBDSF TO IT AND SAVES ALL OUTPUTS IN THE RESPECTIVE OUTPUT FOLDER IN THAT FOLDER WHERE FITS FILE EXISTS.


**Date:** 2026-05-25
**Project:** pybdsf_code

Each script also has built-in help: run `python <script>.py --help` for
a self-contained usage summary (the same content this README documents
per script).

## Description

This folder contains three scripts:

- **`run_pybdsf.py`** — runs PyBDSF on every `.fits` in a folder tree (in
  parallel) and writes a full set of outputs next to each input.
- **`make_montage.py`** — collects the PNG previews `run_pybdsf.py` produced and
  assembles them into a single grid (rows = sources, columns = output
  types) so you can compare many sources at a glance.
- **`overlay_ellipses.py`** — for every PyBDSF source folder, overlays
  the fitted Gaussian and source ellipses on top of the
  `input - rms` image and saves the annotated PNG next to the other
  outputs.

`run_pybdsf.py` is a portable command-line tool that walks any folder you point
it at (including arbitrarily nested subfolders), finds every `.fits`
image inside, and runs [PyBDSF](https://www.astron.nl/citt/pybdsf/) on
each one in parallel. For every input `X.fits`, it creates a sibling
folder `X/` next to it, containing every output PyBDSF can produce —
image maps as FITS, PNG previews, catalogs in all supported formats, and
the run log — plus three derived images and a no-axis PNG of the fitted
Gaussian model.

The tool is self-contained (a single Python file), uses only
pip-installable dependencies, and has no hardcoded paths, so it can be
copied to any machine where the requirements are installed and pointed
at any folder.

## Install

From inside the `pybdsf_code/` folder:

```bash
pip install -r requirements.txt
```

That installs:

- `bdsf` — PyBDSF source extractor
- `astropy` — FITS I/O and WCS
- `matplotlib` — PNG rendering
- `numpy` — array math

> PyBDSF has system-level build dependencies (gfortran, boost-python) on
> Linux/macOS. On Ubuntu/Debian:
> `sudo apt install gfortran libboost-python-dev python3-dev`
> See <https://www.astron.nl/citt/pybdsf/installation.html> if `pip
> install bdsf` fails to compile.

## How to run

```bash
python run_pybdsf.py <folder_path> [pybdsf_kwargs...] [--flags...]
```

The folder can be anywhere on the machine. Every `.fits` found at any
depth under it is processed; outputs are written next to each input, so
the original folder structure is preserved.

### Quick start

```bash
python run_pybdsf.py /path/to/folder_of_fits
```

Recursively discovers every `.fits` under the folder, runs PyBDSF with
header-derived defaults, and writes outputs next to each input.

### With custom PyBDSF parameters

Any `key=value` token after the folder is passed straight through to
`bdsf.process_image(...)`. Booleans, ints, floats, `None`, tuples and
strings are auto-detected.

```bash
python run_pybdsf.py /path/to/folder \
    thresh_isl=3.0 thresh_pix=5.0 \
    adaptive_rms_box=True mean_map=zero rms_map=True
```

```bash
python run_pybdsf.py /path/to/folder \
    frequency=1.4e9 beam="(0.0025,0.0025,0.0)" atrous_do=True
```

There is no allow-list — anything PyBDSF accepts is fair game, and any
unknown key is rejected by PyBDSF itself.

### Flags

| Flag | Default | Effect |
| --- | --- | --- |
| `--output a,b,c` | all 14 image types | Restrict PyBDSF image exports |
| `--catalogs srl,gaul,shap` | all three | Restrict catalog types |
| `--opfile fits,csv,ascii,ds9,kvis,star,bbs` | all formats | Restrict catalog formats |
| `--cmap NAME` | `viridis` | Matplotlib colormap for PNGs |
| `--scale linear\|log\|asinh` | `linear` | PNG intensity scaling |
| `--workers N` | `cpu_count - 4` | Worker count override |
| `--overwrite` | off (skip) | Reprocess even if output folder exists |

Example combining everything:

```bash
python run_pybdsf.py /data/fields \
    thresh_isl=3.0 thresh_pix=5.0 adaptive_rms_box=True \
    --output gaus_model,gaus_resid,rms,mean \
    --catalogs srl --opfile csv,fits \
    --cmap inferno --scale asinh \
    --workers 6 --overwrite
```

## Folder discovery and nested structure

The tool uses recursive globbing, so it finds `.fits` at any depth. For
example, given:

```
/data/fields/
├── obs_2024/
│   ├── field_A/
│   │   └── image1.fits
│   └── field_B/
│       └── image2.fits
└── obs_2025/
    └── deep/
        └── nested/
            └── image3.fits
```

Running `python run_pybdsf.py /data/fields` will process all three FITS files
in parallel, and the output tree becomes:

```
/data/fields/
├── obs_2024/
│   ├── field_A/
│   │   ├── image1.fits
│   │   └── image1/        ← output folder
│   └── field_B/
│       ├── image2.fits
│       └── image2/        ← output folder
└── obs_2025/
    └── deep/
        └── nested/
            ├── image3.fits
            └── image3/    ← output folder
```

Each output folder always sits next to its input FITS.

## Per-input output layout

```
X/
├── fits/
│   ├── X.gaus_model.fits
│   ├── X.gaus_resid.fits
│   ├── X.rms.fits
│   ├── X.mean.fits
│   ├── X.ch0.fits
│   ├── X.island_mask.fits
│   ├── X.polygon.fits
│   ├── X.psf_major.fits, X.psf_minor.fits, X.psf_pa.fits, ...
│   ├── X.shap_model.fits, X.shap_resid.fits      (only if shapelet_do=True)
│   ├── X.input_minus_residual.fits               ← derived
│   ├── X.input_minus_rms.fits                    ← derived
│   └── X.input_minus_residual_minus_rms.fits     ← derived
├── png/
│   ├── X.gaus_model.png                          ← model fitted, no RA/Dec
│   ├── X.gaus_resid.png, X.rms.png, ...          (PNG of every FITS map above)
│   ├── X.input_minus_residual.png                ← derived, no RA/Dec
│   ├── X.input_minus_rms.png                     ← derived, no RA/Dec
│   └── X.input_minus_residual_minus_rms.png      ← derived, no RA/Dec
├── catalogs/
│   ├── X.srl.fits / .csv / .txt / .reg / .ann / .star / .skymodel
│   ├── X.gaul.fits / .csv / .txt / .reg / .ann / .star / .skymodel
│   └── X.shap.* (only if shapelet decomposition ran)
└── logs/
    └── X.pybdsf.log
```

The FITS in `fits/` preserve the input WCS, so they open with RA/Dec
overlays in DS9. The PNGs in `png/` are rendered with `axis('off')`,
`origin='lower'`, `viridis` (or your `--cmap`), so they have no RA/Dec
axes — useful for slide decks and ML pipelines.

## The three derived images

- `input_minus_residual` — the reconstructed model, computed as
  `input - gaus_resid`.
- `input_minus_rms` — the input with the local RMS map subtracted.
- `input_minus_residual_minus_rms` — `input - gaus_resid - rms`.

Each is written as a FITS (WCS preserved) and a no-axis PNG. Keep
whichever ones turn out useful and delete the rest.

## Parallel behaviour

- Worker count auto-detects to `cpu_count() - 4` (so a heavy second
  workload — browser, build, IDE — does not hang your machine).
  Override with `--workers N`.
- Uses `multiprocessing` with the `spawn` context and
  `maxtasksperchild=1`. Each FITS gets a fresh Python interpreter so
  PyBDSF's global state never leaks between jobs.
- Workers continue past failures; failed files are listed in the
  summary at the end and their traceback is captured in `logs/`.
- Re-running is safe: any input whose `X/` folder already exists is
  skipped. Pass `--overwrite` to force reprocessing.
- `Ctrl+C` cleanly terminates the pool.

## Portability notes

- No hardcoded paths anywhere in the script — the folder you pass in is
  the only filesystem assumption.
- Worker count auto-detects to whatever CPU the machine has.
- Single-file script — copy `run_pybdsf.py`, `requirements.txt`, and this
  `README.md` to any machine, `pip install -r requirements.txt`, and
  run.
- Tested layout: Linux / WSL2. PyBDSF on native Windows is unreliable
  — use WSL.

## Building a montage of the PNG outputs (`make_montage.py`)

After `run_pybdsf.py` has populated `png/` folders, `make_montage.py` collects every
PNG produced by `run_pybdsf.py` (any depth under the folder you pass) and
assembles them into a grid where each **row** is a single source (the
FITS stem) and each **column** is a fixed output type — so you can scan
e.g. every source's RMS map vertically. Missing PNGs become blank cells
labelled "N/A" so the grid stays rectangular.

### Quick start

```bash
python make_montage.py /path/to/folder_of_fits
```

Writes `<folder>/montage.png`. By default the grid has six curated
columns: `ch0, gaus_model, gaus_resid, rms, input_minus_residual,
input_minus_residual_minus_rms`.

### Flags

| Flag | Default | Effect |
| --- | --- | --- |
| `-o {png,pdf,both}` | `png` | Output format. `pdf` paginates across multiple pages. |
| `--all` | off | Use every img_type detected in the folder, in canonical order |
| `--columns a,b,c` | (curated 6) | Explicit column list (overrides `--all`) |
| `--per-page N` | `20` | Sources per page (used when writing PDF or chunked PNGs) |
| `--cell-size INCH` | `2.5` | Cell size; figure scales from this |
| `--output PATH` | `<folder>/montage` | Output path (extension is added automatically) |

### Examples

```bash
python make_montage.py /data/fields                              # single PNG, curated columns
python make_montage.py /data/fields -o pdf                       # multi-page PDF, curated columns
python make_montage.py /data/fields --all -o both                # PNG and PDF, every type
python make_montage.py /data/fields --columns gaus_model,rms     # only two columns
python make_montage.py /data/fields -o pdf --per-page 1          # one source per PDF page
```

### Notes

- Only PNGs whose **parent directory is named `png`** are picked up, so
  unrelated PNGs elsewhere in the tree are ignored.
- The source name is taken from the **grandparent folder** of each PNG
  (e.g. `.../image1/png/image1.rms.png` → source `image1`). If two
  different folders produce the same stem, the second is relabelled as
  `image1 (2)` and a warning is printed.
- Existing output files are overwritten silently.

## Overlaying fitted ellipses (`overlay_ellipses.py`)

After `run_pybdsf.py` has run, every source folder contains an
`input_minus_rms.fits` image and a Gaussian catalog
(`<source>.gaul.fits`) plus a source catalog (`<source>.srl.fits`).
`overlay_ellipses.py` walks any folder you point it at, finds every
PyBDSF source folder underneath (no matter how deeply nested), and for
each one produces a single PNG with the `input - rms` image as
background and the fitted ellipses drawn on top:

- **Red ellipses** — one per Gaussian from the `gaul` catalog
  (PyBDSF can fit multiple Gaussians to a single detected source).
- **Cyan ellipses** — one per detected source from the `srl` catalog
  (PyBDSF's grouping of Gaussians into sources).

Each ellipse is drawn at **1× FWHM** using the convolved fit
(`Maj`, `Min`, `PA` columns — *not* the deconvolved `DC_*` versions).

### Quick start

```bash
python overlay_ellipses.py /path/to/folder_of_fits
```

Discovers every source folder under the path (any nesting depth),
processes them in parallel (`cpu_count - 4` workers), and prints the
saved location for each generated PNG. Skips sources whose annotated
PNG already exists.

### Flags

| Flag | Default | Effect |
| --- | --- | --- |
| `--workers N` | `cpu_count - 4` | Override worker count |
| `--overwrite` | off | Regenerate even if the output PNG exists |

### Output

The annotated PNG is written to
`<source>/png/<source>.input_minus_rms_ellipses.png` — the same `png/`
folder where `run_pybdsf.py` saved its other previews. The path is
printed when each one completes. A small title above the image gives
`<source name> — N Gaussians, M Sources`.

### PyBDSF position-angle convention (so you know what's being drawn)

PyBDSF writes the catalog columns `RA`, `DEC` (deg), `Maj`, `Min` (FWHM
in deg) and `PA` (deg) per Gaussian and per source. `PA` is measured
**east of north** in the standard astronomical sense: `PA = 0`
means the major axis points to celestial north, `PA = 90` means it
points to celestial east. The script reprojects this through the FITS
WCS, sampling the local pixel direction of north and east, so the
ellipses come out correctly oriented even if the image is rotated or
non-square. The pixel scale used to convert the FWHM from degrees to
pixels is `sqrt(|det(pixel_scale_matrix)|)` from the celestial WCS.

### Edge cases

- A source with no `gaul` or `srl` catalog (PyBDSF found nothing) still
  gets an output PNG: just the background image with a "0 Gaussians,
  0 Sources" title.
- Rows with non-finite or non-positive `Maj`/`Min` are silently
  skipped.
- Workers continue past per-source failures; the failure summary at
  the end shows which sources errored.

## Notes and caveats

- Each worker sets `matplotlib.use("Agg")` before importing `bdsf` —
  no Tk/Qt windows pop up during parallel runs.
- PyBDSF runs with `quiet=True` by default. Pass `quiet=False` as a
  `key=value` to restore verbose console output (it will be redirected
  into each input's log).
- Image types that depend on options PyBDSF did not run (e.g.
  `shap_model` without `shapelet_do=True`, or some `psf_*` maps) are
  silently skipped and the reason is recorded in the log.
- The `--scale log` option shifts values by their minimum before
  taking `log10`, so it works even when arrays contain negatives;
  `asinh` is usually preferable for residual-like data.
