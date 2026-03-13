"""
Generate side-by-side PNG images comparing ground truth vs. predictions
for a given evaluation ID.

One PNG is produced per crop.  All organelles are overlaid in each panel
using the same canonical colors as the Neuroglancer viewer.

GT and prediction arrays are aligned using their physical (nm) coordinates
stored in the zarr metadata.  If raw EM data is available (via S3 using
s3fs), it is loaded and restricted to the bounding box of the GT+prediction
union before being shown as a grayscale background.

Output: <RESULTS_DIR>/eval_images/<eval_id>/<crop>.png
"""

import hashlib
import json
import os

import matplotlib
import numpy as np
import pandas as pd
import zarr

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

try:
    import s3fs
    _HAS_S3FS = True
except ImportError:
    _HAS_S3FS = False

from config import load_config

config = load_config()
RESULTS_DIR = config["RESULTS_DIR"]
EVALUATIONS_CSV = config["EVALUATIONS_CSV"]
GT_DATA_PATH = config.get("GT_DATA_PATH")
EM_S3_URL_TEMPLATE = config.get("EM_S3_URL_TEMPLATE")

CROP_MANIFEST_URL = (
    "https://raw.githubusercontent.com/janelia-cellmap/cellmap-segmentation-challenge/"
    "refs/heads/main/src/cellmap_segmentation_challenge/utils/test_crop_manifest.csv"
)

# Organelle color map — kept in sync with neuroglancer_utils.py
ORGANELLE_COLORS = {
    "mito":        "#22cc44",
    "mito_lum":    "#33dd55",
    "mito_mem":    "#118833",
    "mito_ribo":   "#44ee66",
    "er":          "#3388ff",
    "er_lum":      "#55aaff",
    "er_mem":      "#1166cc",
    "er_mem_all":  "#2277dd",
    "eres":        "#0044aa",
    "eres_lum":    "#1155bb",
    "eres_mem":    "#003399",
    "golgi":       "#ffcc00",
    "golgi_lum":   "#ffdd33",
    "golgi_mem":   "#ddaa00",
    "nuc":         "#9933ff",
    "nucpl":       "#bb66ff",
    "ne":          "#7722cc",
    "ne_lum":      "#8833dd",
    "ne_mem":      "#6611bb",
    "ne_mem_all":  "#9944ee",
    "np":          "#550099",
    "np_in":       "#6600aa",
    "np_out":      "#440088",
    "ld":          "#ff8800",
    "ld_lum":      "#ff9933",
    "ld_mem":      "#dd6600",
    "lyso":        "#ff2200",
    "lyso_lum":    "#ff4433",
    "lyso_mem":    "#cc1100",
    "endo":        "#00ccbb",
    "endo_lum":    "#33ddcc",
    "endo_mem":    "#009988",
    "ves":         "#ff66aa",
    "ves_lum":     "#ff88bb",
    "ves_mem":     "#dd4488",
    "perox":       "#cc6633",
    "perox_lum":   "#dd7744",
    "perox_mem":   "#aa4422",
    "mt":          "#88ee00",
    "mt_in":       "#99ff11",
    "mt_out":      "#66cc00",
    "chrom":       "#ff00ff",
    "echrom":      "#ff33cc",
    "hchrom":      "#cc00cc",
    "cell":        "#cccccc",
    "cyto":        "#88bbdd",
    "ecs":         "#aaddaa",
    "pm":          "#666666",
}


def _get_org_color(name: str) -> str:
    """Return a consistent hex color for the given organelle name."""
    if name in ORGANELLE_COLORS:
        return ORGANELLE_COLORS[name]
    h = hashlib.md5(name.encode()).hexdigest()
    return f"#{h[:6]}"


def _hex_to_rgb(hex_color: str) -> tuple:
    """Convert '#rrggbb' to (r, g, b) floats in [0, 1]."""
    h = hex_color.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


# ---------------------------------------------------------------------------
# Zarr / coordinate helpers
# ---------------------------------------------------------------------------

def _load_zarr_meta(zarr_path: str):
    """
    Open a zarr array and return (arr, translation, voxel_size).

    translation and voxel_size are numpy float64 arrays ordered (z, y, x) in nm.
    Returns (None, None, None) on failure.
    """
    try:
        arr = zarr.open(zarr_path, mode="r")
        attrs = dict(arr.attrs)
        translation = np.array(attrs.get("translation", attrs.get("offset",     [0.0, 0.0, 0.0])), dtype=float)
        voxel_size  = np.array(attrs.get("voxel_size",  attrs.get("resolution", [1.0, 1.0, 1.0])), dtype=float)
        return arr, translation, voxel_size
    except Exception:
        return None, None, None


def _phys_bounds(shape, translation, voxel_size):
    """
    Physical bounding box of a 3-D array (z_min, z_max, y_min, y_max, x_min, x_max) in nm.
    """
    z0, y0, x0 = translation
    return (
        z0, z0 + shape[0] * voxel_size[0],
        y0, y0 + shape[1] * voxel_size[1],
        x0, x0 + shape[2] * voxel_size[2],
    )


def _extract_slice_at_z(arr, translation, voxel_size, phys_z, crop_yx=None):
    """
    Extract the 2-D cross-section at physical z coordinate *phys_z*.

    Args:
        arr:         zarr array of shape (nz, ny, nx)
        translation: physical position of voxel [0,0,0] in nm (z, y, x)
        voxel_size:  nm per voxel (z, y, x)
        phys_z:      physical z coordinate in nm
        crop_yx:     optional (y_min, y_max, x_min, x_max) in nm — restricts the
                     loaded region to only the overlap with this bounding box.
                     Use this for large arrays (e.g. raw EM) to avoid loading
                     the full slice into memory.

    Returns:
        slice_2d : ndarray of shape (ny', nx')
        extent   : (y_min, y_max, x_min, x_max) in nm — physical bounds of the
                   returned slice (may be smaller than the full array if crop_yx
                   was supplied)
    """
    z_idx = int(np.clip(
        round((phys_z - translation[0]) / voxel_size[0]),
        0, arr.shape[0] - 1,
    ))

    if crop_yx is not None:
        cy0, cy1, cx0, cx1 = crop_yx
        # Convert physical crop bounds to voxel indices (clamped to array bounds)
        vy0 = int(np.clip(np.floor((cy0 - translation[1]) / voxel_size[1]), 0, arr.shape[1]))
        vy1 = int(np.clip(np.ceil( (cy1 - translation[1]) / voxel_size[1]), 0, arr.shape[1]))
        vx0 = int(np.clip(np.floor((cx0 - translation[2]) / voxel_size[2]), 0, arr.shape[2]))
        vx1 = int(np.clip(np.ceil( (cx1 - translation[2]) / voxel_size[2]), 0, arr.shape[2]))
        # Load only the cropped sub-region — no full-plane read
        slice_2d = np.array(arr[z_idx, vy0:vy1, vx0:vx1])
        # Physical extent of the actually-loaded region
        y_min = translation[1] + vy0 * voxel_size[1]
        y_max = translation[1] + vy1 * voxel_size[1]
        x_min = translation[2] + vx0 * voxel_size[2]
        x_max = translation[2] + vx1 * voxel_size[2]
    else:
        slice_2d = np.array(arr[z_idx])
        y_min = translation[1]
        y_max = translation[1] + arr.shape[1] * voxel_size[1]
        x_min = translation[2]
        x_max = translation[2] + arr.shape[2] * voxel_size[2]

    return slice_2d, (y_min, y_max, x_min, x_max)


def _load_em_slice(
    dataset_name: str,
    phys_z: float,
    canvas_bounds: tuple,
    target_voxel_nm: float = 8.0,
):
    """
    Load a raw EM grayscale slice from the public COSEM S3 bucket.

    Only the sub-region that overlaps with *canvas_bounds* is read from the
    remote array — the full EM plane is never loaded into memory.

    Args:
        dataset_name:   COSEM dataset name (e.g. 'jrc_hela-2')
        phys_z:         physical z coordinate in nm for the slice
        canvas_bounds:  (y_min, y_max, x_min, x_max) in nm — the GT/prediction
                        union bounding box; restricts which part of the EM is loaded
        target_voxel_nm: preferred EM resolution level (nm/voxel); the closest
                        available level is chosen to minimise data transfer

    Returns:
        (normalized_float32_slice, (y_min, y_max, x_min, x_max))  or  (None, None)
    """
    if not _HAS_S3FS or not EM_S3_URL_TEMPLATE:
        return None, None

    s3_path = EM_S3_URL_TEMPLATE.format(dataset_name=dataset_name)
    try:
        fs = s3fs.S3FileSystem(anon=True)
        store = s3fs.S3Map(s3_path, s3=fs)
        root = zarr.open(store, mode="r")

        # Parse OME-NGFF multiscales metadata to find resolution levels
        attrs = dict(root.attrs)
        datasets = attrs.get("multiscales", [{}])[0].get("datasets", [])

        best_path = "s0"
        best_vox = None
        for ds in datasets:
            path = ds.get("path", "s0")
            for t in ds.get("coordinateTransformations", []):
                if t.get("type") == "scale":
                    vox = np.array(t["scale"], dtype=float)  # (z, y, x) in nm
                    if best_vox is None or abs(vox[-1] - target_voxel_nm) < abs(best_vox[-1] - target_voxel_nm):
                        best_vox = vox
                        best_path = path

        arr = root[best_path]
        arr_attrs = dict(arr.attrs)
        translation = np.array(
            arr_attrs.get("translation", arr_attrs.get("offset", [0.0, 0.0, 0.0])),
            dtype=float,
        )
        voxel_size = best_vox if best_vox is not None else np.array([4.0, 4.0, 4.0])

        slice_2d, extent = _extract_slice_at_z(
            arr, translation, voxel_size, phys_z, crop_yx=canvas_bounds
        )

        # Normalize to [0, 1]
        s_min, s_max = float(slice_2d.min()), float(slice_2d.max())
        if s_max > s_min:
            slice_2d = (slice_2d.astype(np.float32) - s_min) / (s_max - s_min)
        else:
            slice_2d = np.zeros_like(slice_2d, dtype=np.float32)

        return slice_2d, extent

    except Exception as e:
        print(f"  Warning: could not load EM from S3 ({dataset_name}): {e}")
        return None, None


# ---------------------------------------------------------------------------
# Figure building
# ---------------------------------------------------------------------------

def _make_eval_image(
    gt_org_slices: dict,
    pred_org_slices: dict,
    em_data=None,
    canvas_bounds=None,
    title: str = "",
) -> plt.Figure:
    """
    Build a side-by-side figure:  [GT panel | Prediction panel].

    All organelles are overlaid using their canonical colors.  If *em_data*
    is provided it is shown as a grayscale background on both panels.
    Axis limits are set to *canvas_bounds* so the EM (which has a much
    larger FOV) is automatically cropped to the GT/prediction region.

    All spatial coordinates are in nm.  The imshow *extent* parameter is used
    for coordinate alignment so arrays with different voxel sizes and offsets
    are composited correctly without any manual resampling.

    Args:
        gt_org_slices:   {organelle: (2D ndarray, (y_min, y_max, x_min, x_max))}
        pred_org_slices: same structure
        em_data:         (2D float[0,1] ndarray, (y_min, y_max, x_min, x_max)) or None
        canvas_bounds:   (y_min, y_max, x_min, x_max) in nm — axis limits
                         (defaults to union of all slice extents)
        title:           figure suptitle string

    Returns:
        matplotlib Figure
    """
    # Derive canvas bounds if not supplied
    if canvas_bounds is None:
        all_extents = [
            ext
            for d in (gt_org_slices, pred_org_slices)
            for _, ext in d.values()
        ]
        if not all_extents:
            fig, ax = plt.subplots()
            ax.text(0.5, 0.5, "No data", transform=ax.transAxes, ha="center")
            return fig
        y_mins, y_maxs, x_mins, x_maxs = zip(*all_extents)
        canvas_bounds = (min(y_mins), max(y_maxs), min(x_mins), max(x_maxs))

    y_min, y_max, x_min, x_max = canvas_bounds

    fig, axes = plt.subplots(1, 2, figsize=(12, 6))
    fig.patch.set_facecolor("#1a1a1a")

    legend_handles = []
    seen_orgs: set = set()

    for ax, panel_label, org_slices in zip(
        axes, ("Ground Truth", "Prediction"), (gt_org_slices, pred_org_slices)
    ):
        ax.set_facecolor("black")

        # Axis limits = GT/prediction union bounding box (clips the EM background)
        ax.set_xlim(x_min, x_max)
        # y_max at bottom (y increases downward), y_min at top
        ax.set_ylim(y_max, y_min)
        ax.set_aspect("equal")
        ax.set_title(panel_label, fontsize=12, color="white", pad=4)
        ax.tick_params(colors="white", labelsize=7)
        for spine in ax.spines.values():
            spine.set_edgecolor("#555555")

        # -- EM grayscale background --
        # extent = [left, right, bottom, top] with origin='upper'
        #   • top    = physical y_min (first row of the slice)
        #   • bottom = physical y_max (last  row of the slice)
        # matplotlib clips the image to the axis xlim/ylim automatically.
        if em_data is not None:
            em_arr, (em_y0, em_y1, em_x0, em_x1) = em_data
            ax.imshow(
                em_arr,
                extent=[em_x0, em_x1, em_y1, em_y0],
                origin="upper",
                cmap="gray",
                vmin=0, vmax=1,
                aspect="auto",
                interpolation="bilinear",
                zorder=0,
            )

        # -- Organelle masks --
        for org, (slice_2d, (oy0, oy1, ox0, ox1)) in sorted(org_slices.items()):
            r, g, b = _hex_to_rgb(_get_org_color(org))

            # RGBA image: fully transparent background, colored foreground
            rgba = np.zeros((*slice_2d.shape, 4), dtype=np.float32)
            rgba[slice_2d > 0] = [r, g, b, 0.85]

            ax.imshow(
                rgba,
                extent=[ox0, ox1, oy1, oy0],
                origin="upper",
                aspect="auto",
                interpolation="nearest",
                zorder=1,
            )

            if org not in seen_orgs:
                seen_orgs.add(org)
                legend_handles.append(
                    plt.Rectangle((0, 0), 1, 1, fc=(r, g, b, 0.85), label=org)
                )

    if title:
        fig.suptitle(title, fontsize=10, color="white", y=1.0)

    if legend_handles:
        fig.legend(
            handles=legend_handles,
            loc="lower center",
            ncol=min(len(legend_handles), 10),
            fontsize=7,
            framealpha=0.4,
            facecolor="#333333",
            labelcolor="white",
            bbox_to_anchor=(0.5, -0.06),
        )

    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _prepare_eval_data(
    eval_id: int,
    crops: list[str] | None,
    organelles: list[str] | None,
    evaluations_df=None,
    crop_to_dataset_map: dict | None = None,
) -> tuple | None:
    """
    Load and validate the data needed to generate eval images.

    Returns:
        (pred_zarr_root, crop_to_orgs, crop_to_dataset) on success, or None on error.
    """
    # Look up prediction data path
    if evaluations_df is not None:
        df_evals = evaluations_df
    else:
        df_evals = pd.read_csv(EVALUATIONS_CSV)
        df_evals.columns = [c.replace("\ufeff", "") for c in df_evals.columns]

    row = df_evals[df_evals["evaluation_id"] == int(eval_id)]
    if row.empty:
        print(f"Evaluation ID {eval_id} not found in evaluations CSV")
        return None
    pred_zarr_root = row.iloc[0]["data_path"] + ".zarr"

    # Load results file → {crop: [organelle, ...]}
    results_file = os.path.join(RESULTS_DIR, f"eval_{eval_id}.results")
    if not os.path.exists(results_file):
        print(f"Results file not found: {results_file}")
        return None

    with open(results_file) as f:
        results = json.load(f)

    skip_keys = {
        "overall_instance_score", "overall_semantic_score", "overall_score",
        "label_scores", "total_evals", "num_evals_done", "status",
        "is_missing", "git_version",
    }
    crop_to_orgs: dict[str, list[str]] = {
        crop: sorted(
            org for org in crop_data
            if organelles is None or org in organelles
        )
        for crop, crop_data in results.items()
        if crop not in skip_keys and (crops is None or crop in crops)
    }
    crop_to_orgs = {c: orgs for c, orgs in crop_to_orgs.items() if orgs}

    # Crop manifest for EM lookups
    if crop_to_dataset_map is not None:
        crop_to_dataset: dict[str, str] = crop_to_dataset_map
    else:
        crop_to_dataset = {}
        if _HAS_S3FS and EM_S3_URL_TEMPLATE:
            try:
                df_manifest = pd.read_csv(CROP_MANIFEST_URL)
                crop_to_dataset = (
                    df_manifest.drop_duplicates(subset=["crop_name"])[["crop_name", "dataset"]]
                    .set_index("crop_name")["dataset"]
                    .to_dict()
                )
                crop_to_dataset = {str(k): v for k, v in crop_to_dataset.items()}
            except Exception as e:
                print(f"  Warning: could not load crop manifest: {e}")

    return pred_zarr_root, crop_to_orgs, crop_to_dataset


def _iter_crop_figures(eval_id: int, pred_zarr_root: str, crop_to_orgs: dict, crop_to_dataset: dict):
    """
    Yield (crop_name, figure) for each crop in crop_to_orgs.

    Caller is responsible for closing each figure after use.
    """
    for crop, org_list in sorted(crop_to_orgs.items()):
        print(f"\nCrop: {crop}  ({len(org_list)} organelles)")

        gt_arrays:   dict[str, tuple] = {}
        pred_arrays: dict[str, tuple] = {}

        z_mins, z_maxs = [], []
        y_mins, y_maxs = [], []
        x_mins, x_maxs = [], []

        for org in org_list:
            gt_path   = os.path.join(GT_DATA_PATH, crop, org) if GT_DATA_PATH else None
            pred_path = os.path.join(pred_zarr_root, crop, org)

            gt_arr, gt_t, gt_vs       = _load_zarr_meta(gt_path) if gt_path else (None, None, None)
            pred_arr, pred_t, pred_vs = _load_zarr_meta(pred_path)

            if gt_arr is None and pred_arr is None:
                print(f"  {org}: no data, skipping")
                continue

            for arr, t, vs in ((gt_arr, gt_t, gt_vs), (pred_arr, pred_t, pred_vs)):
                if arr is None:
                    continue
                z0, z1, y0, y1, x0, x1 = _phys_bounds(arr.shape, t, vs)
                z_mins.append(z0); z_maxs.append(z1)
                y_mins.append(y0); y_maxs.append(y1)
                x_mins.append(x0); x_maxs.append(x1)

            gt_arrays[org]   = (gt_arr, gt_t, gt_vs)
            pred_arrays[org] = (pred_arr, pred_t, pred_vs)

        if not z_mins:
            print(f"  No valid data for {crop}, skipping")
            continue

        union_z_center = (min(z_mins) + max(z_maxs)) / 2
        canvas_bounds  = (min(y_mins), max(y_maxs), min(x_mins), max(x_maxs))

        gt_slices_2d:   dict[str, tuple] = {}
        pred_slices_2d: dict[str, tuple] = {}

        for org in list(gt_arrays.keys()):
            gt_arr, gt_t, gt_vs       = gt_arrays[org]
            pred_arr, pred_t, pred_vs = pred_arrays[org]

            if gt_arr is not None:
                sl, ext = _extract_slice_at_z(gt_arr, gt_t, gt_vs, union_z_center)
                gt_slices_2d[org] = (sl, ext)

            if pred_arr is not None:
                sl, ext = _extract_slice_at_z(pred_arr, pred_t, pred_vs, union_z_center)
                pred_slices_2d[org] = (sl, ext)

        em_data = None
        crop_num     = crop.removeprefix("crop")
        dataset_name = crop_to_dataset.get(crop_num)
        if dataset_name:
            print(f"  Loading EM for {dataset_name} …")
            em_slice_2d, em_extent = _load_em_slice(
                dataset_name, union_z_center, canvas_bounds
            )
            if em_slice_2d is not None:
                em_data = (em_slice_2d, em_extent)

        fig = _make_eval_image(
            gt_org_slices=gt_slices_2d,
            pred_org_slices=pred_slices_2d,
            em_data=em_data,
            canvas_bounds=canvas_bounds,
            title=f"eval {eval_id}  |  {crop}",
        )

        yield crop, fig


def make_eval_images(
    eval_id: int,
    output_dir: str | None = None,
    crops: list[str] | None = None,
    organelles: list[str] | None = None,
):
    """
    Generate one side-by-side GT vs. prediction PNG per crop.

    For each crop all organelles are overlaid with canonical colors.
    Arrays are aligned via their physical (nm) coordinates.
    Raw EM data is loaded from S3 (if s3fs is installed) and restricted
    to the GT+prediction union bounding box.

    Args:
        eval_id:    Evaluation ID.
        output_dir: Output directory (default: <RESULTS_DIR>/eval_images/<eval_id>/).
        crops:      Restrict to these crop names (None = all).
        organelles: Restrict to these organelle names (None = all).
    """
    if output_dir is None:
        output_dir = os.path.join(RESULTS_DIR, "eval_images", str(eval_id))
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    print(f"Output directory: {output_dir}")

    result = _prepare_eval_data(eval_id, crops, organelles)
    if result is None:
        return
    pred_zarr_root, crop_to_orgs, crop_to_dataset = result
    print(f"Prediction zarr root: {pred_zarr_root}")
    print(f"Processing {len(crop_to_orgs)} crops")

    for crop, fig in _iter_crop_figures(eval_id, pred_zarr_root, crop_to_orgs, crop_to_dataset):
        out_path = os.path.join(output_dir, f"{crop}.png")
        fig.savefig(out_path, dpi=150, bbox_inches="tight",
                    facecolor=fig.get_facecolor())
        plt.close(fig)
        print(f"  Saved → {out_path}")

    print("\nDone.")


def generate_eval_images_buffers(
    eval_id: int,
    crops: list[str] | None = None,
    organelles: list[str] | None = None,
    evaluations_df=None,
    crop_to_dataset_map: dict | None = None,
) -> dict[str, bytes]:
    """
    Generate side-by-side GT vs. prediction images in memory.

    Like make_eval_images but returns PNG bytes instead of saving to disk.
    Accepts pre-loaded DataFrames to avoid redundant I/O when called from app.py.

    Args:
        eval_id:             Evaluation ID.
        crops:               Restrict to these crop names (None = all).
        organelles:          Restrict to these organelle names (None = all).
        evaluations_df:      Pre-loaded evaluations DataFrame (optional).
        crop_to_dataset_map: Pre-loaded crop→dataset mapping (optional).

    Returns:
        {crop_name: png_bytes} dict (empty on error).
    """
    import io

    result = _prepare_eval_data(eval_id, crops, organelles, evaluations_df, crop_to_dataset_map)
    if result is None:
        return {}
    pred_zarr_root, crop_to_orgs, crop_to_dataset = result

    buffers: dict[str, bytes] = {}
    for crop, fig in _iter_crop_figures(eval_id, pred_zarr_root, crop_to_orgs, crop_to_dataset):
        buf = io.BytesIO()
        fig.savefig(buf, dpi=150, bbox_inches="tight", format="png",
                    facecolor=fig.get_facecolor())
        plt.close(fig)
        buf.seek(0)
        buffers[crop] = buf.getvalue()

    return buffers


# ---------------------------------------------------------------------------
# CLI entry-point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Save side-by-side GT vs. prediction PNGs for an evaluation."
    )
    parser.add_argument("eval_id", type=int, help="Evaluation ID")
    parser.add_argument(
        "--output-dir", default=None,
        help="Output directory (default: <RESULTS_DIR>/eval_images/<eval_id>/)",
    )
    parser.add_argument("--crops", nargs="+", default=None)
    parser.add_argument("--organelles", nargs="+", default=None)
    args = parser.parse_args()

    make_eval_images(
        eval_id=args.eval_id,
        output_dir=args.output_dir,
        crops=args.crops,
        organelles=args.organelles,
    )
