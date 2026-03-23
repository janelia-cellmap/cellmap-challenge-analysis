/**
 * Main JavaScript for Cellmap Challenge Results Viewer
 * Handles filter changes, histogram updates, and drill-down interactions
 */

// Overall metrics that don't have per-crop/organelle data (populated from /api/filters)
let OVERALL_METRICS = ['overall_score', 'overall_instance_score', 'overall_semantic_score'];

// Global state
let currentFilters = {
    metric: 'overall_score',
    crop: '',
    organelle: '',
    excludeMissing: true,
    evalId: null,
    username: null,
    dateFrom: null,
    dateTo: null
};

let currentHistogramData = null;
let currentSubmissions = [];
let currentSortColumn = 'score';
let currentSortDirection = 'desc';
let currentBinRange = null;  // {min, max} or null for all submissions
let renderedCount = 0;  // For infinite scroll
const BATCH_SIZE = 50;  // Number of items to render per batch
let isLoadingMore = false;  // Prevent multiple concurrent loads
let barClickHandled = false;  // Flag to distinguish bar clicks from background clicks

/**
 * Initialize the application on page load
 */
document.addEventListener('DOMContentLoaded', async () => {
    console.log('Initializing application...');

    // Load filter options and populate dropdowns
    await loadFilters();

    // Restore filters from URL (after dropdowns are populated)
    restoreFiltersFromUrl();

    // Set up event listeners
    setupEventListeners();

    // Load initial histogram
    await updateHistogram();

    // Load all submissions by default (no bin filter)
    await loadAllSubmissions();

    // Update active filters display if any were restored
    updateActiveFiltersDisplay();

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

        // Update overall metrics from API
        if (filters.overall_metrics && filters.overall_metrics.length > 0) {
            OVERALL_METRICS = filters.overall_metrics;
        }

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

        // Set date input min/max bounds
        if (filters.created_at_min) {
            document.getElementById('date-from').min = filters.created_at_min;
            document.getElementById('date-to').min = filters.created_at_min;
        }
        if (filters.created_at_max) {
            document.getElementById('date-from').max = filters.created_at_max;
            document.getElementById('date-to').max = filters.created_at_max;
        }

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
        updateUrlFromFilters();
        await updateHistogram();
        await loadAllSubmissions();  // Reload with new metric
    });

    // Crop selection
    document.getElementById('crop-select').addEventListener('change', async (e) => {
        currentFilters.crop = e.target.value;
        updateUrlFromFilters();
        await updateHistogram();
        await reloadCurrentBinIfOpen();
    });

    // Organelle selection
    document.getElementById('organelle-select').addEventListener('change', async (e) => {
        currentFilters.organelle = e.target.value;
        updateUrlFromFilters();
        await updateHistogram();
        await reloadCurrentBinIfOpen();
    });

    // Exclude missing checkbox
    document.getElementById('exclude-missing').addEventListener('change', async (e) => {
        currentFilters.excludeMissing = e.target.checked;
        updateUrlFromFilters();
        await updateHistogram();
        // Note: exclude_missing only affects histogram, not submissions list
    });

    // Date range filters
    document.getElementById('date-from').addEventListener('change', async (e) => {
        currentFilters.dateFrom = e.target.value || null;
        updateUrlFromFilters();
        updateActiveFiltersDisplay();
        await updateHistogram();
        await reloadCurrentBinIfOpen();
    });

    document.getElementById('date-to').addEventListener('change', async (e) => {
        currentFilters.dateTo = e.target.value || null;
        updateUrlFromFilters();
        updateActiveFiltersDisplay();
        await updateHistogram();
        await reloadCurrentBinIfOpen();
    });

    // Load organelle checkboxes when a dropdown is shown (delegated)
    document.addEventListener('shown.bs.dropdown', (e) => {
        const dropdownMenu = e.target.nextElementSibling;
        if (dropdownMenu && dropdownMenu.classList.contains('organelle-dropdown')) {
            loadOrganelleDropdown(dropdownMenu);
        }
        if (dropdownMenu && dropdownMenu.classList.contains('crop-organelle-dropdown')) {
            loadCropOrganelleDropdown(dropdownMenu);
        }
    });
}

/**
 * Update URL query parameters from current filters
 */
function updateUrlFromFilters() {
    const params = new URLSearchParams();

    // Only add non-default values to keep URL clean
    if (currentFilters.metric && currentFilters.metric !== 'overall_score') {
        params.set('metric', currentFilters.metric);
    }
    if (currentFilters.crop) {
        params.set('crop', currentFilters.crop);
    }
    if (currentFilters.organelle) {
        params.set('organelle', currentFilters.organelle);
    }
    if (!currentFilters.excludeMissing) {
        params.set('excludeMissing', 'false');
    }
    if (currentFilters.evalId !== null) {
        params.set('evalId', currentFilters.evalId);
    }
    if (currentFilters.username !== null) {
        params.set('username', currentFilters.username);
    }
    if (currentFilters.dateFrom !== null) {
        params.set('dateFrom', currentFilters.dateFrom);
    }
    if (currentFilters.dateTo !== null) {
        params.set('dateTo', currentFilters.dateTo);
    }

    // Update URL without reloading the page
    const newUrl = params.toString()
        ? `${window.location.pathname}?${params.toString()}`
        : window.location.pathname;

    window.history.replaceState({}, '', newUrl);
}

/**
 * Restore filters from URL query parameters
 */
function restoreFiltersFromUrl() {
    const params = new URLSearchParams(window.location.search);

    // Restore metric
    const metric = params.get('metric');
    if (metric) {
        const metricSelect = document.getElementById('metric-select');
        if (metricSelect.querySelector(`option[value="${metric}"]`)) {
            currentFilters.metric = metric;
            metricSelect.value = metric;
        }
    }

    // Restore crop
    const crop = params.get('crop');
    if (crop) {
        const cropSelect = document.getElementById('crop-select');
        if (cropSelect.querySelector(`option[value="${crop}"]`)) {
            currentFilters.crop = crop;
            cropSelect.value = crop;
        }
    }

    // Restore organelle
    const organelle = params.get('organelle');
    if (organelle) {
        const organelleSelect = document.getElementById('organelle-select');
        if (organelleSelect.querySelector(`option[value="${organelle}"]`)) {
            currentFilters.organelle = organelle;
            organelleSelect.value = organelle;
        }
    }

    // Restore excludeMissing
    const excludeMissing = params.get('excludeMissing');
    if (excludeMissing === 'false') {
        currentFilters.excludeMissing = false;
        document.getElementById('exclude-missing').checked = false;
    }

    // Restore evalId
    const evalId = params.get('evalId');
    if (evalId) {
        currentFilters.evalId = parseInt(evalId, 10);
    }

    // Restore username
    const username = params.get('username');
    if (username) {
        currentFilters.username = username;
    }

    // Restore date range
    const dateFrom = params.get('dateFrom');
    if (dateFrom) {
        currentFilters.dateFrom = dateFrom;
        document.getElementById('date-from').value = dateFrom;
    }
    const dateTo = params.get('dateTo');
    if (dateTo) {
        currentFilters.dateTo = dateTo;
        document.getElementById('date-to').value = dateTo;
    }

    console.log('Restored filters from URL:', currentFilters);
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

        // Add eval_id filter if present
        if (currentFilters.evalId !== null) {
            params.append('eval_id', currentFilters.evalId);
        }

        // Add username filter if present
        if (currentFilters.username !== null) {
            params.append('username', currentFilters.username);
        }

        // Add date range filters if present
        if (currentFilters.dateFrom !== null) {
            params.append('date_from', currentFilters.dateFrom);
        }
        if (currentFilters.dateTo !== null) {
            params.append('date_to', currentFilters.dateTo);
        }

        const response = await fetch(`/api/histogram_data?${params}`);
        const data = await response.json();

        if (data.error) {
            throw new Error(data.error);
        }

        console.log('Histogram data:', data);

        // Store for later use
        currentHistogramData = data;

        // Compute percentages from raw counts
        const totalCount = data.counts.reduce((a, b) => a + b, 0);
        const percentages = data.counts.map(c => totalCount > 0 ? (c / totalCount) * 100 : 0);

        // Create Plotly histogram
        const trace = {
            x: data.bins,
            y: percentages,
            type: 'bar',
            marker: {
                color: data.bins,
                colorscale: 'Viridis',
                showscale: true,
                colorbar: {
                    title: currentFilters.metric.replace(/_/g, ' ')
                }
            },
            hovertemplate: '<b>Score:</b> %{x:.3f}<br><b>Percentage:</b> %{y:.1f}%<extra></extra>'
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
                title: 'Percentage of Submissions (%)',
                ticksuffix: '%'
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
        histogramDiv.on('plotly_click', handleHistogramBarClick);

        // Add click handler for background (to clear range filter)
        histogramDiv.addEventListener('click', handleHistogramBackgroundClick);

        // Update info text
        document.getElementById('histogram-info').textContent =
            `Total submissions: ${totalCount} | Click a bar to filter, click background to show all`;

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
 * Handle click on histogram bar (filters to that bin's range)
 */
async function handleHistogramBarClick(data) {
    if (!data.points || data.points.length === 0) return;

    // Set flag to prevent background click from firing
    barClickHandled = true;
    setTimeout(() => { barClickHandled = false; }, 100);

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
 * Handle click on histogram background (clears range filter to show all)
 */
async function handleHistogramBackgroundClick(event) {
    // Wait a tick to see if a bar click was handled
    setTimeout(async () => {
        if (barClickHandled) return;

        // Check if click was on the plot area (not on UI elements)
        const target = event.target;
        if (target.closest('.modebar') || target.closest('.gtitle')) {
            return;  // Clicked on toolbar or title, ignore
        }

        console.log('Background click - showing all submissions');
        await loadAllSubmissions();
    }, 50);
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

    // Re-render from beginning after re-sort
    renderSubmissionsTable();
}

/**
 * Render the submissions table with current sort order (infinite scroll)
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
        // 'status': 6,
        'created_at': 6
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

    // Clear tbody and reset rendered count for fresh render
    tbody.innerHTML = '';
    renderedCount = 0;

    if (currentSubmissions.length === 0) {
        tbody.innerHTML = '<tr><td colspan="9" class="text-center">No submissions found</td></tr>';
        updateScrollStatus();
        return;
    }

    // Render initial batch
    renderMoreSubmissions();
}

/**
 * Render more submissions (for infinite scroll)
 */
function renderMoreSubmissions() {
    if (isLoadingMore || renderedCount >= currentSubmissions.length) return;

    isLoadingMore = true;
    const tbody = document.getElementById('submissions-tbody');
    const end = Math.min(renderedCount + BATCH_SIZE, currentSubmissions.length);
    const batchSubmissions = currentSubmissions.slice(renderedCount, end);

    const isOverallMetric = OVERALL_METRICS.includes(currentFilters.metric);

    const html = batchSubmissions.map(sub => {
        let actionsHtml;
        if (isOverallMetric) {
            // For overall metrics: show a dropdown with crop + organelle checkboxes
            actionsHtml = `
                <div class="dropdown d-inline-block">
                    <button class="btn btn-success btn-sm dropdown-toggle"
                            type="button"
                            data-bs-toggle="dropdown"
                            data-bs-auto-close="outside"
                            aria-expanded="false"
                            title="Choose crops and organelles to view">
                        View
                    </button>
                    <div class="dropdown-menu crop-organelle-dropdown p-2"
                         data-eval-id="${sub.eval_id}"
                         data-loaded="false"
                         style="min-width: 280px; max-height: 400px; overflow-y: auto;">
                        <div class="text-center py-2">
                            <div class="spinner-border spinner-border-sm text-success" role="status">
                                <span class="visually-hidden">Loading...</span>
                            </div>
                        </div>
                    </div>
                </div>
            `;
        } else {
            // For per-crop metrics: normal neuroglancer buttons
            actionsHtml = `
                <div class="btn-group btn-group-sm" role="group">
                    <button class="btn btn-success"
                            onclick="openNeuroglancer(${sub.eval_id}, '${sub.crop}', '${sub.organelle}', event)"
                            ${!sub.crop || !sub.organelle ? 'disabled' : ''}
                            title="View this organelle only">
                        View ${escapeHtml(sub.organelle || 'Label')}
                    </button>
                    <div class="dropdown d-inline-block">
                        <button class="btn btn-outline-success dropdown-toggle"
                                type="button"
                                data-bs-toggle="dropdown"
                                data-bs-auto-close="outside"
                                aria-expanded="false"
                                data-eval-id="${sub.eval_id}"
                                data-crop="${sub.crop}"
                                ${!sub.crop ? 'disabled' : ''}
                                title="Choose organelles to view">
                            View Organelles
                        </button>
                        <div class="dropdown-menu organelle-dropdown p-2"
                             data-eval-id="${sub.eval_id}"
                             data-crop="${sub.crop}"
                             data-loaded="false">
                            <div class="text-center py-2">
                                <div class="spinner-border spinner-border-sm text-success" role="status">
                                    <span class="visually-hidden">Loading...</span>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            `;
        }

        return `
        <tr>
            <td>
                <a href="#"
                   onclick="filterByEvalId(${sub.eval_id}); return false;"
                   class="text-decoration-none fw-bold filter-link">
                    eval_${sub.eval_id}
                </a>
            </td>
            <td>
                <a href="#"
                   onclick="filterByUsername('${escapeHtml(sub.username || 'Unknown')}'); return false;"
                   class="text-decoration-none filter-link">
                    ${sub.username || 'Unknown'}
                </a>
            </td>
            <td>${sub.submission_name || 'N/A'}</td>
            <td><span class="badge bg-primary">${sub.score.toFixed(4)}</span></td>
            <td>${sub.crop || 'N/A'}</td>
            <td>${sub.organelle || 'N/A'}</td>
            <td>${sub.created_at || 'N/A'}</td>
            <td>${actionsHtml}</td>
        </tr>
    `;
    }).join('');

    tbody.insertAdjacentHTML('beforeend', html);
    renderedCount = end;
    isLoadingMore = false;

    updateScrollStatus();
}

/**
 * Update the scroll status indicator
 */
function updateScrollStatus() {
    let container = document.getElementById('scroll-status');
    if (!container) {
        const tableWrapper = document.querySelector('.table-responsive');
        container = document.createElement('div');
        container.id = 'scroll-status';
        container.className = 'text-center py-2 text-muted';
        tableWrapper.after(container);
    }

    if (currentSubmissions.length === 0) {
        container.innerHTML = '';
    } else if (renderedCount >= currentSubmissions.length) {
        container.innerHTML = `<small>Showing all ${currentSubmissions.length} submissions</small>`;
    } else {
        container.innerHTML = `<small>Showing ${renderedCount} of ${currentSubmissions.length} submissions - scroll for more</small>`;
    }
}

/**
 * Set up infinite scroll observer
 */
let scrollObserver = null;

function setupInfiniteScroll() {
    // Clean up existing observer
    if (scrollObserver) {
        scrollObserver.disconnect();
    }

    // Create a sentinel element at the bottom of the table
    let sentinel = document.getElementById('scroll-sentinel');
    if (!sentinel) {
        sentinel = document.createElement('div');
        sentinel.id = 'scroll-sentinel';
        sentinel.style.height = '1px';
        const tableWrapper = document.querySelector('.table-responsive');
        tableWrapper.appendChild(sentinel);
    }

    // Create intersection observer
    scrollObserver = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting && !isLoadingMore) {
                renderMoreSubmissions();
            }
        });
    }, {
        root: null,
        rootMargin: '100px',
        threshold: 0
    });

    scrollObserver.observe(sentinel);
}


/**
 * Load and display all submissions (no bin filter)
 */
async function loadAllSubmissions() {
    // Clear range filter
    currentBinRange = null;

    const drillDownDiv = document.getElementById('drill-down');
    const binInfo = document.getElementById('bin-info');
    const tbody = document.getElementById('submissions-tbody');

    // Show panel with loading state
    drillDownDiv.style.display = 'block';
    binInfo.textContent = `Loading all submissions...`;
    tbody.innerHTML = '<tr><td colspan="9" class="text-center">Loading...</td></tr>';

    try {
        // Build query parameters (no bin_min/bin_max means all submissions)
        const params = new URLSearchParams({
            metric: currentFilters.metric,
            crop: currentFilters.crop,
            organelle: currentFilters.organelle
        });

        // Add eval_id filter if present
        if (currentFilters.evalId !== null) {
            params.append('eval_id', currentFilters.evalId);
        }

        // Add username filter if present
        if (currentFilters.username !== null) {
            params.append('username', currentFilters.username);
        }

        // Add date range filters if present
        if (currentFilters.dateFrom !== null) {
            params.append('date_from', currentFilters.dateFrom);
        }
        if (currentFilters.dateTo !== null) {
            params.append('date_to', currentFilters.dateTo);
        }

        const response = await fetch(`/api/bin_submissions?${params}`);
        const submissions = await response.json();

        if (submissions.error) {
            throw new Error(submissions.error);
        }

        console.log(`Found ${submissions.length} total submissions`);

        // Store submissions globally and reset sort
        currentSubmissions = submissions;
        currentSortColumn = 'score';
        currentSortDirection = 'desc';
        renderedCount = 0;

        // Update header and info
        document.getElementById('submissions-header').textContent = 'All Submissions';
        binInfo.textContent = `Showing all ${submissions.length} submission(s) for ${currentFilters.metric.replace(/_/g, ' ')}`;

        // Set up click handlers for table headers
        setupTableSorting();

        // Set up infinite scroll
        setupInfiniteScroll();

        // Render initial batch
        renderSubmissionsTable();

    } catch (error) {
        console.error('Error loading submissions:', error);
        binInfo.textContent = `Error: ${error.message}`;
        tbody.innerHTML = `<tr><td colspan="9" class="text-center text-danger">Failed to load submissions</td></tr>`;
    }
}

/**
 * Load and display submissions in a bin
 */
async function loadBinSubmissions(binMin, binMax) {
    // Store current bin range for potential reload
    currentBinRange = { min: binMin, max: binMax };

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

        // Add eval_id filter if present
        if (currentFilters.evalId !== null) {
            params.append('eval_id', currentFilters.evalId);
        }

        // Add username filter if present
        if (currentFilters.username !== null) {
            params.append('username', currentFilters.username);
        }

        // Add date range filters if present
        if (currentFilters.dateFrom !== null) {
            params.append('date_from', currentFilters.dateFrom);
        }
        if (currentFilters.dateTo !== null) {
            params.append('date_to', currentFilters.dateTo);
        }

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
        renderedCount = 0;

        // Update header and info
        document.getElementById('submissions-header').textContent = 'Submissions in Selected Range';
        binInfo.textContent = `Showing ${submissions.length} submission(s) with ${currentFilters.metric.replace(/_/g, ' ')} in range [${binMin.toFixed(3)}, ${binMax.toFixed(3)}]`;

        // Set up click handlers for table headers
        setupTableSorting();

        // Set up infinite scroll
        setupInfiniteScroll();

        // Render initial batch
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
    // const columns = ['eval_id', 'username', 'submission_name', 'score', 'crop', 'organelle', 'status', 'created_at'];
    const columns = ['eval_id', 'username', 'submission_name', 'score', 'crop', 'organelle', 'created_at'];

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
    currentBinRange = null;
    currentSubmissions = [];
    renderedCount = 0;
    if (scrollObserver) {
        scrollObserver.disconnect();
    }
}

/**
 * Open Neuroglancer viewer for a specific evaluation
 */
async function openNeuroglancer(evalId, crop, organelle, evt) {
    // Check if we have specific crop and organelle
    const actualCrop = crop || currentFilters.crop;
    const actualOrganelle = organelle || currentFilters.organelle;

    if (!actualCrop || !actualOrganelle) {
        alert('Please select a specific crop and organelle to view in Neuroglancer.\n\n' +
              'You can filter by crop and organelle using the dropdowns above, or click on a specific submission row.');
        return;
    }

    // Show loading indicator
    const button = evt ? evt.target : null;
    const originalText = button ? button.textContent : '';
    if (button) {
        button.textContent = 'Loading...';
        button.disabled = true;
    }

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
        if (button) {
            button.textContent = originalText;
            button.disabled = false;
        }
    }
}

/**
 * Open Neuroglancer viewer with ALL organelles for a given evaluation and crop
 */
async function openNeuroglancerAllOrganelles(evalId, crop, evt) {
    const actualCrop = crop || currentFilters.crop;

    if (!actualCrop) {
        alert('Please select a specific crop to view in Neuroglancer.\n\n' +
              'You can filter by crop using the dropdown above.');
        return;
    }

    // Show loading indicator
    const button = evt ? evt.target : null;
    const originalText = button ? button.textContent : '';
    if (button) {
        button.textContent = 'Loading...';
        button.disabled = true;
    }

    try {
        const params = new URLSearchParams({
            eval_id: evalId,
            crop: actualCrop
            // organelle intentionally omitted — backend loads all available
        });

        const response = await fetch(`/api/neuroglancer_url?${params}`);
        const data = await response.json();

        if (data.error) {
            throw new Error(data.error);
        }

        console.log('Opening Neuroglancer viewer (all organelles):', data.url);

        // Open in new tab
        window.open(data.url, '_blank');

    } catch (error) {
        console.error('Error creating Neuroglancer viewer:', error);
        alert(`Failed to create Neuroglancer viewer: ${error.message}`);
    } finally {
        // Restore button state
        if (button) {
            button.textContent = originalText;
            button.disabled = false;
        }
    }
}

/**
 * Load organelle checkboxes into a dropdown menu when it's first shown
 */
async function loadOrganelleDropdown(dropdownMenu) {
    if (dropdownMenu.dataset.loaded === 'true') return;

    const evalId = dropdownMenu.dataset.evalId;
    const crop = dropdownMenu.dataset.crop;

    try {
        const params = new URLSearchParams({ eval_id: evalId, crop: crop });
        const response = await fetch(`/api/available_organelles?${params}`);
        const data = await response.json();

        if (data.error) {
            dropdownMenu.innerHTML = `<div class="text-danger px-2 py-1">${data.error}</div>`;
            return;
        }

        const organelles = data.organelles;
        if (organelles.length === 0) {
            dropdownMenu.innerHTML = '<div class="text-muted px-2 py-1">No organelles available</div>';
            return;
        }

        let html = `
            <div class="d-flex justify-content-between mb-1 organelle-select-controls">
                <a href="#" class="small" onclick="toggleAllOrganelles(this, true); return false;">All</a>
                <a href="#" class="small" onclick="toggleAllOrganelles(this, false); return false;">None</a>
            </div>
            <div class="organelle-checklist">
        `;

        organelles.forEach(org => {
            const checkId = `org-${evalId}-${crop}-${org}`;
            html += `
                <div class="form-check">
                    <input class="form-check-input organelle-check" type="checkbox"
                           value="${org}" id="${checkId}" checked>
                    <label class="form-check-label" for="${checkId}">${org}</label>
                </div>
            `;
        });

        html += `
            </div>
            <div class="mt-2 pt-2 border-top d-flex gap-1">
                <button class="btn btn-success btn-sm flex-fill"
                        onclick="openNeuroglancerSelected(${evalId}, '${crop}', this)">
                    Open in Neuroglancer
                </button>
                <button class="btn btn-outline-primary btn-sm flex-fill"
                        onclick="exportImagesFromOrganelleDropdown(${evalId}, '${crop}', this)">
                    Export Images
                </button>
            </div>
        `;

        dropdownMenu.innerHTML = html;
        dropdownMenu.dataset.loaded = 'true';

    } catch (error) {
        console.error('Error loading organelles:', error);
        dropdownMenu.innerHTML = '<div class="text-danger px-2 py-1">Failed to load organelles</div>';
    }
}

/**
 * Toggle all organelle checkboxes in a dropdown
 */
function toggleAllOrganelles(link, checked) {
    const dropdownMenu = link.closest('.organelle-dropdown');
    dropdownMenu.querySelectorAll('.organelle-check').forEach(cb => {
        cb.checked = checked;
    });
}

/**
 * Open Neuroglancer with the selected organelles from a dropdown
 */
async function openNeuroglancerSelected(evalId, crop, buttonEl) {
    const dropdownMenu = buttonEl.closest('.organelle-dropdown');
    const checked = dropdownMenu.querySelectorAll('.organelle-check:checked');
    const selectedOrganelles = Array.from(checked).map(cb => cb.value);

    if (selectedOrganelles.length === 0) {
        alert('Please select at least one organelle.');
        return;
    }

    // Show loading state
    const originalText = buttonEl.textContent;
    buttonEl.textContent = 'Loading...';
    buttonEl.disabled = true;

    try {
        const params = new URLSearchParams({
            eval_id: evalId,
            crop: crop,
            organelles: selectedOrganelles.join(',')
        });

        const response = await fetch(`/api/neuroglancer_url?${params}`);
        const data = await response.json();

        if (data.error) {
            throw new Error(data.error);
        }

        console.log('Opening Neuroglancer viewer (selected organelles):', data.url);
        window.open(data.url, '_blank');

    } catch (error) {
        console.error('Error creating Neuroglancer viewer:', error);
        alert(`Failed to create Neuroglancer viewer: ${error.message}`);
    } finally {
        buttonEl.textContent = originalText;
        buttonEl.disabled = false;
    }
}

/**
 * Load crop and organelle checkboxes into a dropdown for overall metrics
 */
async function loadCropOrganelleDropdown(dropdownMenu) {
    if (dropdownMenu.dataset.loaded === 'true') return;

    const evalId = dropdownMenu.dataset.evalId;

    try {
        // Fetch available crops for this evaluation
        const cropsResponse = await fetch(`/api/available_crops?eval_id=${evalId}`);
        const cropsData = await cropsResponse.json();

        if (cropsData.error) {
            dropdownMenu.innerHTML = `<div class="text-danger px-2 py-1">${cropsData.error}</div>`;
            return;
        }

        const crops = cropsData.crops;
        if (crops.length === 0) {
            dropdownMenu.innerHTML = '<div class="text-muted px-2 py-1">No crops available</div>';
            return;
        }

        // Fetch available organelles across all crops (use first crop to get list, then merge)
        const allOrganelles = new Set();
        await Promise.all(crops.map(async (crop) => {
            const orgResponse = await fetch(`/api/available_organelles?eval_id=${evalId}&crop=${crop}`);
            const orgData = await orgResponse.json();
            if (orgData.organelles) {
                orgData.organelles.forEach(o => allOrganelles.add(o));
            }
        }));

        const organelles = Array.from(allOrganelles).sort();

        let html = '';

        // Crops section
        html += `
            <div class="fw-bold mb-1">Crops</div>
            <div class="d-flex justify-content-between mb-1">
                <a href="#" class="small" onclick="toggleAllCheckboxes(this, '.crop-check', true); return false;">All</a>
                <a href="#" class="small" onclick="toggleAllCheckboxes(this, '.crop-check', false); return false;">None</a>
            </div>
            <div class="crop-checklist" style="max-height: 150px; overflow-y: auto;">
        `;
        crops.forEach(crop => {
            const checkId = `crop-${evalId}-${crop}`;
            html += `
                <div class="form-check">
                    <input class="form-check-input crop-check" type="checkbox"
                           value="${crop}" id="${checkId}" checked>
                    <label class="form-check-label" for="${checkId}">${crop}</label>
                </div>
            `;
        });
        html += '</div>';

        // Organelles section
        html += `
            <hr class="my-2">
            <div class="fw-bold mb-1">Organelles</div>
            <div class="d-flex justify-content-between mb-1">
                <a href="#" class="small" onclick="toggleAllCheckboxes(this, '.overall-organelle-check', true); return false;">All</a>
                <a href="#" class="small" onclick="toggleAllCheckboxes(this, '.overall-organelle-check', false); return false;">None</a>
            </div>
            <div class="organelle-checklist" style="max-height: 150px; overflow-y: auto;">
        `;
        organelles.forEach(org => {
            const checkId = `overall-org-${evalId}-${org}`;
            html += `
                <div class="form-check">
                    <input class="form-check-input overall-organelle-check" type="checkbox"
                           value="${org}" id="${checkId}" checked>
                    <label class="form-check-label" for="${checkId}">${org}</label>
                </div>
            `;
        });
        html += '</div>';

        // Open / export buttons
        html += `
            <div class="mt-2 pt-2 border-top d-flex gap-1">
                <button class="btn btn-success btn-sm flex-fill"
                        onclick="openNeuroglancerMultiCrop(${evalId}, this)">
                    Open in Neuroglancer
                </button>
                <button class="btn btn-outline-primary btn-sm flex-fill"
                        onclick="exportImagesMultiCrop(${evalId}, this)">
                    Export Images
                </button>
            </div>
            <div class="form-text text-muted mt-1">Each crop opens/exports separately</div>
        `;

        dropdownMenu.innerHTML = html;
        dropdownMenu.dataset.loaded = 'true';

    } catch (error) {
        console.error('Error loading crops/organelles:', error);
        dropdownMenu.innerHTML = '<div class="text-danger px-2 py-1">Failed to load options</div>';
    }
}

/**
 * Toggle all checkboxes matching a selector within the closest dropdown
 */
function toggleAllCheckboxes(link, selector, checked) {
    const dropdownMenu = link.closest('.crop-organelle-dropdown');
    dropdownMenu.querySelectorAll(selector).forEach(cb => {
        cb.checked = checked;
    });
}

/**
 * Open Neuroglancer with selected crops (each in a separate tab) and organelles
 */
async function openNeuroglancerMultiCrop(evalId, buttonEl) {
    const dropdownMenu = buttonEl.closest('.crop-organelle-dropdown');
    const selectedCrops = Array.from(dropdownMenu.querySelectorAll('.crop-check:checked')).map(cb => cb.value);
    const selectedOrganelles = Array.from(dropdownMenu.querySelectorAll('.overall-organelle-check:checked')).map(cb => cb.value);

    if (selectedCrops.length === 0) {
        alert('Please select at least one crop.');
        return;
    }
    if (selectedOrganelles.length === 0) {
        alert('Please select at least one organelle.');
        return;
    }

    // Show loading state
    const originalText = buttonEl.textContent;
    buttonEl.textContent = 'Loading...';
    buttonEl.disabled = true;

    const organellesParam = selectedOrganelles.join(',');

    try {
        // Open each crop in a separate tab
        for (const crop of selectedCrops) {
            const params = new URLSearchParams({
                eval_id: evalId,
                crop: crop,
                organelles: organellesParam
            });

            const response = await fetch(`/api/neuroglancer_url?${params}`);
            const data = await response.json();

            if (data.error) {
                console.error(`Error for crop ${crop}: ${data.error}`);
                continue;
            }

            window.open(data.url, '_blank');
        }
    } catch (error) {
        console.error('Error creating Neuroglancer viewers:', error);
        alert(`Failed to create Neuroglancer viewers: ${error.message}`);
    } finally {
        buttonEl.textContent = originalText;
        buttonEl.disabled = false;
    }
}

/**
 * Download images from the export API and trigger a browser download.
 */
async function _downloadExportImages(params, buttonEl, defaultFilename) {
    const originalText = buttonEl.textContent;
    buttonEl.textContent = 'Generating…';
    buttonEl.disabled = true;

    try {
        const response = await fetch(`/api/export_images?${params}`);
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || `Server error ${response.status}`);
        }

        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        const cd = response.headers.get('Content-Disposition') || '';
        const match = cd.match(/filename="?([^"]+)"?/);
        a.download = match ? match[1] : defaultFilename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);

    } catch (error) {
        console.error('Export error:', error);
        alert(`Export failed: ${error.message}`);
    } finally {
        buttonEl.textContent = originalText;
        buttonEl.disabled = false;
    }
}

/**
 * Export images for the selected organelles from an organelle dropdown.
 */
async function exportImagesFromOrganelleDropdown(evalId, crop, buttonEl) {
    const dropdownMenu = buttonEl.closest('.organelle-dropdown');
    const checked = dropdownMenu.querySelectorAll('.organelle-check:checked');
    const selectedOrganelles = Array.from(checked).map(cb => cb.value);

    if (selectedOrganelles.length === 0) {
        alert('Please select at least one organelle.');
        return;
    }

    const params = new URLSearchParams({
        eval_id: evalId,
        crop: crop,
        organelles: selectedOrganelles.join(','),
    });
    await _downloadExportImages(params, buttonEl, `eval_${evalId}_${crop}.png`);
}

/**
 * Export images for selected crops and organelles from the crop-organelle dropdown.
 */
async function exportImagesMultiCrop(evalId, buttonEl) {
    const dropdownMenu = buttonEl.closest('.crop-organelle-dropdown');
    const selectedCrops = Array.from(dropdownMenu.querySelectorAll('.crop-check:checked')).map(cb => cb.value);
    const selectedOrganelles = Array.from(dropdownMenu.querySelectorAll('.overall-organelle-check:checked')).map(cb => cb.value);

    if (selectedCrops.length === 0) {
        alert('Please select at least one crop.');
        return;
    }
    if (selectedOrganelles.length === 0) {
        alert('Please select at least one organelle.');
        return;
    }

    const params = new URLSearchParams({
        eval_id: evalId,
        crops: selectedCrops.join(','),
        organelles: selectedOrganelles.join(','),
    });
    const filename = selectedCrops.length === 1
        ? `eval_${evalId}_${selectedCrops[0]}.png`
        : `eval_${evalId}_images.zip`;
    await _downloadExportImages(params, buttonEl, filename);
}

/**
 * Filter view by evaluation ID
 */
async function filterByEvalId(evalId) {
    console.log(`Applying filter: eval_id=${evalId}`);
    currentFilters.evalId = evalId;
    currentFilters.username = null;  // Clear username (mutually exclusive)
    updateUrlFromFilters();
    updateActiveFiltersDisplay();
    await updateHistogram();
    await reloadCurrentBinIfOpen();
}

/**
 * Filter view by username
 */
async function filterByUsername(username) {
    console.log(`Applying filter: username=${username}`);
    currentFilters.username = username;
    currentFilters.evalId = null;  // Clear evalId (mutually exclusive)
    updateUrlFromFilters();
    updateActiveFiltersDisplay();
    await updateHistogram();
    await reloadCurrentBinIfOpen();
}

/**
 * Clear a specific filter
 */
async function clearFilter(filterType) {
    console.log(`Clearing filter: ${filterType}`);
    if (filterType === 'evalId') {
        currentFilters.evalId = null;
    } else if (filterType === 'username') {
        currentFilters.username = null;
    } else if (filterType === 'dateRange') {
        currentFilters.dateFrom = null;
        currentFilters.dateTo = null;
        document.getElementById('date-from').value = '';
        document.getElementById('date-to').value = '';
    }
    updateUrlFromFilters();
    updateActiveFiltersDisplay();
    await updateHistogram();
    await reloadCurrentBinIfOpen();
}

/**
 * Clear all active filters (eval_id and username)
 */
async function clearAllActiveFilters() {
    console.log('Clearing all active filters');
    currentFilters.evalId = null;
    currentFilters.username = null;
    currentFilters.dateFrom = null;
    currentFilters.dateTo = null;
    document.getElementById('date-from').value = '';
    document.getElementById('date-to').value = '';
    updateUrlFromFilters();
    updateActiveFiltersDisplay();
    await updateHistogram();
    await loadAllSubmissions();
}

/**
 * Update the active filters display
 */
function updateActiveFiltersDisplay() {
    const panel = document.getElementById('active-filters-panel');
    const container = document.getElementById('active-filters-container');

    const badges = [];

    if (currentFilters.evalId !== null) {
        badges.push(`
            <div class="filter-badge">
                <span class="filter-label">Evaluation ID:</span>
                <span class="filter-value">eval_${currentFilters.evalId}</span>
                <button class="remove-filter" onclick="clearFilter('evalId')" title="Remove filter">×</button>
            </div>
        `);
    }

    if (currentFilters.username !== null) {
        badges.push(`
            <div class="filter-badge">
                <span class="filter-label">Username:</span>
                <span class="filter-value">${escapeHtml(currentFilters.username)}</span>
                <button class="remove-filter" onclick="clearFilter('username')" title="Remove filter">×</button>
            </div>
        `);
    }

    if (currentFilters.dateFrom !== null || currentFilters.dateTo !== null) {
        const from = currentFilters.dateFrom || '…';
        const to = currentFilters.dateTo || '…';
        badges.push(`
            <div class="filter-badge">
                <span class="filter-label">Created:</span>
                <span class="filter-value">${from} → ${to}</span>
                <button class="remove-filter" onclick="clearFilter('dateRange')" title="Remove filter">×</button>
            </div>
        `);
    }

    // Show/hide panel
    if (badges.length > 0) {
        container.innerHTML = badges.join('');
        panel.style.display = 'block';
    } else {
        panel.style.display = 'none';
    }
}

/**
 * Reload current submissions if panel is open
 */
async function reloadCurrentBinIfOpen() {
    const drillDown = document.getElementById('drill-down');
    if (drillDown.style.display !== 'none') {
        if (currentBinRange) {
            await loadBinSubmissions(currentBinRange.min, currentBinRange.max);
        } else {
            await loadAllSubmissions();
        }
    }
}

/**
 * Helper to escape HTML in strings
 */
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}
