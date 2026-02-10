"""
Deduplicate evaluations CSV by keeping only the latest version
of each set of identical scores with the same username.
"""

import json
import pandas as pd
from pathlib import Path

config = json.load(open(".config.json", "r"))


def get_overall_scores(results_file: Path) -> tuple | None:
    """
    Get the overall scores from a results file.
    Returns a tuple of (overall_score, overall_instance_score, overall_semantic_score)
    which can be used as a key for deduplication.
    """
    if not results_file.exists():
        return None

    try:
        with open(results_file) as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None

    overall = data.get("overall_score")
    instance = data.get("overall_instance_score")
    semantic = data.get("overall_semantic_score")

    # Return None if no scores found
    if overall is None and instance is None and semantic is None:
        return None

    # Round to avoid floating point comparison issues
    def round_score(s):
        return round(s, 10) if s is not None else None

    return (round_score(overall), round_score(instance), round_score(semantic))


def deduplicate_evaluations(
    evaluations_csv: str, results_dir: str, output_csv: None | str
) -> tuple[pd.DataFrame, dict]:
    """
    Deduplicate evaluations by keeping only the latest version
    of each unique (username, scores) combination.

    Args:
        evaluations_csv: Path to input evaluations.csv
        results_dir: Directory containing eval_*.results files
        output_csv: Path to output deduplicated CSV. If None, won't save to file, but will still return the deduplicated DataFrame.

    Returns:
        Tuple of (deduplicated DataFrame, stats dict)
    """
    # Load evaluations
    df = pd.read_csv(evaluations_csv)
    df.columns = [col.replace("\ufeff", "") for col in df.columns]

    original_count = len(df)
    print(f"Loaded {original_count} evaluations")

    # Get overall scores for each evaluation
    print("Loading overall scores...")
    scores_list = []
    for eval_id in df["evaluation_id"]:
        results_file = Path(results_dir) / f"eval_{eval_id}.results"
        scores = get_overall_scores(results_file)
        scores_list.append(scores)

    df["_scores_key"] = scores_list

    # Count evaluations with valid results files
    has_results = df["_scores_key"].notna().sum()
    print(f"  {has_results} evaluations have valid results files")

    # For evaluations without results files, keep all of them
    # (they can't be compared for deduplication)
    df_no_results = df[df["_scores_key"].isna()].copy()
    df_with_results = df[df["_scores_key"].notna()].copy()

    # Parse dates for sorting
    # Try multiple date formats
    def parse_date(s):
        if pd.isna(s):
            return pd.NaT
        for fmt in ["%m/%d/%y %I:%M %p", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %I:%M %p"]:
            try:
                return pd.to_datetime(s, format=fmt)
            except ValueError:
                continue
        return pd.to_datetime(s, errors="coerce")

    df_with_results["_parsed_date"] = df_with_results["created_at"].apply(parse_date)

    # Group by username and scores_key, keep the latest (highest eval_id as tiebreaker)
    print("Deduplicating by (username, overall scores)...")

    # Convert tuple to string for groupby compatibility
    df_with_results["_scores_str"] = df_with_results["_scores_key"].apply(str)

    # Sort by date (descending) and eval_id (descending) to get latest first
    df_with_results = df_with_results.sort_values(
        ["_parsed_date", "evaluation_id"], ascending=[False, False]
    )

    # Keep first occurrence for each (username, scores) group
    df_deduped = df_with_results.drop_duplicates(
        subset=["username", "_scores_str"], keep="first"
    )

    # Combine with evaluations that had no results
    df_final = pd.concat([df_deduped, df_no_results], ignore_index=True)

    # Sort by evaluation_id descending (most recent first)
    df_final = df_final.sort_values("evaluation_id", ascending=False)

    # Remove helper columns
    df_final = df_final.drop(
        columns=["_scores_key", "_scores_str", "_parsed_date"], errors="ignore"
    )

    # Stats
    removed_count = original_count - len(df_final)
    duplicates_removed = len(df_with_results) - len(df_deduped)

    stats = {
        "original_count": original_count,
        "final_count": len(df_final),
        "removed_count": removed_count,
        "with_results": has_results,
        "without_results": len(df_no_results),
        "duplicates_removed": duplicates_removed,
    }

    print(f"Removed {removed_count} duplicate evaluations")

    # Save deduplicated CSV
    if output_csv is not None:
        df_final.to_csv(output_csv, index=False)
        print(f"\nSaved {len(df_final)} evaluations to {output_csv}")
        return df_final, stats
    else:
        return df_final, stats


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Deduplicate evaluations CSV")
    parser.add_argument(
        "--input",
        "-i",
        default=config["EVALUATIONS_CSV"],
        help="Input evaluations CSV",
    )
    parser.add_argument(
        "--results-dir",
        "-r",
        default=config["RESULTS_DIR"],
        help="Directory containing eval_*.results files",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=config["EVALUATIONS_CSV"].replace(".csv", "_deduplicated.csv"),
        help="Output deduplicated CSV",
    )

    args = parser.parse_args()

    _, stats = deduplicate_evaluations(args.input, args.results_dir, args.output)

    print("\nStats:")
    for k, v in stats.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
