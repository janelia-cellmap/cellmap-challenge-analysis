/**
 * Main JavaScript for Cellmap Challenge Results Viewer
 * Handles filter changes, histogram updates, and drill-down interactions
 */

// Global state
let currentFilters = {
    metric: 'overall_score',
    crop: '',
    organelle: '',
    excludeMissing: true
};

let currentHistogramData = null;
let currentSubmissions = [];
let currentSortColumn = 'score';
let currentSortDirection = 'desc';

/**
 * Initialize the application on page load
 */
document.addEventListener('DOMContentLoaded', async () => {
    console.log('Initializing application...');

    // Load filter options and populate dropdowns
    await loadFilters();

    // Set up event listeners
    setupEventListeners();

    // Load initial histogram
    await updateHistogram();

    console.log('Application initialized!');
});

/**
 * Load filter options from API and populate dropdowns
 */
async function loadFilters() {
    try {
        const response = await fetch('/api/filters');
        const filters = await response.json();

        console.log('Loaded filters:', filters);

        // Populate metric dropdown
        const metricSelect = document.getElementById('metric-select');
        metricSelect.innerHTML = '';
        filters.metrics.forEach(metric => {
            const option = document.createElement('option');
            option.value = metric;
            option.textContent = metric.replace(/_/g, ' ');
            metricSelect.appendChild(option);
        });

        // Set default metric
        if (filters.metrics.includes('overall_score')) {
            metricSelect.value = 'overall_score';
            currentFilters.metric = 'overall_score';
        } else {
            metricSelect.value = filters.metrics[0];
            currentFilters.metric = filters.metrics[0];
        }

        // Populate crop dropdown
        const cropSelect = document.getElementById('crop-select');
        cropSelect.innerHTML = '<option value="">All Crops</option>';
        filters.crops.forEach(crop => {
            const option = document.createElement('option');
            option.value = crop;
            option.textContent = crop;
            cropSelect.appendChild(option);
        });

        // Populate organelle dropdown
        const organelleSelect = document.getElementById('organelle-select');
        organelleSelect.innerHTML = '<option value="">All Organelles</option>';
        filters.organelles.forEach(organelle => {
            const option = document.createElement('option');
            option.value = organelle;
            option.textContent = organelle;
            organelleSelect.appendChild(option);
        });

    } catch (error) {
        console.error('Error loading filters:', error);
        alert('Failed to load filter options. Please refresh the page.');
    }
}

/**
 * Set up event listeners for filter controls
 */
function setupEventListeners() {
    // Metric selection
    document.getElementById('metric-select').addEventListener('change', async (e) => {
        currentFilters.metric = e.target.value;
        await updateHistogram();
    });

    // Crop selection
    document.getElementById('crop-select').addEventListener('change', async (e) => {
        currentFilters.crop = e.target.value;
        await updateHistogram();
    });

    // Organelle selection
    document.getElementById('organelle-select').addEventListener('change', async (e) => {
        currentFilters.organelle = e.target.value;
        await updateHistogram();
    });

    // Exclude missing checkbox
    document.getElementById('exclude-missing').addEventListener('change', async (e) => {
        currentFilters.excludeMissing = e.target.checked;
        await updateHistogram();
    });
}

/**
 * Update histogram based on current filters
 */
async function updateHistogram() {
    const histogramDiv = document.getElementById('histogram');

    // Show loading spinner
    histogramDiv.innerHTML = `
        <div class="d-flex justify-content-center align-items-center" style="height: 500px;">
            <div class="spinner-border text-primary" role="status">
                <span class="visually-hidden">Loading...</span>
            </div>
        </div>
    `;

    try {
        // Build query parameters
        const params = new URLSearchParams({
            metric: currentFilters.metric,
            crop: currentFilters.crop,
            organelle: currentFilters.organelle,
            exclude_missing: currentFilters.excludeMissing
        });

        const response = await fetch(`/api/histogram_data?${params}`);
        const data = await response.json();

        if (data.error) {
            throw new Error(data.error);
        }

        console.log('Histogram data:', data);

        // Store for later use
        currentHistogramData = data;

        // Create Plotly histogram
        const trace = {
            x: data.bins,
            y: data.counts,
            type: 'bar',
            marker: {
                color: data.bins,
                colorscale: 'Viridis',
                showscale: true,
                colorbar: {
                    title: currentFilters.metric.replace(/_/g, ' ')
                }
            },
            hovertemplate: '<b>Score:</b> %{x:.3f}<br><b>Count:</b> %{y}<extra></extra>'
        };

        const layout = {
            title: {
                text: `${currentFilters.metric.replace(/_/g, ' ')} Distribution`,
                font: { size: 20 }
            },
            xaxis: {
                title: currentFilters.metric.replace(/_/g, ' '),
                tickformat: '.2f'
            },
            yaxis: {
                title: 'Number of Submissions'
            },
            hovermode: 'closest',
            margin: { t: 60, b: 60, l: 60, r: 60 }
        };

        const config = {
            responsive: true,
            displayModeBar: true,
            displaylogo: false
        };

        // Clear loading spinner before plotting
        histogramDiv.innerHTML = '';

        Plotly.newPlot('histogram', [trace], layout, config);

        // Add click handler for bars
        histogramDiv.on('plotly_click', handleHistogramClick);

        // Update info text
        const totalCount = data.counts.reduce((a, b) => a + b, 0);
        document.getElementById('histogram-info').textContent =
            `Total submissions: ${totalCount} | Click on a bar to see submissions in that range`;

    } catch (error) {
        console.error('Error updating histogram:', error);
        histogramDiv.innerHTML = `
            <div class="alert alert-danger" role="alert">
                Error loading histogram: ${error.message}
            </div>
        `;
    }
}

/**
 * Handle click on histogram bar
 */
async function handleHistogramClick(data) {
    if (!data.points || data.points.length === 0) return;

    const point = data.points[0];
    const binCenter = point.x;

    // Find the bin index by matching the clicked center to our stored bin centers
    const binIndex = currentHistogramData.bins.findIndex(b => Math.abs(b - binCenter) < 1e-10);

    if (binIndex === -1) {
        console.error('Could not find matching bin for clicked point');
        return;
    }

    // Use the actual bin edges instead of reconstructing them
    const binMin = currentHistogramData.bin_edges[binIndex];
    const binMax = currentHistogramData.bin_edges[binIndex + 1];

    console.log(`Clicked bin ${binIndex}: [${binMin}, ${binMax}]`);

    // Fetch submissions in this bin
    await loadBinSubmissions(binMin, binMax);
}

/**
 * Sort submissions by a given column
 */
function sortSubmissions(column) {
    // Toggle direction if clicking the same column
    if (currentSortColumn === column) {
        currentSortDirection = currentSortDirection === 'asc' ? 'desc' : 'asc';
    } else {
        currentSortColumn = column;
        currentSortDirection = column === 'score' ? 'desc' : 'asc'; // Default desc for score, asc for others
    }

    // Sort the submissions
    currentSubmissions.sort((a, b) => {
        let aVal = a[column];
        let bVal = b[column];

        // Handle numeric vs string comparison
        if (typeof aVal === 'number' && typeof bVal === 'number') {
            return currentSortDirection === 'asc' ? aVal - bVal : bVal - aVal;
        } else {
            // String comparison
            aVal = String(aVal || '').toLowerCase();
            bVal = String(bVal || '').toLowerCase();
            if (currentSortDirection === 'asc') {
                return aVal < bVal ? -1 : aVal > bVal ? 1 : 0;
            } else {
                return bVal < aVal ? -1 : bVal > aVal ? 1 : 0;
            }
        }
    });

    // Re-render the table
    renderSubmissionsTable();
}

/**
 * Render the submissions table with current sort order
 */
function renderSubmissionsTable() {
    const tbody = document.getElementById('submissions-tbody');
    const thead = document.querySelector('#submissions-table thead tr');

    // Update sort indicators in header
    const columnMap = {
        'eval_id': 0,
        'username': 1,
        'submission_name': 2,
        'score': 3,
        'crop': 4,
        'organelle': 5,
        'status': 6,
        'created_at': 7
    };

    // Clear all sort indicators
    thead.querySelectorAll('th').forEach(th => {
        th.style.cursor = 'pointer';
        const existingArrow = th.querySelector('.sort-arrow');
        if (existingArrow) {
            existingArrow.remove();
        }
    });

    // Add sort indicator to current column
    const columnIndex = columnMap[currentSortColumn];
    if (columnIndex !== undefined) {
        const th = thead.querySelectorAll('th')[columnIndex];
        const arrow = document.createElement('span');
        arrow.className = 'sort-arrow';
        arrow.textContent = currentSortDirection === 'asc' ? ' ▲' : ' ▼';
        th.appendChild(arrow);
    }

    // Render table rows
    if (currentSubmissions.length === 0) {
        tbody.innerHTML = '<tr><td colspan="9" class="text-center">No submissions found in this range</td></tr>';
    } else {
        tbody.innerHTML = currentSubmissions.map(sub => `
            <tr>
                <td>
                    <a href="/leaderboard?eval_id=${sub.eval_id}" target="_blank" class="text-decoration-none fw-bold">
                        eval_${sub.eval_id}
                    </a>
                </td>
                <td>
                    <a href="/leaderboard?username=${encodeURIComponent(sub.username || 'Unknown')}" target="_blank" class="text-decoration-none">
                        ${sub.username || 'Unknown'}
                    </a>
                </td>
                <td>${sub.submission_name || 'N/A'}</td>
                <td><span class="badge bg-primary">${sub.score.toFixed(4)}</span></td>
                <td>${sub.crop || 'N/A'}</td>
                <td>${sub.organelle || 'N/A'}</td>
                <td>${sub.status || 'N/A'}</td>
                <td>${sub.created_at || 'N/A'}</td>
                <td>
                    <button class="btn btn-sm btn-success"
                            onclick="openNeuroglancer(${sub.eval_id}, '${sub.crop}', '${sub.organelle}')"
                            ${!sub.crop || !sub.organelle ? 'disabled' : ''}>
                        View in Neuroglancer
                    </button>
                </td>
            </tr>
        `).join('');
    }
}

/**
 * Load and display submissions in a bin
 */
async function loadBinSubmissions(binMin, binMax) {
    const drillDownDiv = document.getElementById('drill-down');
    const binInfo = document.getElementById('bin-info');
    const tbody = document.getElementById('submissions-tbody');

    // Show drill-down panel with loading state
    drillDownDiv.style.display = 'block';
    binInfo.textContent = `Loading submissions in range [${binMin.toFixed(3)}, ${binMax.toFixed(3)}]...`;
    tbody.innerHTML = '<tr><td colspan="9" class="text-center">Loading...</td></tr>';

    // Scroll to drill-down panel
    drillDownDiv.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

    try {
        // Build query parameters
        const params = new URLSearchParams({
            metric: currentFilters.metric,
            bin_min: binMin,
            bin_max: binMax,
            crop: currentFilters.crop,
            organelle: currentFilters.organelle
        });

        const response = await fetch(`/api/bin_submissions?${params}`);
        const submissions = await response.json();

        if (submissions.error) {
            throw new Error(submissions.error);
        }

        console.log(`Found ${submissions.length} submissions in bin`);

        // Store submissions globally and reset sort
        currentSubmissions = submissions;
        currentSortColumn = 'score';
        currentSortDirection = 'desc';

        // Update bin info
        binInfo.textContent = `Showing ${submissions.length} submission(s) with ${currentFilters.metric.replace(/_/g, ' ')} in range [${binMin.toFixed(3)}, ${binMax.toFixed(3)}]`;

        // Set up click handlers for table headers
        setupTableSorting();

        // Render table
        renderSubmissionsTable();

    } catch (error) {
        console.error('Error loading bin submissions:', error);
        binInfo.textContent = `Error: ${error.message}`;
        tbody.innerHTML = `<tr><td colspan="9" class="text-center text-danger">Failed to load submissions</td></tr>`;
    }
}

/**
 * Set up click handlers for table column headers
 */
function setupTableSorting() {
    const thead = document.querySelector('#submissions-table thead tr');
    const headers = thead.querySelectorAll('th');
    const columns = ['eval_id', 'username', 'submission_name', 'score', 'crop', 'organelle', 'status', 'created_at'];

    headers.forEach((th, index) => {
        if (index < columns.length) { // Don't add to "Actions" column
            th.style.cursor = 'pointer';
            th.onclick = () => sortSubmissions(columns[index]);
        }
    });
}

/**
 * Close the drill-down panel
 */
function closeDrillDown() {
    document.getElementById('drill-down').style.display = 'none';
}

/**
 * Open Neuroglancer viewer for a specific evaluation
 */
async function openNeuroglancer(evalId, crop, organelle) {
    // Check if we have specific crop and organelle
    const actualCrop = crop || currentFilters.crop;
    const actualOrganelle = organelle || currentFilters.organelle;

    if (!actualCrop || !actualOrganelle) {
        alert('Please select a specific crop and organelle to view in Neuroglancer.\n\n' +
              'You can filter by crop and organelle using the dropdowns above, or click on a specific submission row.');
        return;
    }

    // Show loading indicator
    const button = event.target;
    const originalText = button.textContent;
    button.textContent = 'Loading...';
    button.disabled = true;

    try {
        const params = new URLSearchParams({
            eval_id: evalId,
            crop: actualCrop,
            organelle: actualOrganelle
        });

        const response = await fetch(`/api/neuroglancer_url?${params}`);
        const data = await response.json();

        if (data.error) {
            throw new Error(data.error);
        }

        console.log('Opening Neuroglancer viewer:', data.url);

        // Open in new tab
        window.open(data.url, '_blank');

    } catch (error) {
        console.error('Error creating Neuroglancer viewer:', error);
        alert(`Failed to create Neuroglancer viewer: ${error.message}`);
    } finally {
        // Restore button state
        button.textContent = originalText;
        button.disabled = false;
    }
}
