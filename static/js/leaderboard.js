/**
 * Leaderboard JavaScript for Cellmap Challenge Results Viewer
 * Handles leaderboard display, filtering, sorting, and Neuroglancer integration
 */

// Global state
let allSubmissions = [];
let filteredSubmissions = [];
let currentFilters = {
    evalId: null,
    username: null,
    metric: 'clDice',
    crop: '',
    organelle: '',
    searchTerm: ''
};
let currentSortColumn = 'score';
let currentSortDirection = 'desc';
let filterOptions = { metrics: [], crops: [], organelles: [] };

/**
 * Initialize the application on page load
 */
document.addEventListener('DOMContentLoaded', async () => {
    console.log('Initializing leaderboard...');

    // Parse URL parameters
    parseUrlParameters();

    // Load filter options
    await loadFilters();

    // Load leaderboard data
    await loadLeaderboardData();

    // Set up event listeners
    setupEventListeners();

    console.log('Leaderboard initialized!');
});

/**
 * Parse URL parameters for filtering
 */
function parseUrlParameters() {
    const urlParams = new URLSearchParams(window.location.search);

    if (urlParams.has('eval_id')) {
        currentFilters.evalId = parseInt(urlParams.get('eval_id'));
    }

    if (urlParams.has('username')) {
        currentFilters.username = urlParams.get('username');
    }

    if (urlParams.has('metric')) {
        currentFilters.metric = urlParams.get('metric');
    }

    console.log('URL filters:', currentFilters);
}

/**
 * Load filter options from API
 */
async function loadFilters() {
    try {
        const response = await fetch('/api/filters');
        filterOptions = await response.json();

        console.log('Loaded filter options:', filterOptions);

        // Populate metric dropdown
        const metricSelect = document.getElementById('metric-select');
        metricSelect.innerHTML = '';
        filterOptions.metrics.forEach(metric => {
            const option = document.createElement('option');
            option.value = metric;
            option.textContent = metric.replace(/_/g, ' ');
            metricSelect.appendChild(option);
        });

        // Set current metric or default
        if (currentFilters.metric && filterOptions.metrics.includes(currentFilters.metric)) {
            metricSelect.value = currentFilters.metric;
        } else if (filterOptions.metrics.includes('clDice')) {
            metricSelect.value = 'clDice';
            currentFilters.metric = 'clDice';
        } else {
            metricSelect.value = filterOptions.metrics[0];
            currentFilters.metric = filterOptions.metrics[0];
        }

        // Populate crop dropdown
        const cropSelect = document.getElementById('crop-filter');
        cropSelect.innerHTML = '<option value="">All Crops</option>';
        filterOptions.crops.forEach(crop => {
            const option = document.createElement('option');
            option.value = crop;
            option.textContent = crop;
            cropSelect.appendChild(option);
        });

        // Populate organelle dropdown
        const organelleSelect = document.getElementById('organelle-filter');
        organelleSelect.innerHTML = '<option value="">All Organelles</option>';
        filterOptions.organelles.forEach(organelle => {
            const option = document.createElement('option');
            option.value = organelle;
            option.textContent = organelle;
            organelleSelect.appendChild(option);
        });

    } catch (error) {
        console.error('Error loading filters:', error);
    }
}

/**
 * Load leaderboard data from API
 */
async function loadLeaderboardData() {
    const tbody = document.getElementById('leaderboard-tbody');
    tbody.innerHTML = '<tr><td colspan="9" class="text-center">Loading...</td></tr>';

    try {
        // Build query parameters
        const params = new URLSearchParams();

        if (currentFilters.evalId !== null) {
            params.append('eval_id', currentFilters.evalId);
        }

        if (currentFilters.username !== null) {
            params.append('username', currentFilters.username);
        }

        if (currentFilters.metric) {
            params.append('metric', currentFilters.metric);
        }

        const response = await fetch(`/api/leaderboard?${params}`);
        const data = await response.json();

        if (data.error) {
            throw new Error(data.error);
        }

        console.log(`Loaded ${data.length} submissions`);

        allSubmissions = data;

        // Update filter info text
        updateFilterInfo();

        // Apply client-side filters and render
        applyFiltersAndRender();

    } catch (error) {
        console.error('Error loading leaderboard data:', error);
        tbody.innerHTML = `<tr><td colspan="9" class="text-center text-danger">Error: ${error.message}</td></tr>`;
    }
}

/**
 * Update the filter info text
 */
function updateFilterInfo() {
    const filterInfo = document.getElementById('filter-info');
    let text = '';

    if (currentFilters.evalId !== null) {
        text = `Showing submissions for Evaluation ID: eval_${currentFilters.evalId}`;
    } else if (currentFilters.username !== null) {
        text = `Showing submissions for User: ${currentFilters.username}`;
    } else {
        text = 'Showing all submissions';
    }

    filterInfo.textContent = text;
}

/**
 * Apply client-side filters and render table
 */
function applyFiltersAndRender() {
    // Start with all submissions
    filteredSubmissions = allSubmissions.slice();

    // Apply crop filter
    if (currentFilters.crop) {
        filteredSubmissions = filteredSubmissions.filter(sub => sub.crop === currentFilters.crop);
    }

    // Apply organelle filter
    if (currentFilters.organelle) {
        filteredSubmissions = filteredSubmissions.filter(sub => sub.organelle === currentFilters.organelle);
    }

    // Apply search filter
    if (currentFilters.searchTerm) {
        const searchLower = currentFilters.searchTerm.toLowerCase();
        filteredSubmissions = filteredSubmissions.filter(sub => {
            return (
                String(sub.eval_id).includes(searchLower) ||
                (sub.username && sub.username.toLowerCase().includes(searchLower)) ||
                (sub.submission_name && sub.submission_name.toLowerCase().includes(searchLower)) ||
                (sub.crop && sub.crop.toLowerCase().includes(searchLower)) ||
                (sub.organelle && sub.organelle.toLowerCase().includes(searchLower))
            );
        });
    }

    // Sort submissions
    sortSubmissions(currentSortColumn, false); // Don't toggle direction

    // Render table
    renderLeaderboardTable();
}

/**
 * Sort submissions by a given column
 */
function sortSubmissions(column, toggleDirection = true) {
    // Toggle direction if clicking the same column
    if (toggleDirection) {
        if (currentSortColumn === column) {
            currentSortDirection = currentSortDirection === 'asc' ? 'desc' : 'asc';
        } else {
            currentSortColumn = column;
            currentSortDirection = column === 'score' ? 'desc' : 'asc';
        }
    } else {
        currentSortColumn = column;
    }

    // Sort the submissions
    filteredSubmissions.sort((a, b) => {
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

    // Re-render if not called during initial load
    if (toggleDirection) {
        renderLeaderboardTable();
    }
}

/**
 * Render the leaderboard table
 */
function renderLeaderboardTable() {
    const tbody = document.getElementById('leaderboard-tbody');
    const thead = document.querySelector('#leaderboard-table thead tr');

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
    if (filteredSubmissions.length === 0) {
        tbody.innerHTML = '<tr><td colspan="9" class="text-center">No submissions found</td></tr>';
    } else {
        tbody.innerHTML = filteredSubmissions.map(sub => {
            // Get score value (handle different metric formats)
            let score = sub.score;
            if (score === null || score === undefined) {
                // Try to get the current metric value
                score = sub[currentFilters.metric];
            }
            const scoreDisplay = score !== null && score !== undefined ? score.toFixed(4) : 'N/A';

            return `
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
                    <td><span class="badge bg-primary">${scoreDisplay}</span></td>
                    <td>${sub.crop || 'N/A'}</td>
                    <td>${sub.organelle || 'N/A'}</td>
                    <td>${sub.status || 'N/A'}</td>
                    <td>${sub.created_at || 'N/A'}</td>
                    <td>
                        <button class="btn btn-sm btn-success"
                                onclick="openNeuroglancer(${sub.eval_id}, '${sub.crop}', '${sub.organelle}')"
                                ${!sub.crop || sub.crop === 'N/A' || !sub.organelle || sub.organelle === 'N/A' ? 'disabled' : ''}>
                            View in Neuroglancer
                        </button>
                    </td>
                </tr>
            `;
        }).join('');
    }

    // Update results info
    document.getElementById('results-info').textContent =
        `Showing ${filteredSubmissions.length} of ${allSubmissions.length} submissions`;
}

/**
 * Set up event listeners
 */
function setupEventListeners() {
    // Metric selection
    document.getElementById('metric-select').addEventListener('change', async (e) => {
        currentFilters.metric = e.target.value;
        await loadLeaderboardData(); // Reload with new metric
    });

    // Crop filter
    document.getElementById('crop-filter').addEventListener('change', (e) => {
        currentFilters.crop = e.target.value;
        applyFiltersAndRender();
    });

    // Organelle filter
    document.getElementById('organelle-filter').addEventListener('change', (e) => {
        currentFilters.organelle = e.target.value;
        applyFiltersAndRender();
    });

    // Search input
    document.getElementById('search-input').addEventListener('input', (e) => {
        currentFilters.searchTerm = e.target.value;
        applyFiltersAndRender();
    });

    // Table header sorting
    setupTableSorting();
}

/**
 * Set up click handlers for table column headers
 */
function setupTableSorting() {
    const thead = document.querySelector('#leaderboard-table thead tr');
    const headers = thead.querySelectorAll('th');
    const columns = ['eval_id', 'username', 'submission_name', 'score', 'crop', 'organelle', 'status', 'created_at'];

    headers.forEach((th, index) => {
        if (index < columns.length) { // Don't add to "Actions" column
            th.style.cursor = 'pointer';
            th.onclick = () => sortSubmissions(columns[index], true);
        }
    });
}

/**
 * Open Neuroglancer viewer for a specific evaluation
 */
async function openNeuroglancer(evalId, crop, organelle) {
    if (!crop || crop === 'N/A' || !organelle || organelle === 'N/A') {
        alert('Cannot view in Neuroglancer: crop or organelle not specified');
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
            crop: crop,
            organelle: organelle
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
