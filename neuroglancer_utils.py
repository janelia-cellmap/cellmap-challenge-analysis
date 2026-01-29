"""
Neuroglancer integration utilities for viewing predictions vs ground truth.
"""

import os
import re
import neuroglancer
import zarr
from upath import UPath
import pandas as pd

EM_S3_URL_TEMPLATE = (
    "s3://janelia-cosem-datasets/{dataset_name}/"
    "{dataset_name}.zarr/recon-1/em/fibsem-uint8"
)

# Global Neuroglancer server instance
_neuroglancer_server = None


def get_zarr_path(
    results_path,
    evaluation_id=None,  # None means GT
    crop=None,
    label=None,
    db_csv_filename: str = "evaluations.csv",
) -> str:
    """
    evaluations.csv should have columns: evaluation_id, username, submission_id, submission_name, data_path, results_file_path, status, created_at, last_updated, last_log_line
    """
    if evaluation_id is not None:
        db_csv_path = UPath(results_path).parent / db_csv_filename
        db = pd.read_csv(db_csv_path.path)

        row = db[db["evaluation_id"] == evaluation_id]
        zarr_path = UPath(row["data_path"].values[0]).with_suffix(".zarr")
    else:
        zarr_path = UPath(results_path).with_suffix(".zarr")

    return os.path.join(
        *[x for x in (zarr_path.as_posix(), crop, label) if x is not None]
    )


def initialize_neuroglancer_server(bind_address="127.0.0.1", port=8080):
    """
    Initialize the shared Neuroglancer server.

    Args:
        bind_address: IP address to bind to
        port: Port number for the server

    Returns:
        Neuroglancer server instance
    """
    global _neuroglancer_server

    if _neuroglancer_server is None:
        neuroglancer.set_server_bind_address(bind_address, bind_port=port)
        # Create a viewer to force the HTTP server to start immediately.
        # Without this, the server only starts on the first Viewer() call
        # inside create_viewer_url(), causing a race condition where the URL
        # is opened before the server is ready to accept connections.
        _viewer = neuroglancer.Viewer()
        _neuroglancer_server = True
        print(f"Neuroglancer server initialized on {bind_address}:{port}")

    return _neuroglancer_server


def load_zarr_array(zarr_path):
    """
    Load a zarr array from the given path.

    Args:
        zarr_path: Path to zarr array

    Returns:
        tuple: (array, voxel_size, offset) or (None, None, None) if not found
    """
    try:
        # Open the zarr array
        arr = zarr.open(zarr_path, mode="r")

        # Get voxel size (try different attribute names)
        voxel_size = None
        for attr_name in ["voxel_size", "resolution", "scale"]:
            if attr_name in arr.attrs:
                voxel_size = arr.attrs[attr_name]
                break

        if voxel_size is None:
            voxel_size = [1, 1, 1]  # Default
        else:
            # Ensure it's a list
            voxel_size = list(voxel_size)

        # Get offset/translation
        offset = None
        for attr_name in ["offset", "translation"]:
            if attr_name in arr.attrs:
                offset = arr.attrs[attr_name]
                break

        if offset is None:
            offset = [0, 0, 0]  # Default
        else:
            offset = list(offset)

        # Convert offset to voxel units
        offset = [int(o / v) for o, v in zip(offset, voxel_size)]

        return arr, voxel_size, offset

    except Exception as e:
        print(f"Error loading zarr array from {zarr_path}: {e}")
        return None, None, None


def get_dataset_for_crop(crop, crop_to_dataset):
    """
    Look up the dataset name for a given crop.

    Args:
        crop: Crop name (e.g., 'crop982')
        crop_to_dataset: Dict mapping crop number strings to dataset names

    Returns:
        str: Dataset name (e.g., 'jrc_mus-nacc-1') or None if not found
    """
    # Strip 'crop' prefix to get the number
    crop_num = re.sub(r"^crop", "", crop)
    return crop_to_dataset.get(crop_num)


def get_available_organelles(eval_id, crop, results_df=None):
    """
    Get list of available organelles for a given evaluation and crop.

    Args:
        eval_id: Evaluation ID
        crop: Crop name
        results_df: DataFrame with evaluation results (optional, will try to discover from files if not provided)

    Returns:
        list: List of organelle names
    """
    if results_df is not None:
        # Filter by eval_id and crop
        filtered = results_df[
            (results_df["evaluation_id"] == eval_id) & (results_df["crop"] == crop)
        ]
        organelles = filtered["organelle"].unique().tolist()
        return sorted(organelles)

    # Fallback: try to discover from filesystem
    # This would require scanning the zarr files, which we'll skip for now
    return []


def create_viewer_url(
    eval_id,
    crop,
    organelle,
    gt_data_path,
    evaluations_df=None,
    results_df=None,
    crop_to_dataset=None,
):
    """
    Create a Neuroglancer viewer URL with raw EM, GT, and prediction layers.

    Args:
        eval_id: Evaluation ID
        crop: Crop name (e.g., 'crop982')
        organelle: Organelle name (e.g., 'mito', 'ld', 'nuc'), or None/empty to load all organelles
        gt_data_path: Base path to ground truth data
        evaluations_df: DataFrame with evaluation metadata (to get data_path)
        results_df: DataFrame with evaluation results (to get available organelles)
        crop_to_dataset: Dict mapping crop number strings to dataset names (for EM data)

    Returns:
        str: Neuroglancer viewer URL or None if error
    """
    try:
        # If organelle is None or empty, load all available organelles
        if not organelle or organelle == "":
            if results_df is not None:
                organelles = get_available_organelles(eval_id, crop, results_df)
                if not organelles:
                    print(f"No organelles found for eval_id={eval_id}, crop={crop}")
                    return None
                print(f"Loading all available organelles: {organelles}")
            else:
                print("Cannot load all organelles without results_df")
                return None
        else:
            organelles = [organelle]

        # Get prediction data path
        if evaluations_df is not None:
            eval_row = evaluations_df[evaluations_df["evaluation_id"] == eval_id]
            if not eval_row.empty:
                data_path = eval_row.iloc[0]["data_path"]
                results_path = data_path
            else:
                print(f"Evaluation {eval_id} not found in metadata")
                return None
        else:
            results_path = None

        # Create viewer (this creates a new viewer with fresh state, resetting field of view)
        viewer = neuroglancer.Viewer()

        # Track dimensions and position info from first organelle
        first_dimensions = None
        first_offset = None
        first_voxel_size = None
        first_shape = None

        with viewer.txn() as s:
            # --- Load raw EM data from S3 ---
            em_loaded = False
            if crop_to_dataset:
                dataset_name = get_dataset_for_crop(crop, crop_to_dataset)
                if dataset_name:
                    em_s3_path = EM_S3_URL_TEMPLATE.format(dataset_name=dataset_name)
                    print(f"Loading raw EM from: {em_s3_path}")

                    try:
                        s.layers["em"] = neuroglancer.ImageLayer(
                            source=em_s3_path,
                        )
                        em_loaded = True
                        print(f"Added EM layer from S3 path: {em_s3_path}")
                    except Exception as e:
                        print(f"Could not load EM data from {em_s3_path}")

                else:
                    print(
                        f"No dataset mapping found for crop '{crop}', "
                        f"skipping EM layer"
                    )

            # --- Load GT and prediction segmentation layers ---
            for org in organelles:
                # Get zarr paths
                gt_path = get_zarr_path(
                    results_path=gt_data_path,
                    evaluation_id=None,
                    crop=crop,
                    label=org,
                    db_csv_filename="evaluations.csv",
                )

                pred_path = get_zarr_path(
                    results_path=results_path,
                    evaluation_id=eval_id,
                    crop=crop,
                    label=org,
                    db_csv_filename="evaluations.csv",
                )

                print(f"GT path ({org}): {gt_path}")
                print(f"Prediction path ({org}): {pred_path}")

                # Load arrays
                gt_array, gt_voxel_size, gt_offset = load_zarr_array(gt_path)
                pred_array, pred_voxel_size, pred_offset = load_zarr_array(pred_path)

                if gt_array is None:
                    print(f"Could not load GT array for {org} from {gt_path}, skipping")
                    continue

                if pred_array is None:
                    print(
                        f"Could not load prediction array for {org} from {pred_path}, skipping"
                    )
                    continue

                # Set dimensions from first successful organelle load
                if first_dimensions is None:
                    first_dimensions = neuroglancer.CoordinateSpace(
                        names=["z", "y", "x"],
                        units=["nm", "nm", "nm"],
                        scales=gt_voxel_size,
                    )
                    first_offset = gt_offset
                    first_voxel_size = gt_voxel_size
                    first_shape = tuple(gt_array.shape)
                    s.dimensions = first_dimensions

                # Add GT layer for this organelle as segmentation layer
                gt_layer = neuroglancer.SegmentationLayer(
                    source=neuroglancer.LocalVolume(
                        data=gt_array,
                        voxel_offset=gt_offset,
                        dimensions=first_dimensions,
                    ),
                )
                s.layers[f"gt_{org}"] = gt_layer

                # Add prediction layer for this organelle as segmentation layer
                pred_layer = neuroglancer.SegmentationLayer(
                    source=neuroglancer.LocalVolume(
                        data=pred_array,
                        voxel_offset=pred_offset,
                        dimensions=first_dimensions,
                    ),
                )
                s.layers[f"pred_{org}"] = pred_layer

            if (
                first_dimensions is None
                or first_offset is None
                or first_shape is None
                or first_voxel_size is None
            ):
                print("No valid organelle data could be loaded")
                return None

            # Set layout: show all layers in the same pane
            all_layers = []
            if em_loaded:
                all_layers.append("em")
            for org in organelles:
                all_layers.extend([f"gt_{org}", f"pred_{org}"])
            s.layout = neuroglancer.row_layout(
                [neuroglancer.LayerGroupViewer(layers=all_layers)]
            )

            # Set initial position to center of volume (this resets field of view for each crop)
            center_position = [
                first_offset[i] + (first_shape[i] * first_voxel_size[i]) / 2
                for i in range(3)
            ]
            s.position = center_position

            # Set a reasonable cross-section scale based on the volume size
            # This ensures the field of view shows a reasonable portion of the crop
            max_dimension = max(first_shape[i] * first_voxel_size[i] for i in range(3))
            s.crossSectionScale = max_dimension / 1000  # Adjust this factor as needed

        url = viewer.get_viewer_url()
        print(f"Created viewer URL: {url}")

        return url

    except Exception as e:
        print(f"Error creating Neuroglancer viewer: {e}")
        import traceback

        traceback.print_exc()
        return None
