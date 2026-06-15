"""
Flask web application for interactive visualization of cellmap challenge results.
"""

import argparse
import csv
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import random
import webbrowser
import zipfile

from flask import Flask, render_template, jsonify, request, send_file
from flask_cors import CORS

# Import local modules
from data_loader import (
    load_eval_results,
    load_evaluations_csv,
    load_crop_manifest,
    merge_data,
    get_filter_options,
    compute_histogram_data,
    get_submissions_in_bin,
)
from neuroglancer_utils import (
    initialize_neuroglancer_server,
    get_neuroglancer_port,
    create_viewer_url,
    create_pairwise_review_url,
    get_available_organelles,
)
from config import load_config, save_config
from deduplicate_evaluations import deduplicate_evaluations

# Global data storage
df_results = None
df_aggregate = None
df_evaluations = None
filter_options = None
crop_to_dataset = None

APP_DIR = Path(__file__).resolve().parent
PAIRWISE_REVIEW_PREFIX = "pairwise_review"
PAIRWISE_REVIEW_POINTER = APP_DIR / ".pairwise_review_current"
PAIRWISE_REVIEW_LEGACY_CSV = APP_DIR / "pairwise_review.csv"
PAIRWISE_RANDOM_SEED = 20260615
PAIRWISE_REVIEW_FIELDS = [
    "task_index",
    "crop",
    "organelle",
    "left_eval_id",
    "left_username",
    "left_submission_name",
    "left_data_path",
    "right_eval_id",
    "right_username",
    "right_submission_name",
    "right_data_path",
    "winner_side",
    "winner_eval_id",
    "winner_username",
    "winner_submission_name",
    "reviewed_at",
    "notes",
]

# Load configuration
config = load_config()
RESULTS_DIR = config["RESULTS_DIR"]
EVALUATIONS_CSV = config["EVALUATIONS_CSV"]
GT_DATA_PATH = config["GT_DATA_PATH"]

app = Flask(__name__)
CORS(app)  # Enable CORS for API requests


def run_deduplication(config):
    """
    Run deduplication on evaluations and update config to point to deduplicated file.

    Args:
        config: Configuration dictionary

    Returns:
        Updated configuration dictionary
    """
    results_dir = config["RESULTS_DIR"]
    input_csv = config["EVALUATIONS_CSV"]
    output_csv = input_csv.replace(".csv", "_deduplicated.csv")

    print("Running evaluation deduplication...")
    try:
        _, stats = deduplicate_evaluations(input_csv, results_dir, output_csv)
        print(f"  Removed {stats['removed_count']} duplicate evaluations")

        # Update config to point to deduplicated file
        config["EVALUATIONS_CSV"] = output_csv
        # save_config(config)
        print(f"  Updated config to use: {output_csv}")

    except Exception as e:
        print(f"  Warning: Deduplication failed: {e}")
        print("  Continuing with existing evaluations file...")

    return config


def init_data(skip_dedup=False):
    """Load all data on startup."""
    global df_results, df_aggregate, df_evaluations, filter_options, crop_to_dataset
    global config, EVALUATIONS_CSV

    # Run deduplication unless skipped
    if not skip_dedup:
        config = run_deduplication(config)
        EVALUATIONS_CSV = config["EVALUATIONS_CSV"]
    else:
        print("Skipping deduplication (--skip-dedup flag provided)")

    print("Initializing Neuroglancer server...")
    initialize_neuroglancer_server()

    # Load evaluations CSV first to get the list of valid evaluation IDs
    print("Loading evaluations metadata...")
    df_evals = load_evaluations_csv(EVALUATIONS_CSV)
    print(f"Loaded {len(df_evals)} evaluation records")

    # Extract evaluation IDs to filter which results files to load
    valid_eval_ids = set(df_evals["evaluation_id"].tolist())

    print("Loading evaluation results (filtered by evaluations CSV)...")
    df_res, df_agg = load_eval_results(RESULTS_DIR, eval_ids=valid_eval_ids)

    print(f"Loaded {len(df_res)} result rows and {len(df_agg)} aggregate rows")

    print("Merging data...")
    df_results, df_aggregate = merge_data(df_res, df_agg, df_evals)
    df_evaluations = df_evals

    print("Computing filter options...")
    filter_options = get_filter_options(df_results, df_aggregate)
    print(f"Available metrics: {len(filter_options['metrics'])}")
    print(f"Available crops: {len(filter_options['crops'])}")
    print(f"Available organelles: {len(filter_options['organelles'])}")

    print("Loading crop manifest for EM data...")
    crop_to_dataset = load_crop_manifest()
    print(f"Loaded crop-to-dataset mapping for {len(crop_to_dataset)} crops")

    print("Data initialization complete!")


@app.route("/")
def index():
    """Serve the main page."""
    return render_template("index.html")


@app.route("/compare")
def compare():
    """Serve the pairwise GT-vs-prediction review page."""
    return render_template("compare.html")


@app.route("/api/filters")
def get_filters():
    """
    Get available filter options.

    Returns:
        JSON: {metrics: [...], crops: [...], organelles: [...]}
    """
    return jsonify(filter_options)


@app.route("/api/histogram_data")
def histogram_data():
    """
    Compute histogram data for a given metric.

    Query params:
        - metric: Metric name (required)
        - crop: Crop filter (optional)
        - organelle: Organelle filter (optional)
        - bins: Number of bins (optional, default=20)
        - exclude_missing: Exclude missing values (optional, default=true)
        - eval_id: Evaluation ID filter (optional)
        - username: Username filter (optional)
        - date_from: Start date 'YYYY-MM-DD' inclusive (optional)
        - date_to: End date 'YYYY-MM-DD' inclusive (optional)

    Returns:
        JSON: {bins: [...], counts: [...], bin_edges: [...], bin_width: float}
    """
    metric = request.args.get("metric")
    crop = request.args.get("crop", "")
    organelle = request.args.get("organelle", "")
    bins = int(request.args.get("bins", 20))
    exclude_missing = request.args.get("exclude_missing", "true").lower() == "true"
    eval_id = request.args.get("eval_id")
    username = request.args.get("username", "")
    date_from = request.args.get("date_from", "") or None
    date_to = request.args.get("date_to", "") or None

    if not metric:
        return jsonify({"error": "Metric parameter required"}), 400

    # Determine which dataframe to use
    if metric in filter_options.get("overall_metrics", []):
        # Use aggregate dataframe
        df = df_aggregate
        # For aggregate metrics, we don't filter by crop/organelle
        crop = None
        organelle = None
    else:
        # Use per-crop results dataframe
        df = df_results

    try:
        hist_data = compute_histogram_data(
            df,
            metric,
            crop=crop,
            organelle=organelle,
            bins=bins,
            exclude_missing=exclude_missing,
            eval_id=eval_id,
            username=username,
            date_from=date_from,
            date_to=date_to,
        )
        return jsonify(hist_data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/bin_submissions")
def bin_submissions():
    """
    Get submissions in a specific histogram bin, or all submissions if no bin specified.

    Query params:
        - metric: Metric name (required)
        - bin_min: Minimum bin value (optional, if not provided returns all)
        - bin_max: Maximum bin value (optional, if not provided returns all)
        - crop: Crop filter (optional)
        - organelle: Organelle filter (optional)
        - eval_id: Evaluation ID filter (optional)
        - username: Username filter (optional)
        - date_from: Start date 'YYYY-MM-DD' inclusive (optional)
        - date_to: End date 'YYYY-MM-DD' inclusive (optional)

    Returns:
        JSON: [{eval_id, username, score, submission_name, created_at}, ...]
    """
    metric = request.args.get("metric")
    bin_min = request.args.get("bin_min")
    bin_max = request.args.get("bin_max")
    crop = request.args.get("crop", "")
    organelle = request.args.get("organelle", "")
    eval_id = request.args.get("eval_id")
    username = request.args.get("username", "")
    date_from = request.args.get("date_from", "") or None
    date_to = request.args.get("date_to", "") or None

    if not metric:
        return jsonify({"error": "metric parameter required"}), 400

    # Parse bin values if provided
    if bin_min is not None and bin_max is not None:
        try:
            bin_min = float(bin_min)
            bin_max = float(bin_max)
        except ValueError:
            return jsonify({"error": "bin_min and bin_max must be numeric"}), 400
    else:
        # No bin filter - will return all submissions
        bin_min = None
        bin_max = None

    # Determine which dataframe to use
    if metric in filter_options.get("overall_metrics", []):
        df = df_aggregate
        crop = None
        organelle = None
    else:
        df = df_results

    try:
        submissions = get_submissions_in_bin(
            df,
            metric,
            bin_min,
            bin_max,
            crop=crop,
            organelle=organelle,
            eval_id=eval_id,
            username=username,
            date_from=date_from,
            date_to=date_to,
        )
        return jsonify(submissions)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/available_crops")
def available_crops():
    """
    Get available crops for a given evaluation.

    Query params:
        - eval_id: Evaluation ID (required)

    Returns:
        JSON: {crops: ["crop111", "crop112", ...]}
    """
    eval_id = request.args.get("eval_id")

    if not eval_id:
        return jsonify({"error": "eval_id parameter required"}), 400

    try:
        eval_id = int(eval_id)
    except ValueError:
        return jsonify({"error": "eval_id must be numeric"}), 400

    eval_rows = df_results[df_results["evaluation_id"] == eval_id]
    crops = sorted(eval_rows["crop"].dropna().unique().tolist())
    return jsonify({"crops": crops})


@app.route("/api/available_organelles")
def available_organelles():
    """
    Get available organelles for a given evaluation and crop.

    Query params:
        - eval_id: Evaluation ID (required)
        - crop: Crop name (required)

    Returns:
        JSON: {organelles: ["mito", "nuc", ...]}
    """
    eval_id = request.args.get("eval_id")
    crop = request.args.get("crop")

    if not eval_id or not crop:
        return jsonify({"error": "eval_id and crop parameters required"}), 400

    try:
        eval_id = int(eval_id)
    except ValueError:
        return jsonify({"error": "eval_id must be numeric"}), 400

    organelles = get_available_organelles(eval_id, crop, df_results)
    return jsonify({"organelles": organelles})


@app.route("/api/neuroglancer_url")
def neuroglancer_url():
    """
    Generate Neuroglancer viewer URL for a specific evaluation.

    Query params:
        - eval_id: Evaluation ID (required)
        - crop: Crop name (required)
        - organelle: Organelle name (optional, if not provided all organelles will be loaded)
        - organelles: Comma-separated organelle names (optional, overrides organelle if provided)

    Returns:
        JSON: {url: "http://localhost:8080/#!{token}"} or {error: "..."}
    """
    eval_id = request.args.get("eval_id")
    crop = request.args.get("crop")
    organelle = request.args.get("organelle", "")
    organelles_param = request.args.get("organelles", "")

    if not eval_id or not crop:
        return jsonify({"error": "eval_id and crop parameters required"}), 400

    try:
        eval_id = int(eval_id)
    except ValueError:
        return jsonify({"error": "eval_id must be numeric"}), 400

    # Check if crop is valid (not empty filter value)
    if crop == "":
        return (
            jsonify(
                {"error": "Cannot create Neuroglancer viewer without specific crop"}
            ),
            400,
        )

    # If comma-separated organelles provided, use that; otherwise fall back to single organelle
    if organelles_param:
        organelle = organelles_param

    try:
        url = create_viewer_url(
            eval_id,
            crop,
            organelle,
            gt_data_path=GT_DATA_PATH,
            evaluations_df=df_evaluations,
            results_df=df_results,
            crop_to_dataset=crop_to_dataset,
        )

        if url:
            return jsonify({"url": url})
        else:
            return jsonify({"error": "Failed to create Neuroglancer viewer"}), 500

    except Exception as e:
        import traceback

        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


_NG_APP_BASE = "https://neuroglancer-demo.appspot.com/#!"
_NG_STATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ng_states")


def _collect_ng_links(eval_id: int, crop_names: list[str]) -> list[str]:
    """
    Return Neuroglancer demo links for crops that have pre-computed state JSON files.

    Uses the same path transformation as neuroglancer_utils: strips '/nrs/cellmap/'
    prefix to '/nrs/' so the file-server URL matches the public mount point.
    """
    semi_public_url = config.get("SEMI-PUBLIC_URL", "").rstrip("/")
    if not semi_public_url:
        return []

    links = []
    for crop in crop_names:
        state_path = os.path.join(_NG_STATES_DIR, f"{eval_id}_{crop}.json")
        if os.path.exists(state_path):
            # Mirror the path transformation used by neuroglancer_utils
            server_path = state_path.replace("/nrs/cellmap/", "/nrs/").replace(
                "/prfs/cellmap/cellmap/", "/prfs/"
            )
            file_url = semi_public_url + server_path
            links.append(f"{crop}: {_NG_APP_BASE}{file_url}")

    return links


def _crop_sort_key(crop):
    suffix = "".join(ch for ch in str(crop) if ch.isdigit())
    return (int(suffix) if suffix else 0, str(crop))


def _is_reviewed(row):
    return bool(row.get("winner_side", "").strip())


def _task_index(row):
    return int(row["task_index"])


def _review_csv_path_from_name(filename, must_exist=False):
    name = Path(str(filename)).name
    if name != str(filename):
        raise ValueError("Review CSV filename must not include a path")
    if not name.startswith(PAIRWISE_REVIEW_PREFIX) or not name.endswith(".csv"):
        raise ValueError("Review CSV filename must match pairwise_review*.csv")

    path = APP_DIR / name
    if must_exist and not path.exists():
        raise FileNotFoundError(f"Review CSV not found: {name}")
    return path


def _review_csv_candidates():
    return sorted(
        (path for path in APP_DIR.glob(f"{PAIRWISE_REVIEW_PREFIX}*.csv") if path.is_file()),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )


def _new_review_csv_path():
    timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    base_name = f"{PAIRWISE_REVIEW_PREFIX}_{timestamp}"
    for suffix in [""] + [f"_{i:02d}" for i in range(1, 100)]:
        path = APP_DIR / f"{base_name}{suffix}.csv"
        if not path.exists():
            return path
    raise RuntimeError("Could not create a unique pairwise review CSV name")


def _set_active_review_csv(path):
    path = path.resolve()
    if path.parent != APP_DIR:
        raise ValueError("Review CSV must be in the application directory")

    with open(PAIRWISE_REVIEW_POINTER, "w", newline="") as f:
        f.write(f"{path.name}\n")
        f.flush()
        os.fsync(f.fileno())


def _read_active_review_csv_from_pointer():
    if not PAIRWISE_REVIEW_POINTER.exists():
        return None

    try:
        name = PAIRWISE_REVIEW_POINTER.read_text().strip()
        if not name:
            return None
        path = _review_csv_path_from_name(name)
    except (OSError, ValueError):
        return None

    return path if path.exists() else None


def _get_active_review_csv():
    """Return the active pairwise-review CSV, creating a dated target if needed."""
    active_path = _read_active_review_csv_from_pointer()
    if active_path is not None:
        return active_path

    if PAIRWISE_REVIEW_LEGACY_CSV.exists():
        _set_active_review_csv(PAIRWISE_REVIEW_LEGACY_CSV)
        return PAIRWISE_REVIEW_LEGACY_CSV

    candidates = _review_csv_candidates()
    if candidates:
        _set_active_review_csv(candidates[0])
        return candidates[0]

    path = _new_review_csv_path()
    _set_active_review_csv(path)
    return path


def _get_review_submissions():
    """Return the two loaded submissions in CSV order."""
    if df_evaluations is None or df_evaluations.empty:
        raise ValueError("No evaluations are loaded")

    submissions = []
    seen = set()
    for _, row in df_evaluations.iterrows():
        eval_id = int(row["evaluation_id"])
        if eval_id in seen:
            continue
        seen.add(eval_id)
        submissions.append(
            {
                "evaluation_id": eval_id,
                "username": row.get("username", ""),
                "submission_name": row.get("submission_name", ""),
                "data_path": row.get("data_path", ""),
            }
        )

    if len(submissions) != 2:
        raise ValueError(
            f"Pairwise review expects exactly 2 loaded submissions, found {len(submissions)}"
        )

    return submissions


def _build_pairwise_review_rows():
    """Create one review task per shared crop/organelle for the two submissions."""
    if df_results is None or df_results.empty:
        raise ValueError("No per-crop evaluation results are loaded")

    submissions = _get_review_submissions()
    first, second = submissions
    first_id = first["evaluation_id"]
    second_id = second["evaluation_id"]

    first_df = df_results[df_results["evaluation_id"] == first_id]
    second_df = df_results[df_results["evaluation_id"] == second_id]

    common_crops = sorted(
        set(first_df["crop"].dropna().unique())
        & set(second_df["crop"].dropna().unique()),
        key=_crop_sort_key,
    )

    rng = random.Random(PAIRWISE_RANDOM_SEED)
    rows = []
    task_index = 0
    for crop in common_crops:
        first_orgs = set(first_df[first_df["crop"] == crop]["organelle"].dropna())
        second_orgs = set(second_df[second_df["crop"] == crop]["organelle"].dropna())
        for organelle in sorted(first_orgs & second_orgs):
            if rng.random() < 0.5:
                left = first
                right = second
            else:
                left = second
                right = first

            rows.append(
                {
                    "task_index": str(task_index),
                    "crop": crop,
                    "organelle": organelle,
                    "left_eval_id": str(left["evaluation_id"]),
                    "left_username": left["username"],
                    "left_submission_name": left["submission_name"],
                    "left_data_path": left["data_path"],
                    "right_eval_id": str(right["evaluation_id"]),
                    "right_username": right["username"],
                    "right_submission_name": right["submission_name"],
                    "right_data_path": right["data_path"],
                    "winner_side": "",
                    "winner_eval_id": "",
                    "winner_username": "",
                    "winner_submission_name": "",
                    "reviewed_at": "",
                    "notes": "",
                }
            )
            task_index += 1

    if not rows:
        raise ValueError("No shared crop/organelle tasks were found for the two submissions")

    return rows


def _read_review_rows(path):
    if not path.exists():
        return []

    with open(path, "r", newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for row in reader:
            normalized = {field: row.get(field, "") for field in PAIRWISE_REVIEW_FIELDS}
            rows.append(normalized)
        return rows


def _write_review_rows(rows, path):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PAIRWISE_REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
        f.flush()
        os.fsync(f.fileno())


def _ensure_review_rows(path=None):
    path = path or _get_active_review_csv()
    rows = _read_review_rows(path)
    if rows:
        return rows, path

    rows = _build_pairwise_review_rows()
    _write_review_rows(rows, path)
    print(f"Created pairwise review CSV with {len(rows)} tasks: {path}")
    return rows, path


def _find_review_row(rows, task_index):
    for row in rows:
        if _task_index(row) == task_index:
            return row
    return None


def _first_pending_row(rows, after_task_index=None):
    sorted_rows = sorted(rows, key=_task_index)
    pending = [row for row in sorted_rows if not _is_reviewed(row)]
    if not pending:
        return None

    if after_task_index is not None:
        after = [row for row in pending if _task_index(row) > after_task_index]
        if after:
            return after[0]

    return pending[0]


def _adjacent_task_index(rows, task_index, offset):
    sorted_indexes = [_task_index(row) for row in sorted(rows, key=_task_index)]
    try:
        pos = sorted_indexes.index(task_index)
    except ValueError:
        return None

    next_pos = pos + offset
    if next_pos < 0 or next_pos >= len(sorted_indexes):
        return None
    return sorted_indexes[next_pos]


def _review_progress(rows, current_row=None, path=None):
    path = path or _get_active_review_csv()
    total = len(rows)
    reviewed = sum(1 for row in rows if _is_reviewed(row))
    progress = {
        "total": total,
        "reviewed": reviewed,
        "remaining": total - reviewed,
        "csv_name": path.name,
        "csv_path": str(path),
    }

    if current_row:
        crop = current_row["crop"]
        crop_rows = [row for row in rows if row["crop"] == crop]
        crops = sorted({row["crop"] for row in rows}, key=_crop_sort_key)
        progress.update(
            {
                "current_crop": crop,
                "current_crop_index": crops.index(crop) + 1,
                "crop_count": len(crops),
                "crop_total": len(crop_rows),
                "crop_reviewed": sum(1 for row in crop_rows if _is_reviewed(row)),
            }
        )

    return progress


def _public_review_row(row):
    return {
        "task_index": _task_index(row),
        "crop": row["crop"],
        "organelle": row["organelle"],
        "left_label": "Left prediction",
        "right_label": "Right prediction",
        "winner_side": row.get("winner_side", ""),
        "reviewed_at": row.get("reviewed_at", ""),
        "notes": row.get("notes", ""),
    }


def _review_task_summary(row):
    return {
        "task_index": _task_index(row),
        "task_number": _task_index(row) + 1,
        "crop": row["crop"],
        "organelle": row["organelle"],
        "reviewed": _is_reviewed(row),
        "winner_side": row.get("winner_side", ""),
    }


def _review_session_summary(path, active_path=None, rows=None):
    rows = rows if rows is not None else _read_review_rows(path)
    stat = path.stat()
    reviewed = sum(1 for row in rows if _is_reviewed(row))
    active_path = active_path or _get_active_review_csv()
    return {
        "filename": path.name,
        "path": str(path),
        "active": path.resolve() == active_path.resolve(),
        "total": len(rows),
        "reviewed": reviewed,
        "remaining": len(rows) - reviewed,
        "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
    }


@app.route("/api/review/sessions")
def review_sessions():
    """List saved pairwise review CSV sessions."""
    try:
        rows, active_path = _ensure_review_rows()
        candidates = _review_csv_candidates()
        if active_path not in candidates:
            candidates.insert(0, active_path)

        summaries = []
        for path in candidates:
            summaries.append(
                _review_session_summary(
                    path,
                    active_path=active_path,
                    rows=rows if path == active_path else None,
                )
            )

        return jsonify(
            {
                "active_filename": active_path.name,
                "active_path": str(active_path),
                "sessions": summaries,
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/review/tasks")
def review_tasks():
    """List pairwise review tasks, optionally limited to unreviewed rows."""
    status = request.args.get("status", "pending").strip().lower()
    if status not in {"pending", "all"}:
        return jsonify({"error": "status must be pending or all"}), 400

    try:
        rows, review_csv_path = _ensure_review_rows()
        sorted_rows = sorted(rows, key=_task_index)
        if status == "pending":
            sorted_rows = [row for row in sorted_rows if not _is_reviewed(row)]

        return jsonify(
            {
                "csv_name": review_csv_path.name,
                "csv_path": str(review_csv_path),
                "status": status,
                "total": len(rows),
                "reviewed": sum(1 for row in rows if _is_reviewed(row)),
                "tasks": [_review_task_summary(row) for row in sorted_rows],
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/review/session/load", methods=["POST"])
def load_review_session():
    """Switch the active pairwise review session to an existing CSV."""
    payload = request.get_json(silent=True) or {}
    filename = str(payload.get("filename", "")).strip()
    if not filename:
        return jsonify({"error": "filename is required"}), 400

    try:
        path = _review_csv_path_from_name(filename, must_exist=True)
        rows, path = _ensure_review_rows(path)
        _set_active_review_csv(path)
        return jsonify(
            {
                "ok": True,
                "session": _review_session_summary(path, active_path=path, rows=rows),
                "progress": _review_progress(rows, path=path),
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/review/session/new", methods=["POST"])
def new_review_session():
    """Create and switch to a new timestamped pairwise review CSV."""
    try:
        path = _new_review_csv_path()
        rows = _build_pairwise_review_rows()
        _write_review_rows(rows, path)
        _set_active_review_csv(path)
        print(f"Created new pairwise review session: {path}")
        return jsonify(
            {
                "ok": True,
                "session": _review_session_summary(path, active_path=path, rows=rows),
                "progress": _review_progress(rows, path=path),
            }
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/review/state")
def review_state():
    """
    Return the current pairwise review task and a three-pane Neuroglancer URL.

    Query params:
        - task_index: optional explicit task index. If omitted, returns first pending.
    """
    try:
        rows, review_csv_path = _ensure_review_rows()
        task_index_arg = request.args.get("task_index")

        if task_index_arg is not None:
            try:
                requested_index = int(task_index_arg)
            except ValueError:
                return jsonify({"error": "task_index must be numeric"}), 400
            row = _find_review_row(rows, requested_index)
            if row is None:
                return jsonify({"error": f"Task {requested_index} not found"}), 404
        else:
            row = _first_pending_row(rows)
            if row is None:
                return jsonify(
                    {"done": True, "progress": _review_progress(rows, path=review_csv_path)}
                )

        task_index = _task_index(row)
        viewer_url = create_pairwise_review_url(
            left_eval_id=int(row["left_eval_id"]),
            right_eval_id=int(row["right_eval_id"]),
            crop=row["crop"],
            organelle=row["organelle"],
            gt_data_path=GT_DATA_PATH,
            evaluations_df=df_evaluations,
            crop_to_dataset=crop_to_dataset,
        )

        if not viewer_url:
            return jsonify({"error": "Failed to create review Neuroglancer viewer"}), 500

        pending_after = _first_pending_row(rows, after_task_index=task_index)

        return jsonify(
            {
                "done": False,
                "task": _public_review_row(row),
                "viewer_url": viewer_url,
                "progress": _review_progress(rows, row, review_csv_path),
                "previous_task_index": _adjacent_task_index(rows, task_index, -1),
                "next_task_index": _adjacent_task_index(rows, task_index, 1),
                "next_pending_task_index": (
                    _task_index(pending_after) if pending_after else None
                ),
            }
        )
    except Exception as e:
        import traceback

        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route("/api/review/decision", methods=["POST"])
def review_decision():
    """
    Save a pairwise review decision.

    JSON body:
        - task_index: review task index
        - winner_side: one of left, right, tie, unsure
        - notes: optional free text
    """
    payload = request.get_json(silent=True) or {}
    winner_side = str(payload.get("winner_side", "")).strip().lower()
    if winner_side not in {"left", "right", "tie", "unsure"}:
        return jsonify({"error": "winner_side must be left, right, tie, or unsure"}), 400

    try:
        task_index = int(payload.get("task_index"))
    except (TypeError, ValueError):
        return jsonify({"error": "task_index must be numeric"}), 400

    rows, review_csv_path = _ensure_review_rows()
    row = _find_review_row(rows, task_index)
    if row is None:
        return jsonify({"error": f"Task {task_index} not found"}), 404

    row["winner_side"] = winner_side
    row["reviewed_at"] = datetime.now(timezone.utc).isoformat()
    row["notes"] = str(payload.get("notes", "")).strip()

    if winner_side in {"left", "right"}:
        row["winner_eval_id"] = row[f"{winner_side}_eval_id"]
        row["winner_username"] = row[f"{winner_side}_username"]
        row["winner_submission_name"] = row[f"{winner_side}_submission_name"]
    else:
        row["winner_eval_id"] = ""
        row["winner_username"] = ""
        row["winner_submission_name"] = ""

    _write_review_rows(rows, review_csv_path)

    next_pending = _first_pending_row(rows, after_task_index=task_index)
    return jsonify(
        {
            "ok": True,
            "next_pending_task_index": (
                _task_index(next_pending) if next_pending else None
            ),
            "progress": _review_progress(rows, row, review_csv_path),
        }
    )


@app.route("/api/review/csv")
def review_csv():
    """Download the pairwise review CSV."""
    _, review_csv_path = _ensure_review_rows()
    return send_file(
        review_csv_path,
        mimetype="text/csv",
        as_attachment=True,
        download_name=review_csv_path.name,
    )


@app.route("/api/export_images")
def export_images():
    """
    Generate and download GT vs. prediction comparison images.

    Query params:
        - eval_id: Evaluation ID (required)
        - crop: Crop name (optional; if omitted all crops are exported)
        - organelles: Comma-separated organelle names (optional)

    Returns:
        Single PNG when one crop is requested, ZIP of PNGs otherwise.
    """
    from make_eval_images import generate_eval_images_buffers

    eval_id = request.args.get("eval_id")
    crop = request.args.get("crop", "")
    crops_param = request.args.get("crops", "")
    organelles_param = request.args.get("organelles", "")

    if not eval_id:
        return jsonify({"error": "eval_id parameter required"}), 400

    try:
        eval_id = int(eval_id)
    except ValueError:
        return jsonify({"error": "eval_id must be numeric"}), 400

    # Support single `crop` or comma-separated `crops`; `crop` takes precedence
    if crop:
        crops = [crop]
    elif crops_param:
        crops = [c for c in crops_param.split(",") if c]
    else:
        crops = None
    organelles = (
        [o for o in organelles_param.split(",") if o] if organelles_param else None
    )

    try:
        buffers = generate_eval_images_buffers(
            eval_id,
            crops=crops,
            organelles=organelles,
            evaluations_df=df_evaluations,
            crop_to_dataset_map=crop_to_dataset,
        )

        if not buffers:
            return jsonify({"error": "No images could be generated"}), 404

        if len(buffers) == 1:
            crop_name, png_bytes = next(iter(buffers.items()))
            return send_file(
                io.BytesIO(png_bytes),
                mimetype="image/png",
                as_attachment=True,
                download_name=f"eval_{eval_id}_{crop_name}.png",
            )

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for crop_name, png_bytes in buffers.items():
                zf.writestr(f"{crop_name}.png", png_bytes)

            # Include Neuroglancer links for crops that have pre-computed state files
            ng_links = _collect_ng_links(eval_id, sorted(buffers.keys()))
            if ng_links:
                zf.writestr("neuroglancer_links.txt", "\n".join(ng_links) + "\n")

        zip_buf.seek(0)
        return send_file(
            zip_buf,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"eval_{eval_id}_images.zip",
        )

    except Exception as e:
        import traceback

        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route("/api/evaluation_info/<int:eval_id>")
def evaluation_info(eval_id):
    """
    Get detailed information about an evaluation.

    Args:
        eval_id: Evaluation ID

    Returns:
        JSON: Evaluation metadata
    """
    try:
        eval_row = df_evaluations[df_evaluations["evaluation_id"] == eval_id]

        if eval_row.empty:
            return jsonify({"error": f"Evaluation {eval_id} not found"}), 404

        info = eval_row.iloc[0].to_dict()

        # Convert numpy types to Python types for JSON serialization
        for key, value in info.items():
            if hasattr(value, "item"):
                info[key] = value.item()

        return jsonify(info)

    except Exception as e:
        return jsonify({"error": str(e)}), 500


def open_browser(url="http://localhost:5000"):
    """Open the web browser after a short delay."""
    import time

    time.sleep(1.5)  # Wait for server to start
    webbrowser.open(url)


if __name__ == "__main__":
    # Parse command line arguments
    parser = argparse.ArgumentParser(description="Cellmap Challenge Results Viewer")
    parser.add_argument(
        "--deduplicate",
        action="store_true",
        help="Conduct automatic deduplication of evaluations on startup",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=5000,
        help="Port to run the web server on (default: 5000)",
    )
    args = parser.parse_args()

    # Initialize data before starting server
    init_data(skip_dedup=not args.deduplicate)

    # Auto-adjust Flask port if the requested one is already in use
    import socket as _socket

    flask_port = args.port
    while True:
        with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as _s:
            try:
                _s.bind(("0.0.0.0", flask_port))
                break
            except OSError:
                flask_port += 1

    # Run Flask app
    print("\n" + "=" * 60)
    print("Starting Cellmap Challenge Results Viewer")
    print("=" * 60)
    print(f"Web interface: http://localhost:{flask_port}")
    print(f"Neuroglancer viewer: http://localhost:{get_neuroglancer_port()}")
    print("=" * 60 + "\n")

    # # Open browser in a separate thread
    # threading.Thread(target=open_browser, daemon=True).start()

    app.run(
        debug=True, host="0.0.0.0", port=flask_port, threaded=True, use_reloader=False
    )
