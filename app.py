"""
Flask web application for interactive visualization of cellmap challenge results.
"""

import argparse
import io
import os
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
