"""
Flask web application for interactive visualization of cellmap challenge results.
"""

from flask import Flask, render_template, jsonify, request
from flask_cors import CORS
import webbrowser
import threading
import pandas as pd

# Import local modules
from data_loader import (
    load_eval_results,
    load_evaluations_csv,
    merge_data,
    get_filter_options,
    compute_histogram_data,
    get_submissions_in_bin,
)
from neuroglancer_utils import initialize_neuroglancer_server, create_viewer_url
from config import load_config

# Global data storage
df_results = None
df_aggregate = None
df_evaluations = None
filter_options = None

# Load configuration
config = load_config()
RESULTS_DIR = config["RESULTS_DIR"]
EVALUATIONS_CSV = config["EVALUATIONS_CSV"]
GT_DATA_PATH = config["GT_DATA_PATH"]

app = Flask(__name__)
CORS(app)  # Enable CORS for API requests


def init_data():
    """Load all data on startup."""
    global df_results, df_aggregate, df_evaluations, filter_options

    print("Loading evaluation results...")
    df_res, df_agg = load_eval_results(RESULTS_DIR)

    print(f"Loaded {len(df_res)} result rows and {len(df_agg)} aggregate rows")

    print("Loading evaluations metadata...")
    df_evals = load_evaluations_csv(EVALUATIONS_CSV)
    print(f"Loaded {len(df_evals)} evaluation records")

    print("Merging data...")
    df_results, df_aggregate = merge_data(df_res, df_agg, df_evals)
    df_evaluations = df_evals

    print("Computing filter options...")
    filter_options = get_filter_options(df_results, df_aggregate)
    print(f"Available metrics: {len(filter_options['metrics'])}")
    print(f"Available crops: {len(filter_options['crops'])}")
    print(f"Available organelles: {len(filter_options['organelles'])}")

    print("Initializing Neuroglancer server...")
    initialize_neuroglancer_server()

    print("Data initialization complete!")


@app.route("/")
def index():
    """Serve the main page."""
    return render_template("index.html")


@app.route("/leaderboard")
def leaderboard_page():
    """Serve the leaderboard page."""
    return render_template("leaderboard.html")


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

    Returns:
        JSON: {bins: [...], counts: [...], bin_edges: [...], bin_width: float}
    """
    metric = request.args.get("metric")
    crop = request.args.get("crop", "")
    organelle = request.args.get("organelle", "")
    bins = int(request.args.get("bins", 20))
    exclude_missing = request.args.get("exclude_missing", "true").lower() == "true"

    if not metric:
        return jsonify({"error": "Metric parameter required"}), 400

    # Determine which dataframe to use
    if metric in ["overall_score", "overall_instance_score", "overall_semantic_score"]:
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
        )
        return jsonify(hist_data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/bin_submissions")
def bin_submissions():
    """
    Get submissions in a specific histogram bin.

    Query params:
        - metric: Metric name (required)
        - bin_min: Minimum bin value (required)
        - bin_max: Maximum bin value (required)
        - crop: Crop filter (optional)
        - organelle: Organelle filter (optional)

    Returns:
        JSON: [{eval_id, username, score, submission_name, created_at}, ...]
    """
    metric = request.args.get("metric")
    bin_min = request.args.get("bin_min")
    bin_max = request.args.get("bin_max")
    crop = request.args.get("crop", "")
    organelle = request.args.get("organelle", "")

    if not metric or bin_min is None or bin_max is None:
        return (
            jsonify({"error": "metric, bin_min, and bin_max parameters required"}),
            400,
        )

    try:
        bin_min = float(bin_min)
        bin_max = float(bin_max)
    except ValueError:
        return jsonify({"error": "bin_min and bin_max must be numeric"}), 400

    # Determine which dataframe to use
    if metric in ["overall_score", "overall_instance_score", "overall_semantic_score"]:
        df = df_aggregate
        crop = None
        organelle = None
    else:
        df = df_results

    try:
        submissions = get_submissions_in_bin(
            df, metric, bin_min, bin_max, crop=crop, organelle=organelle
        )
        return jsonify(submissions)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/neuroglancer_url")
def neuroglancer_url():
    """
    Generate Neuroglancer viewer URL for a specific evaluation.

    Query params:
        - eval_id: Evaluation ID (required)
        - crop: Crop name (required)
        - organelle: Organelle name (optional, if not provided all organelles will be loaded)

    Returns:
        JSON: {url: "http://localhost:8080/#!{token}"} or {error: "..."}
    """
    eval_id = request.args.get("eval_id")
    crop = request.args.get("crop")
    organelle = request.args.get("organelle", "")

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

    try:
        url = create_viewer_url(
            eval_id,
            crop,
            organelle,
            gt_data_path=GT_DATA_PATH,
            evaluations_df=df_evaluations,
            results_df=df_results,
        )

        if url:
            return jsonify({"url": url})
        else:
            return jsonify({"error": "Failed to create Neuroglancer viewer"}), 500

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


@app.route("/api/leaderboard")
def leaderboard():
    """
    Get leaderboard data with optional filtering by eval_id or username.

    Query params:
        - eval_id: Filter by evaluation ID (optional)
        - username: Filter by username (optional)
        - metric: Metric to include in results (optional)

    Returns:
        JSON: List of submissions with scores across all crops/organelles
    """
    eval_id_param = request.args.get("eval_id")
    username_param = request.args.get("username")
    metric = request.args.get("metric", "")

    try:
        # Start with results dataframe
        filtered_df = df_results.copy()

        # Apply filters
        if eval_id_param:
            try:
                eval_id_int = int(eval_id_param)
                filtered_df = filtered_df[filtered_df["evaluation_id"] == eval_id_int]
            except ValueError:
                return jsonify({"error": "eval_id must be numeric"}), 400

        if username_param:
            filtered_df = filtered_df[filtered_df["username"] == username_param]

        if filtered_df.empty:
            return jsonify([])

        # Convert to list of records for JSON serialization
        records = []
        for _, row in filtered_df.iterrows():
            record = {
                "eval_id": int(row["evaluation_id"]) if "evaluation_id" in row else None,
                "username": str(row["username"]) if "username" in row else "Unknown",
                "submission_name": str(row["submission_name"]) if "submission_name" in row else "N/A",
                "crop": str(row["crop"]) if "crop" in row else "N/A",
                "organelle": str(row["organelle"]) if "organelle" in row else "N/A",
                "status": str(row["status"]) if "status" in row else "N/A",
                "created_at": str(row["created_at"]) if "created_at" in row else "N/A",
            }

            # Add the requested metric or a default set of metrics
            if metric and metric in row:
                record["score"] = float(row[metric]) if not pd.isna(row[metric]) else None
                record["metric_name"] = metric
            else:
                # Include multiple common metrics
                for m in ["clDice", "clDiceMultiple", "VOCMultiple", "VOC"]:
                    if m in row and not pd.isna(row[m]):
                        record[m] = float(row[m])

            records.append(record)

        return jsonify(records)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


def open_browser(url="http://localhost:5000"):
    """Open the web browser after a short delay."""
    import time

    time.sleep(1.5)  # Wait for server to start
    webbrowser.open(url)


if __name__ == "__main__":
    # Initialize data before starting server
    init_data()

    # Run Flask app
    print("\n" + "=" * 60)
    print("Starting Cellmap Challenge Results Viewer")
    print("=" * 60)
    print(f"Web interface: http://localhost:5000")
    print(f"Neuroglancer viewer: http://localhost:8080")
    print("=" * 60 + "\n")

    # # Open browser in a separate thread
    # threading.Thread(target=open_browser, daemon=True).start()

    app.run(debug=True, host="0.0.0.0", port=5000, threaded=True, use_reloader=False)
