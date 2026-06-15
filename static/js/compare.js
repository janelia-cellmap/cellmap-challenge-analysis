let currentState = null;
let isSaving = false;

document.addEventListener('DOMContentLoaded', async () => {
    document.querySelectorAll('[data-choice]').forEach((button) => {
        button.addEventListener('click', () => saveDecision(button.dataset.choice));
    });

    document.getElementById('previous-task').addEventListener('click', () => {
        if (currentState?.previous_task_index != null) {
            loadTask(currentState.previous_task_index);
        }
    });

    document.getElementById('next-task').addEventListener('click', () => {
        if (currentState?.next_task_index != null) {
            loadTask(currentState.next_task_index);
        }
    });

    document.getElementById('load-session').addEventListener('click', loadSelectedSession);
    document.getElementById('new-session').addEventListener('click', startNewSession);
    document.getElementById('jump-task').addEventListener('click', jumpToEnteredTask);
    document.getElementById('task-jump').addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
            jumpToEnteredTask();
        }
    });
    document.getElementById('task-slider').addEventListener('input', (event) => {
        document.getElementById('task-jump').value = event.target.value;
    });
    document.getElementById('task-slider').addEventListener('change', (event) => {
        loadTask(Number(event.target.value) - 1);
    });
    document.getElementById('load-pending-task').addEventListener('click', loadSelectedPendingTask);
    document.getElementById('pending-task-select').addEventListener('change', loadSelectedPendingTask);

    await loadSessions();
    await loadPendingTasks();
    await loadTask();
});

async function loadSessions() {
    try {
        const response = await fetch('/api/review/sessions');
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Failed to load review CSVs');
        }

        renderSessions(data);
    } catch (error) {
        setAlert(error.message);
    }
}

function renderSessions(data) {
    const select = document.getElementById('review-session-select');
    select.innerHTML = '';

    data.sessions.forEach((session) => {
        const option = document.createElement('option');
        option.value = session.filename;
        option.textContent = `${session.filename} (${session.reviewed}/${session.total})`;
        option.selected = session.active;
        select.appendChild(option);
    });

    setCsvDisplay(data.active_filename, data.active_path);
}

async function loadSelectedSession() {
    const filename = document.getElementById('review-session-select').value;
    if (!filename) {
        return;
    }

    setAlert('');
    setAllButtonsDisabled(true);

    try {
        const response = await fetch('/api/review/session/load', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ filename })
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Failed to load review CSV');
        }

        currentState = null;
        await loadSessions();
        await loadPendingTasks();
        await loadTask();
    } catch (error) {
        setAlert(error.message);
    } finally {
        setAllButtonsDisabled(false);
        updateNavState();
    }
}

async function startNewSession() {
    setAlert('');
    setAllButtonsDisabled(true);

    try {
        const response = await fetch('/api/review/session/new', { method: 'POST' });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Failed to create review CSV');
        }

        currentState = null;
        await loadSessions();
        await loadPendingTasks();
        await loadTask();
    } catch (error) {
        setAlert(error.message);
    } finally {
        setAllButtonsDisabled(false);
        updateNavState();
    }
}

async function loadPendingTasks() {
    try {
        const response = await fetch('/api/review/tasks?status=pending');
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Failed to load unreviewed tasks');
        }

        renderPendingTasks(data.tasks || []);
    } catch (error) {
        setAlert(error.message);
    }
}

function renderPendingTasks(tasks) {
    const select = document.getElementById('pending-task-select');
    const openButton = document.getElementById('load-pending-task');
    select.innerHTML = '';

    if (!tasks.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = 'All tasks reviewed';
        select.appendChild(option);
        openButton.disabled = true;
        return;
    }

    tasks.forEach((task) => {
        const option = document.createElement('option');
        option.value = task.task_index;
        option.textContent = `${task.task_number}. ${task.crop} / ${task.organelle}`;
        select.appendChild(option);
    });
    openButton.disabled = false;
}

function loadSelectedPendingTask() {
    const value = document.getElementById('pending-task-select').value;
    if (value === '') {
        return;
    }

    loadTask(Number(value));
}

function jumpToEnteredTask() {
    const input = document.getElementById('task-jump');
    const total = Number(document.getElementById('task-total').textContent || 0);
    const taskNumber = Number(input.value);

    if (!Number.isInteger(taskNumber) || taskNumber < 1 || taskNumber > total) {
        setAlert(`Enter a task number from 1 to ${total}.`);
        return;
    }

    loadTask(taskNumber - 1);
}

async function loadTask(taskIndex = null) {
    setAlert('');
    setLoading(true);
    setAllButtonsDisabled(true);

    const params = new URLSearchParams();
    if (taskIndex !== null && taskIndex !== undefined) {
        params.set('task_index', taskIndex);
    }

    try {
        const response = await fetch(`/api/review/state?${params.toString()}`);
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Failed to load review task');
        }

        currentState = data;
        renderState(data);
    } catch (error) {
        setAlert(error.message);
    } finally {
        setLoading(false);
        setAllButtonsDisabled(false);
        if (!currentState?.done) {
            updateNavState();
        }
    }
}

function renderState(data) {
    const viewer = document.getElementById('review-viewer');
    const done = document.getElementById('review-done');
    const actions = document.querySelector('.review-actions');
    const viewerSection = document.querySelector('.viewer-section');

    if (data.done) {
        done.hidden = false;
        actions.hidden = true;
        viewerSection.hidden = true;
        updateProgress(data.progress);
        document.getElementById('task-meta').textContent = 'Complete';
        setCsvDisplay(data.progress?.csv_name, data.progress?.csv_path);
        updateTaskNavigator(null, data.progress);
        return;
    }

    done.hidden = true;
    actions.hidden = false;
    viewerSection.hidden = false;

    const task = data.task;
    document.title = `${task.crop} / ${task.organelle} Pairwise Review`;
    document.getElementById('task-meta').textContent =
        `Task ${task.task_index + 1}: ${task.crop} / ${task.organelle}`;
    document.getElementById('left-pane-label').textContent =
        `Left prediction · ${task.organelle}`;
    document.getElementById('gt-pane-label').textContent =
        `Ground truth · ${task.organelle}`;
    document.getElementById('right-pane-label').textContent =
        `Right prediction · ${task.organelle}`;
    document.getElementById('review-notes').value = task.notes || '';
    document.getElementById('open-viewer').href = data.viewer_url;
    viewer.src = data.viewer_url;

    updateNavState();

    updateProgress(data.progress);
    updateTaskNavigator(task, data.progress);
    updateChoiceState(task.winner_side);
}

function updateProgress(progress) {
    if (!progress) {
        return;
    }

    setCsvDisplay(progress.csv_name, progress.csv_path);

    const reviewed = Number(progress.reviewed || 0);
    const total = Number(progress.total || 0);
    const pct = total ? Math.round((reviewed / total) * 100) : 0;

    document.getElementById('overall-progress-label').textContent = `${reviewed} / ${total}`;
    document.getElementById('overall-progress-bar').style.width = `${pct}%`;

    const cropReviewed = Number(progress.crop_reviewed || 0);
    const cropTotal = Number(progress.crop_total || 0);
    const cropLabel = progress.current_crop
        ? `${cropReviewed} / ${cropTotal} (${progress.current_crop})`
        : `${cropReviewed} / ${cropTotal}`;
    document.getElementById('crop-progress-label').textContent = cropLabel;
}

function updateTaskNavigator(task, progress) {
    const total = Number(progress?.total || 0);
    const currentNumber = task ? task.task_index + 1 : 1;
    const taskInput = document.getElementById('task-jump');
    const slider = document.getElementById('task-slider');

    document.getElementById('task-total').textContent = total;
    taskInput.max = total || 1;
    taskInput.value = currentNumber;
    slider.max = total || 1;
    slider.value = currentNumber;
}

function setCsvDisplay(filename, path) {
    if (!filename && !path) {
        return;
    }

    const name = filename || path.split('/').pop();
    const label = document.getElementById('csv-name');
    label.textContent = name;
    label.title = path || name;
    document.getElementById('done-csv-name').textContent = name;
    document.getElementById('csv-link').href = `/api/review/csv?t=${Date.now()}`;
}

function updateChoiceState(winnerSide) {
    document.querySelectorAll('[data-choice]').forEach((button) => {
        button.classList.remove('btn-success');
        if (button.dataset.choice === winnerSide) {
            button.classList.add('btn-success');
        }
    });
}

async function saveDecision(winnerSide) {
    if (isSaving || !currentState?.task) {
        return;
    }

    isSaving = true;
    setAllButtonsDisabled(true);
    setAlert('');

    try {
        const response = await fetch('/api/review/decision', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                task_index: currentState.task.task_index,
                winner_side: winnerSide,
                notes: document.getElementById('review-notes').value
            })
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || 'Failed to save decision');
        }

        if (data.next_pending_task_index !== null && data.next_pending_task_index !== undefined) {
            await loadTask(data.next_pending_task_index);
        } else {
            await loadTask();
        }
        await loadSessions();
        await loadPendingTasks();
    } catch (error) {
        setAlert(error.message);
    } finally {
        isSaving = false;
        if (!currentState?.done) {
            updateNavState();
        }
    }
}

function setLoading(isLoading) {
    document.getElementById('viewer-loading').hidden = !isLoading;
}

function setAllButtonsDisabled(disabled) {
    document.querySelectorAll('button').forEach((button) => {
        button.disabled = disabled;
    });
    document
        .querySelectorAll('#task-jump, #task-slider, #pending-task-select, #review-session-select')
        .forEach((control) => {
            control.disabled = disabled;
        });
}

function setChoiceButtonsDisabled(disabled) {
    document.querySelectorAll('[data-choice]').forEach((button) => {
        button.disabled = disabled;
    });
}

function updateNavState() {
    document.getElementById('previous-task').disabled =
        currentState?.previous_task_index === null || currentState?.previous_task_index === undefined;
    document.getElementById('next-task').disabled =
        currentState?.next_task_index === null || currentState?.next_task_index === undefined;
    document.getElementById('load-pending-task').disabled =
        !document.getElementById('pending-task-select').value;
}

function setAlert(message) {
    const alert = document.getElementById('review-alert');
    if (!message) {
        alert.hidden = true;
        alert.textContent = '';
        return;
    }
    alert.hidden = false;
    alert.textContent = message;
}
