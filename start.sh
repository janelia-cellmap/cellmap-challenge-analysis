#!/bin/bash

# Start script for Cellmap Challenge Results Viewer

echo "======================================================================"
echo "Starting Cellmap Challenge Results Viewer"
echo "======================================================================"
echo ""
echo "Web Interface: http://localhost:5000"
echo "Neuroglancer: http://localhost:8080"
echo ""
echo "Loading data... (this may take 10-30 seconds)"
echo ""
echo "Press Ctrl+C to stop the server"
echo "======================================================================"
echo ""

python app.py --deduplicate
