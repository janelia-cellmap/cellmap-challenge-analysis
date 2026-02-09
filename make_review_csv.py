from deduplicate_evaluations import deduplicate_evaluations
from data_loader import load_crop_manifest, load_eval_results
from neuroglancer_utils import create_viewer_url

import json
import csv
import neuroglancer
from upath import UPath
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor, as_completed

CSV_HEADERS = ["Username", "Eval ID", "Crop #", "NG Link", "Not garbage"]

config = json.load(open(".config.json", "r"))
EVALUATIONS_CSV = config["EVALUATIONS_CSV"]
GT_DATA_PATH = config["GT_DATA_PATH"]

OUTPUT_CSV = "review_sheet.csv"

from contextlib import contextmanager
import io, sys


@contextmanager
def silence():
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout = sys.stderr = io.StringIO()
        yield
    finally:
        sys.stdout, sys.stderr = old_out, old_err


def get_args():
    # Get the list of non-redundant submissions
    df_deduped, _ = deduplicate_evaluations(
        evaluations_csv=EVALUATIONS_CSV,
        results_dir=config["RESULTS_DIR"],
        output_csv=None,  # Don't save the deduplicated CSV, just return the DataFrame
    )
    # Load the crop manifest to get the crop IDs / dataset mapping for constructing the NG links
    crop_manifest = load_crop_manifest()

    # Now make a list of tuples of (username, eval_id, crop_id) for all evals and crops
    eval_crop_list = []
    for eval_id in df_deduped["evaluation_id"].unique():
        username = df_deduped[df_deduped["evaluation_id"] == eval_id][
            "username"
        ].values[0]
        for crop_id in crop_manifest.keys():
            eval_crop_list.append((username, eval_id, crop_id))
    return eval_crop_list, df_deduped, crop_manifest


def make_parallel(n_workers=8):
    # Get args
    df_evals, _ = load_eval_results(results_dir=config["RESULTS_DIR"])
    eval_crop_list, df_deduped, crop_manifest = get_args()

    def get_row(username, eval_id, crop_id):
        try:
            with silence():  # Suppress output from viewer creation
                viewer = create_viewer_url(
                    eval_id=eval_id,
                    crop=f"crop{crop_id}",
                    organelle=None,  # Show all organelles in the viewer
                    gt_data_path=GT_DATA_PATH,
                    evaluations_df=df_deduped,
                    results_df=df_evals,
                    crop_to_dataset=crop_manifest,
                    return_viewer=True,
                )
            ng_link = neuroglancer.to_url(viewer.state)
            return [username, eval_id, crop_id, ng_link, ""]
        except Exception as e:
            print(f"Error generating row for eval {eval_id}, crop {crop_id}: {e}")
            return None

    output_rows = []
    with ThreadPoolExecutor(max_workers=n_workers) as executor:
        future_to_args = {
            executor.submit(get_row, username, eval_id, crop_id): (
                username,
                eval_id,
                crop_id,
            )
            for username, eval_id, crop_id in eval_crop_list
        }
        for future in tqdm(
            as_completed(future_to_args),
            total=len(future_to_args),
            desc="Generating review CSV",
        ):
            row = future.result()
            if row:
                output_rows.append(row)

    # Write the output rows to the CSV file
    with open(OUTPUT_CSV, "w", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(CSV_HEADERS)
        for row in output_rows:
            writer.writerow(row)


def main():
    # Create a new CSV file and write the headers
    # Then iterate through the non-redundant submissions and write the relevant data to the CSV file

    # Get evals and
    df_evals, _ = load_eval_results(results_dir=config["RESULTS_DIR"])

    # Load the crop manifest to get the crop IDs / dataset mapping for constructing the NG links
    crop_manifest = load_crop_manifest()

    # Get the list of non-redundant submissions
    df_deduped, _ = deduplicate_evaluations(
        evaluations_csv=EVALUATIONS_CSV,
        results_dir=config["RESULTS_DIR"],
        output_csv=None,  # Don't save the deduplicated CSV, just return the DataFrame
    )

    # Now iterate through the deduplicated DataFrame and write the relevant data to the CSV file
    output_rows = []
    for _, row in tqdm(
        df_deduped.iterrows(),
        total=len(df_deduped),
        leave=True,
        desc="Generating review CSV",
    ):
        username = row["username"]
        eval_id = row["evaluation_id"]
        data_path = UPath(row["data_path"]).with_suffix(".zarr")

        # Iterate over crops and find existing organelles for this submission
        for crop_id, dataset_name in tqdm(
            crop_manifest.items(), desc=f"Processing eval {eval_id}", leave=False
        ):
            # Check if the segmentation for this crop exists in the submission
            segmentation_path = f"{data_path}/crop{crop_id}/"
            if not UPath(segmentation_path).exists():
                continue  # Skip this crop if segmentation doesn't exist
            label_dirs = UPath(segmentation_path).glob(
                "*/"
            )  # Look for organelle label directories
            if not any(label_dirs):
                continue  # Skip if no organelle labels found for this crop

            with silence():  # Suppress output from viewer creation
                viewer = create_viewer_url(
                    eval_id=eval_id,
                    crop=f"crop{crop_id}",
                    organelle=None,  # Show all organelles in the viewer
                    gt_data_path=GT_DATA_PATH,
                    evaluations_df=df_deduped,
                    results_df=df_evals,
                    crop_to_dataset=crop_manifest,
                    return_viewer=True,
                )
            ng_link = neuroglancer.to_url(viewer.state)
            output_rows.append([username, eval_id, crop_id, ng_link, ""])

    # Write the output rows to the CSV file
    with open(OUTPUT_CSV, "w", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(CSV_HEADERS)
        for row in output_rows:
            writer.writerow(row)


if __name__ == "__main__":
    main()
    # make_parallel(n_workers=16)
