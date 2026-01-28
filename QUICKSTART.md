# Quick Start Guide

## Get Started in 3 Steps

### 1. Install Dependencies
```bash
cd /nrs/cellmap/rhoadesj/cellmap-challenge-analysis
pip install -r requirements.txt
```

### 2. Start the Application
```bash
./start.sh
```

Wait 10-30 seconds for data to load...

### 3. Open Your Browser
Navigate to: **http://localhost:5000**

## First Steps

1. **View the default histogram** showing overall_score distribution
2. **Try filtering**: Select a metric (e.g., "dice_score"), crop (e.g., "crop982"), and organelle (e.g., "mito")
3. **Click a histogram bar** to see which submissions scored in that range
4. **Click "View in Neuroglancer"** to visualize predictions vs ground truth

## Tips

- For Neuroglancer visualization, you **must** select a specific crop and organelle (not "All")
- Histogram updates automatically when you change filters
- Submissions in each bin are sorted by score (highest first)
- Initial load takes 10-30 seconds, but subsequent operations are instant

## Data Loaded

- **197 evaluations** from `/nrs/cellmap/cellmap-challenge/evals_Dec2025/`
- **82,740 individual results** across 16 crops and 48 organelles
- **12 metrics** available for visualization
- Metadata from `evaluations.csv`

## Troubleshooting

**Port in use?**
- Stop other applications using ports 5000 or 8080
- Or modify ports in `app.py`

**Data not loading?**
- Verify paths exist: `/nrs/cellmap/cellmap-challenge/evals_Dec2025/`
- Check file permissions

**Neuroglancer not working?**
- Ensure you've selected a specific crop AND organelle
- Check browser console for errors
- Verify zarr arrays exist

## Need Help?

See the full README.md for:
- Detailed usage instructions
- API documentation
- Architecture details
- Future enhancements
