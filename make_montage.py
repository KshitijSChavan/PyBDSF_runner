#!/usr/bin/env python3
"""PyBDSF PNG montage builder.

Walks a folder tree, collects every PNG produced by run_pybdsf.py
(files at <source>/png/<source>.<img_type>.png), and assembles them
into a grid where each row is one source and each column is a specific
output type. Column order is fixed across rows so a single output type
can be scanned vertically.

Usage:
    python make_montage.py <folder_path> [-o png|pdf|both] [--all | --columns a,b,c]
                                         [--per-page N] [--cell-size INCH]
                                         [--output OUTPATH]

Examples:
    python make_montage.py /data/fields
    python make_montage.py /data/fields -o pdf
    python make_montage.py /data/fields --all -o both
    python make_montage.py /data/fields --columns gaus_model,rms,input_minus_residual
"""

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages


CURATED_COLUMNS = [
    "ch0",
    "gaus_model",
    "gaus_resid",
    "rms",
    "input_minus_residual",
    "input_minus_residual_minus_rms",
]

CANONICAL_ORDER = [
    "ch0", "mean", "rms",
    "gaus_model", "gaus_resid",
    "shap_model", "shap_resid",
    "island_mask", "polygon",
    "input_minus_residual", "input_minus_rms", "input_minus_residual_minus_rms",
    "psf_major", "psf_minor", "psf_pa", "psf_ratio", "psf_ratio_aper",
]


def parse_args(argv):
    p = argparse.ArgumentParser(
        description="Build a montage of PyBDSF PNG outputs.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("folder", help="Root folder to scan for PNGs (recursive)")
    p.add_argument("-o", "--format", choices=["png", "pdf", "both"], default="png",
                   help="Output format (default: png)")
    p.add_argument("--all", action="store_true",
                   help="Include every img_type detected (canonical order)")
    p.add_argument("--columns", default=None,
                   help="Comma-separated explicit column list (overrides --all)")
    p.add_argument("--per-page", type=int, default=20,
                   help="Sources per page (default: 20)")
    p.add_argument("--cell-size", type=float, default=2.5,
                   help="Cell size in inches (default: 2.5)")
    p.add_argument("--output", default=None,
                   help="Output path (default: <folder>/montage.{png,pdf})")
    return p.parse_args(argv)


def discover_pngs(root: Path):
    """Find PNGs at <any depth>/png/<file>.png and group by source stem."""
    groups = {}
    src_paths = {}
    seen = set()
    for png in root.rglob("*.png"):
        rp = png.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        if png.parent.name != "png":
            continue
        source = png.parent.parent.name
        name = png.stem
        if name.startswith(source + "."):
            img_type = name[len(source) + 1:]
        elif "." in name:
            img_type = name.split(".", 1)[1]
        else:
            img_type = name

        src_dir = str(png.parent.parent.resolve())
        if source in src_paths and src_paths[source] != src_dir:
            i = 2
            new_label = f"{source} ({i})"
            while new_label in src_paths and src_paths[new_label] != src_dir:
                i += 1
                new_label = f"{source} ({i})"
            if new_label not in src_paths:
                src_paths[new_label] = src_dir
                print(f"warning: duplicate source name '{source}' at {src_dir}; "
                      f"relabelled as '{new_label}'", file=sys.stderr)
            source = new_label
        else:
            src_paths[source] = src_dir

        groups.setdefault(source, {})[img_type] = png
    return groups


def resolve_columns(groups, args):
    if args.columns:
        return [c.strip() for c in args.columns.split(",") if c.strip()]
    if args.all:
        seen = set()
        for d in groups.values():
            seen.update(d.keys())
        ordered = [t for t in CANONICAL_ORDER if t in seen]
        extras = sorted(t for t in seen if t not in CANONICAL_ORDER)
        return ordered + extras
    return list(CURATED_COLUMNS)


def chunked(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def render_page(sources, groups, columns, cell_size):
    n_rows = len(sources)
    n_cols = len(columns)
    fig, axes = plt.subplots(
        n_rows + 1, n_cols + 1,
        figsize=(cell_size * (n_cols + 1), cell_size * (n_rows + 1)),
        squeeze=False,
    )

    for r in range(n_rows + 1):
        for c in range(n_cols + 1):
            ax = axes[r][c]
            ax.set_xticks([])
            ax.set_yticks([])
            for spine in ax.spines.values():
                spine.set_visible(False)

    axes[0][0].axis("off")
    for c, col in enumerate(columns, start=1):
        axes[0][c].text(0.5, 0.5, col, ha="center", va="center",
                        fontsize=11, fontweight="bold", wrap=True)
        axes[0][c].axis("off")

    for r, src in enumerate(sources, start=1):
        axes[r][0].text(0.5, 0.5, src, ha="center", va="center",
                        fontsize=10, fontweight="bold", wrap=True)
        axes[r][0].axis("off")

        for c, col in enumerate(columns, start=1):
            ax = axes[r][c]
            png_path = groups.get(src, {}).get(col)
            if png_path is None:
                ax.text(0.5, 0.5, "N/A", ha="center", va="center",
                        color="gray", fontsize=14)
                continue
            try:
                arr = plt.imread(str(png_path))
                ax.imshow(arr, origin="upper")
            except Exception as e:
                ax.text(0.5, 0.5, "N/A\n(load error)", ha="center", va="center",
                        color="gray", fontsize=9)
                print(f"warning: failed to load {png_path}: {e}", file=sys.stderr)

    fig.subplots_adjust(wspace=0.04, hspace=0.06,
                        left=0.005, right=0.995, top=0.995, bottom=0.005)
    return fig


def main():
    args = parse_args(sys.argv[1:])
    root = Path(args.folder)
    if not root.exists() or not root.is_dir():
        print(f"Folder not found: {root}", file=sys.stderr)
        sys.exit(2)

    groups = discover_pngs(root)
    if not groups:
        print(f"No PyBDSF PNGs found under {root} (expected files at .../png/*.png)")
        return

    sources = sorted(groups.keys())
    columns = resolve_columns(groups, args)
    print(f"Found {len(sources)} source(s), {len(columns)} column(s).")

    out_path = Path(args.output) if args.output else (root / "montage")
    if out_path.suffix.lower() in (".png", ".pdf"):
        out_path = out_path.with_suffix("")

    pages = list(chunked(sources, args.per_page))

    write_png = args.format in ("png", "both")
    write_pdf = args.format in ("pdf", "both")

    pdf = None
    if write_pdf:
        pdf_path = out_path.with_suffix(".pdf")
        pdf = PdfPages(str(pdf_path))
        print(f"Writing PDF: {pdf_path}")

    for i, page_sources in enumerate(pages, start=1):
        fig = render_page(page_sources, groups, columns, args.cell_size)

        if write_png:
            if len(pages) == 1:
                png_path = out_path.with_suffix(".png")
            else:
                png_path = out_path.with_name(out_path.name + f"_p{i}").with_suffix(".png")
            fig.savefig(str(png_path), dpi=150, bbox_inches="tight")
            print(f"Wrote PNG: {png_path}  (page {i}/{len(pages)})")

        if pdf is not None:
            pdf.savefig(fig, bbox_inches="tight")

        plt.close(fig)

    if pdf is not None:
        pdf.close()


if __name__ == "__main__":
    main()
