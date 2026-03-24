# %%
# Imports and data preparation
import matplotlib.pyplot as plt
from cellmap_segmentation_challenge.utils.eval_utils import *
from cellmap_segmentation_challenge.utils.eval_utils.scoring import *
from cellmap_segmentation_challenge.utils.eval_utils.scoring import (
    _compute_binary_metrics,
    _compute_hausdorff_scores,
)
from cellmap_segmentation_challenge.utils.eval_utils.instance_matching import (
    _check_instance_ratio,
    _compute_instance_overlaps,
)

from cellmap_challenge_analysis.config import load_config

# Turn on debug logging
import logging

logging.basicConfig(level=logging.DEBUG)

local_config = load_config()

label_name = "mito"
crop_name = "crop981"
pred_label_path = (
    f"{local_config['RESULTS_DIR']}/cbs1w07y.zarr/{crop_name}/{label_name}/"
)
crop = TEST_CROPS_DICT[int(crop_name.removeprefix("crop")), label_name]
voxel_size = crop.voxel_size
pred_label = match_crop_space(
    pred_label_path,
    label_name,
    crop.voxel_size,
    crop.shape,
    crop.translation,
)

# Are there any NaN values in the predicted label after loading?
if np.isnan(pred_label).any():
    "Predicted label contains NaN values after matching crop space, which is not expected."
else:
    "No NaN values found in predicted label after matching crop space. A warning would have been raised if there were any prior to matching crop space."

truth_path = UPath(local_config["GT_DATA_PATH"])
truth_label_path = (truth_path / crop_name / label_name).path
truth_label_ds = zarr.open(truth_label_path, mode="r")
truth_label = truth_label_ds[:]
hausdorff_distance_max = compute_max_distance(voxel_size, truth_label.shape)
pred_label, n_pred = cc3d.connected_components(pred_label, return_N=True)
eval_config = EvaluationConfig.from_env()

# Remap predicted labels to best match ground truth labels
mapping = match_instances(truth_label, pred_label, eval_config)
mapping[0] = 0  # background maps to background
pred_label = remap(pred_label, mapping, in_place=True, preserve_missing_labels=True)

# %%
# Accuracy from repo
binary_metrics = _compute_binary_metrics(truth_label, pred_label)
repo_accuracy = binary_metrics["binary_accuracy"]

# Accuracy sanity-check
sane_accuracy = ((truth_label > 0) == (pred_label > 0)).mean()

# How much is background vs foreground contributing to repo accuracy?
tp = ((truth_label > 0) & (pred_label > 0)).sum()
tn = ((truth_label == 0) & (pred_label == 0)).sum()
fp = ((truth_label == 0) & (pred_label > 0)).sum()
fn = ((truth_label > 0) & (pred_label == 0)).sum()
total = tp + tn + fp + fn

print(f"Repo calculated accuracy: {repo_accuracy:.2%}")
print(f"((truth_label > 0) == (pred_label > 0)).mean(): {sane_accuracy:.2%}")
print(f"Difference: {abs(repo_accuracy - sane_accuracy):.4%}")
print(f"Accuracy of empty prediction (all background): {(truth_label == 0).mean():.2%}")
print()
print(f"% GT labeled as background: {(truth_label == 0).mean():.2%}")
print(f"% Pred labeled as background: {(pred_label == 0).mean():.2%}")
print()
print(f"% GT labeled as foreground: {(truth_label > 0).mean():.2%}")
print(f"% Pred labeled as foreground: {(pred_label > 0).mean():.2%}")
print()
print(f"True Positives: {tp} ({tp/total:.2%})")
print(f"True Negatives: {tn} ({tn/total:.2%})")
print(f"False Positives: {fp} ({fp/total:.2%})")
print(f"False Negatives: {fn} ({fn/total:.2%})")
print("(voxel-based)")
# %%
# Visualize the differences
mid = truth_label.shape[0] // 2
plt.figure(figsize=(15, 5))
plt.subplot(1, 3, 1)
plt.title("Ground Truth")
plt.imshow(truth_label[mid], cmap="gray")
plt.subplot(1, 3, 2)
plt.title("Prediction")
plt.imshow(pred_label[mid], cmap="gray")
plt.subplot(1, 3, 3)
plt.title("Difference (Red = FP, Blue = FN)")
difference = np.zeros(truth_label.shape + (3,), dtype=np.uint8)
difference[(truth_label == 0) & (pred_label > 0)] = [
    255,
    0,
    0,
]  # False Positives in Red
difference[(truth_label > 0) & (pred_label == 0)] = [
    0,
    0,
    255,
]  # False Negatives in Blue
plt.imshow(difference[mid])
plt.show()

# %%
# Compute Hausdorff distances (this is expensive)
hausdorff_distances = _compute_hausdorff_scores(
    mapping, truth_label, pred_label, n_pred, voxel_size, hausdorff_distance_max
)

# %%
# Do the rest of the calculations and print the results
mean_accuracy = float((truth_label == pred_label).mean())
hausdorff_dist = float(np.mean(hausdorff_distances))
normalized_hausdorff_dist = float(
    np.mean([normalize_distance(hd, voxel_size) for hd in hausdorff_distances])
)
combined_score = (mean_accuracy * normalized_hausdorff_dist) ** 0.5
print(f"Mean Accuracy: {mean_accuracy:.4f}")
print(f"Hausdorff Distance: {hausdorff_dist:.4f}")
print(f"Normalized Hausdorff Distance: {normalized_hausdorff_dist:.4f}")
print(
    f"Normalized Hausdorff Distance for max distance: {normalize_distance(hausdorff_distance_max, voxel_size):.4f}"
)
print(f"Combined Score: {combined_score:.4f}")
print(
    f"Combined Score for empty prediction: {((truth_label == 0).mean() * normalize_distance(hausdorff_distance_max, voxel_size))**0.5:.4f}"
)


# %%
# Compute PQ for reference (not currently used in the challenge scoring)
def match_instances_pq(
    gt: np.ndarray,
    pred: np.ndarray,
    max_edges: int = 5_000_000,
) -> tuple[int, int, int, float]:
    """Greedy IoU-threshold matching for Panoptic Quality computation.

    Reuses ``_compute_instance_overlaps`` for the sparse IoU matrix, then
    filters to pairs with IoU > 0.5 and matches greedily in
    descending-IoU order.  Because IoU > 0.5 guarantees that each ground-truth
    and each predicted segment can be matched to at most one counterpart, the
    greedy result is provably optimal.

    Args:
        gt: Ground truth instance labels (0 = background).
        pred: Predicted instance labels (0 = background).
        max_edges: Maximum number of overlap edges forwarded to
            ``_compute_instance_overlaps`` before raising
            ``TooManyOverlapEdgesError``.

    Returns:
        Tuple ``(TP, FP, FN, sum_IoU)`` accumulated over this crop.

    Raises:
        TooManyOverlapEdgesError: If the overlap matrix would exceed
            ``max_edges`` entries.
    """
    g = np.ravel(gt)
    p = np.ravel(pred)
    nG = int(g.max()) if g.size and g.max() > 0 else 0
    nP = int(p.max()) if p.size and p.max() > 0 else 0

    if nG == 0 and nP == 0:
        return 0, 0, 0, 0.0
    if nG == 0:
        return 0, nP, 0, 0.0
    if nP == 0:
        return 0, 0, nG, 0.0
    _check_instance_ratio(nP, nG, EvaluationConfig.from_env())

    overlap_data = _compute_instance_overlaps(gt, pred, nG, nP, max_edges)

    keep = overlap_data.iou_vals > 0.5
    rows = overlap_data.rows[keep]  # 0-based GT indices
    cols = overlap_data.cols[keep]  # 0-based pred indices
    iou_vals = overlap_data.iou_vals[keep]

    order = np.argsort(-iou_vals)  # descending IoU
    matched_gt: set[int] = set()
    matched_pred: set[int] = set()
    tp = 0
    sum_iou = 0.0
    for idx in order:
        gi, pj = int(rows[idx]), int(cols[idx])
        if gi not in matched_gt and pj not in matched_pred:
            matched_gt.add(gi)
            matched_pred.add(pj)
            tp += 1
            sum_iou += float(iou_vals[idx])

    return tp, nP - tp, nG - tp, sum_iou


tp, fp, fn, sum_iou = match_instances_pq(truth_label, pred_label)
pq = tp / (tp + 0.5 * fp + 0.5 * fn) if (tp + 0.5 * fp + 0.5 * fn) > 0 else 0.0
gt_size_counts = np.bincount(truth_label.ravel())
pred_size_counts = np.bincount(pred_label.ravel())
print(f"Number of GT instances: {int(truth_label.max())}")
print(f"Number of Predicted instances: {int(pred_label.max())}")
print(f"Average GT instance size (voxels): {gt_size_counts[1:].mean():.2f}")
print(f"Average Predicted instance size (voxels): {pred_size_counts[1:].mean():.2f}")
print()
print(f"Panoptic Quality (PQ): {pq:.4f}")
print(f"Object-based --> TP: {tp}, FP: {fp}, FN: {fn}, sum_IoU: {sum_iou:.4f}")
print()

# What about an empty prediction?
tp_empty, fp_empty, fn_empty, sum_iou_empty = match_instances_pq(
    truth_label, np.zeros_like(pred_label)
)
pq_empty = (
    (tp_empty / (tp_empty + 0.5 * fp_empty + 0.5 * fn_empty))
    if (tp_empty + 0.5 * fp_empty + 0.5 * fn_empty) > 0
    else 0.0
)
print(f"Panoptic Quality (PQ) for empty prediction: {pq_empty:.4f}")
print(
    f"Object-based for empty prediction --> TP: {tp_empty}, FP: {fp_empty}, FN: {fn_empty}, sum_IoU: {sum_iou_empty:.4f}"
)

# %%
