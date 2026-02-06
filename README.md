# Cellmap Challenge Results Viewer

Interactive web interface for exploring and visualizing segmentation challenge evaluation results.

## Features

- **Interactive Histograms**: View score distributions filtered by metric, crop, and organelle
- **Drill-Down Exploration**: Click histogram bars to see which submissions fall in each score range
- **Neuroglancer Integration**: Visualize predictions vs ground truth in 3D with side-by-side comparison
- **Real-Time Filtering**: Instantly update visualizations as you change filters
- **Comprehensive Metrics**: Support for all evaluation metrics including accuracy, Dice score, Hausdorff distance, IoU, and overall scores

## Quick Start

### Prerequisites

Access to the cellmap challenge data is required. Choose one of the two setup paths below.

---

### Option A: Using pixi (recommended)

[pixi](https://pixi.sh) handles the Python environment and all dependencies for you.

**1. Install pixi** (if you don't have it):

```bash
curl -fsSL https://pixi.sh/install.sh | sh
```

Then restart your shell or run `source ~/.bashrc` (or `~/.zshrc`).

**2. Run the app:**

```bash
pixi run start
```

That's it — pixi will create an isolated environment and install everything on first run.

---

### Option B: Classic pip

**1. Ensure you have Python 3.9+ installed.**

**2. Install dependencies:**

```bash
pip install -r requirements.txt
```

**3. Run the app:**

*Option 1: Using the start script (recommended)*
```bash
./start.sh
```

*Option 2: Direct Python command*
```bash
python app.py
```

The application will:
- Load all evaluation results (~197 evaluations, 82,740 result rows)
- Initialize the Neuroglancer server
- Start the web interface

**Initial startup takes 10-30 seconds** as it loads all data into memory.

Access the interface at: **http://localhost:5000**

Neuroglancer viewers will open at: **http://localhost:8080**

## Usage Guide

### 1. Filtering Results

Use the three dropdown menus to filter the histogram:

- **Metric**: Choose which metric to visualize (e.g., dice_score, accuracy, overall_score)
- **Crop**: Filter by specific test crop (or "All Crops" for aggregate view)
- **Organelle**: Filter by specific organelle (or "All Organelles" for aggregate view)
- **Exclude Missing**: Toggle to exclude/include missing values from the histogram

The histogram updates automatically when you change any filter.

### 2. Exploring Submissions

1. **View the histogram**: Shows the distribution of scores for the selected metric
2. **Click on a bar**: Opens a table showing all submissions in that score range
3. **Review submissions**: See evaluation ID, username, score, and other metadata
4. **Sort and compare**: Submissions are sorted by score (highest first)

### 3. Visualizing in Neuroglancer

To view a submission in Neuroglancer:

1. Ensure you have filtered by a specific **crop** and **organelle** (not "All")
2. Click on a histogram bar to see submissions
3. Click the **"View in Neuroglancer"** button for any submission
4. A new browser tab will open with:
   - **Left panel**: Ground truth segmentation
   - **Right panel**: Submitted prediction
5. Use Neuroglancer controls to navigate the 3D volume

**Note**: You must select a specific crop and organelle to view in Neuroglancer. The "All Crops" or "All Organelles" filters won't work for visualization.

## Architecture

### Backend (Python/Flask)
- **app.py**: Main Flask application with API endpoints
- **data_loader.py**: Loads and processes evaluation results
- **neuroglancer_utils.py**: Creates Neuroglancer viewers

### Frontend (HTML/JS)
- **templates/index.html**: Main page structure
- **static/js/main.js**: Interactive functionality with Plotly.js
- **static/css/style.css**: Custom styling

### Data Sources
- **Evaluation results**: `/path/to/results//eval_*.results`
- **Metadata**: `/path/to/metadata/evaluations.csv`
- **Zarr volumes**: `/path/to/zarr_volumes/*.zarr`

## API Endpoints

The application provides the following REST API endpoints:

### GET /api/filters
Returns available filter options (metrics, crops, organelles).

### GET /api/histogram_data
Computes histogram data for a metric with optional filters.

**Parameters**:
- `metric` (required): Metric name
- `crop` (optional): Crop filter
- `organelle` (optional): Organelle filter
- `bins` (optional): Number of bins (default: 20)
- `exclude_missing` (optional): Exclude missing values (default: true)

**Returns**: `{bins: [...], counts: [...], bin_edges: [...], bin_width: float}`

### GET /api/bin_submissions
Returns submissions with scores in a specific range.

**Parameters**:
- `metric` (required): Metric name
- `bin_min` (required): Minimum score
- `bin_max` (required): Maximum score
- `crop` (optional): Crop filter
- `organelle` (optional): Organelle filter

**Returns**: Array of submission objects

### GET /api/neuroglancer_url
Generates a Neuroglancer viewer URL for a submission.

**Parameters**:
- `eval_id` (required): Evaluation ID
- `crop` (required): Crop name
- `organelle` (required): Organelle name

**Returns**: `{url: "http://localhost:8080/#!{token}"}`

### GET /api/evaluation_info/<eval_id>
Returns detailed metadata for a specific evaluation.

## Available Metrics

### Overall Metrics
- `overall_score`: Combined instance and semantic score
- `overall_instance_score`: Average instance segmentation score
- `overall_semantic_score`: Average semantic segmentation score

### Instance Segmentation Metrics
- `accuracy`: Classification accuracy
- `hausdorff_distance`: Hausdorff distance between instances
- `normalized_hausdorff_distance`: Normalized Hausdorff distance
- `combined_score`: Combined instance metric

### Semantic Segmentation Metrics
- `iou`: Intersection over Union
- `dice_score`: Dice coefficient

## Troubleshooting

### Port Already in Use
If ports 5000 or 8080 are already in use:
1. Stop other applications using these ports
2. Or modify the ports in `app.py`:
   - Change `app.run(port=5000)` to a different port
   - Change `initialize_neuroglancer_server(port=8080)` to a different port

### Data Not Loading
Ensure the data paths are correct:
- `/path/to/results/` contains eval_*.results files
- `/path/to/metadata/evaluations.csv` exists
- You have read permissions for these directories

### Neuroglancer Viewer Not Opening
1. Check that port 8080 is accessible
2. Ensure zarr arrays exist at the expected paths
3. Check browser console for error messages

## Performance Notes

- Initial data loading takes ~10-30 seconds (loads all 198 evaluations)
- Data is cached in memory for fast subsequent queries
- Histogram updates are nearly instant after initial load
- Neuroglancer viewer creation takes 2-5 seconds per submission

## Future Enhancements

Potential features for future versions:
- Export histogram data to CSV
- Statistical summaries (mean, median, standard deviation)
- Leaderboard view with sortable columns
- Compare multiple submissions side-by-side
- Filter by username or submission date
- Dark mode toggle
- Persistent viewer sessions

## Support

For issues or questions, contact the CellMap team or open an issue in the project repository.

## License

Internal tool for CellMap Segmentation Challenge evaluation.
