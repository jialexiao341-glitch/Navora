/* Inbox list, in-place reader, and read state from the scheduler ledger. */

let inboxOffset = 0;
let inboxRequest = 0;
let inboxFilter = 'all';
let inboxCurrentItem = null;
let inboxReaderRequest = 0;
let inboxItems = new Map();
const inboxReadPending = new Set();

const inboxElement = id => document.getElementById(id);
const inboxSources = {
    github_release: ['fa-code-branch', 'task_action_github_release'],
    feed_watch: ['fa-rss', 'task_action_feed_watch'],
    system_connectors: ['fa-database', 'inbox_src_system_connectors'],
    system_dreaming: ['fa-brain', 'inbox_src_system_dreaming'],
    system_review: ['fa-book-open', 'inbox_src_system_review'],
};

function inboxStatus(id, key = '') {
    const status = inboxElement(id);
    status.textContent = key ? t(key) : '';
    status.hidden = !key;
}

async function loadInbox(append = false, quiet = false) {
    const token = ++inboxRequest;
    const more = inboxElement('inbox-more');
    const offset = append ? inboxOffset : 0;
    more.disabled = true;
    if (!quiet) inboxStatus('inbox-status', 'inbox_loading');
    try {
        const query = new URLSearchParams({ agent_id: '', offset, unread: inboxFilter === 'unread' ? '1' : '' });
        const res = await fetch(`/api/scheduler/inbox?${query}`);
        const payload = await res.json();
        if (!res.ok || payload.status !== 'success') throw new Error('inbox');
        if (token !== inboxRequest) return;
        if (!append) inboxItems = new Map();
        for (const item of payload.items) inboxItems.set(item.run_id, item);
        inboxOffset = offset + payload.items.length;
        more.hidden = !payload.has_more;
        renderInboxList();
        inboxStatus('inbox-status', inboxOffset ? '' : inboxFilter === 'unread' ? 'inbox_unread_empty' : 'inbox_empty');
    } catch (_) {
        if (token === inboxRequest) inboxStatus('inbox-status', 'inbox_error');
    } finally {
        if (token === inboxRequest) more.disabled = false;
    }
}

function inboxRowTime(seconds) {
    if (!seconds) return '';
    const date = new Date(seconds * 1000);
    const now = new Date();
    if (date.toDateString() === now.toDateString()) {
        return date.toLocaleTimeString(currentLang, { hour: '2-digit', minute: '2-digit' });
    }
    const format = { month: 'short', day: 'numeric' };
    if (date.getFullYear() !== now.getFullYear()) format.year = 'numeric';
    return date.toLocaleDateString(currentLang, format);
}

function renderInboxList() {
    const list = inboxElement('inbox-items');
    const focusedId = list.contains(document.activeElement) ? document.activeElement.dataset.runId : null;
    list.replaceChildren(...Array.from(inboxItems.values(), renderInboxRow));
    if (focusedId) {
        Array.from(list.querySelectorAll('[data-run-id]'))
            .find(row => row.dataset.runId === focusedId)?.focus({ preventScroll: true });
    }
}

function renderInboxRow(item) {
    const extras = item.extras || {};
    const [icon] = inboxSources[extras.action_type] || ['fa-bell', 'inbox_reminder'];
    const unread = !extras.inbox_read;
    const title = extras.task_name || t('inbox_reminder');
    const preview = firstLineSnippet(extras.output_preview || '');
    const li = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'inbox-row';
    button.dataset.runId = item.run_id;
    button.dataset.unread = String(unread);
    if (inboxCurrentItem?.run_id === item.run_id) button.setAttribute('aria-current', 'true');
    button.setAttribute('aria-label', unread ? `${t('inbox_filter_unread')} · ${title}` : title);
    button.innerHTML = `
        <span class="inbox-row-icon"><i class="fas ${icon}" aria-hidden="true"></i></span>
        <span class="min-w-0">
            <span class="inbox-row-title">${escapeHtml(title)}</span>
            ${preview ? `<span class="inbox-row-preview">${escapeHtml(preview)}</span>` : ''}
        </span>
        <span class="inbox-row-meta">
            <time>${escapeHtml(inboxRowTime(item.ended_at))}</time>
            ${unread ? '<span class="inbox-dot" aria-hidden="true"></span>' : ''}
        </span>`;
    button.addEventListener('click', () => selectInboxItem(item));
    li.appendChild(button);
    return li;
}

async function selectInboxItem(item) {
    const token = ++inboxReaderRequest;
    inboxCurrentItem = item;
    const extras = item.extras || {};
    const [, source] = inboxSources[extras.action_type] || ['', 'inbox_reminder'];
    const preview = extras.output_preview || '';
    const title = inboxElement('inbox-message-title');
    const feishu = inboxElement('inbox-message-feishu');
    const body = inboxElement('inbox-message-body');

    title.textContent = extras.task_name || t('inbox_reminder');
    inboxElement('inbox-message-source').textContent = t(source);
    inboxElement('inbox-message-time').textContent = formatRunTime(item.ended_at);
    feishu.textContent = extras.feishu_mirror_status ? t('inbox_feishu_' + extras.feishu_mirror_status) : '';
    feishu.hidden = !feishu.textContent;
    inboxElement('inbox-open-task').hidden = !item.task_id;
    inboxElement('inbox-open-chat').hidden = !item.session_id || extras.channel_type !== 'web';
    inboxElement('inbox-layout').classList.add('inbox-has-selection');
    inboxElement('inbox-reader-empty').hidden = true;
    inboxElement('inbox-reader-content').hidden = false;
    inboxStatus('inbox-reader-status');
    inboxStatus('inbox-original-status', 'inbox_original_loading');
    body.replaceChildren();
    body.closest('.inbox-reader').scrollTop = 0;
    renderInboxList();
    if (inboxElement('inbox-back').getClientRects().length || (inboxFilter === 'unread' && !extras.inbox_read)) {
        title.focus({ preventScroll: true });
    }
    if (!extras.inbox_read) markInboxItemRead(item);

    let original;
    let requestFailed = false;
    try {
        const res = await fetch(`/api/scheduler/runs/detail?run_id=${encodeURIComponent(item.run_id)}`);
        const data = await res.json();
        if (!res.ok || data.status !== 'success') throw new Error('inbox');
        original = data.run?.full_output;
    } catch (_) {
        requestFailed = true;
    }
    if (token !== inboxReaderRequest) return;
    const hasOriginal = typeof original === 'string';
    body.innerHTML = renderMarkdown(hasOriginal ? original : preview);
    inboxStatus('inbox-original-status',
        hasOriginal ? '' : requestFailed ? 'inbox_original_failed' : 'inbox_original_missing');
}

function closeInboxReader(restoreFocus = false) {
    const runId = inboxCurrentItem?.run_id;
    ++inboxReaderRequest;
    inboxCurrentItem = null;
    inboxElement('inbox-layout').classList.remove('inbox-has-selection');
    inboxElement('inbox-reader-empty').hidden = false;
    inboxElement('inbox-reader-content').hidden = true;
    renderInboxList();
    if (restoreFocus) {
        const row = Array.from(inboxElement('inbox-items').querySelectorAll('[data-run-id]'))
            .find(button => button.dataset.runId === runId);
        (row || document.querySelector('[data-inbox-filter][aria-pressed="true"]'))?.focus();
    }
}

async function markInboxItemRead(item) {
    const runId = item.run_id;
    if (inboxReadPending.has(runId)) return;
    inboxReadPending.add(runId);
    try {
        const res = await fetch('/api/scheduler/inbox/read?agent_id=', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ run_id: runId }),
        });
        if (!res.ok || (await res.json()).status !== 'success') throw new Error('inbox');
        item.extras = { ...item.extras, inbox_read: true };
        const inList = inboxItems.get(runId);
        if (inList) inList.extras = { ...inList.extras, inbox_read: true };
        if (inboxFilter === 'unread') loadInbox(false, true);
        else renderInboxList();
    } catch (_) {
        if (inboxCurrentItem?.run_id === runId) inboxStatus('inbox-reader-status', 'inbox_error');
    } finally {
        inboxReadPending.delete(runId);
    }
}

async function openInboxTask(taskId) {
    if (!taskId) return;
    if (String(taskId).startsWith('sys_')) {
        if (typeof navigateTo === 'function') navigateTo('tasks', 'tasks');
        return;
    }
    try {
        const result = await fetch('/api/scheduler?agent_id=');
        const data = await result.json();
        if (currentView !== 'inbox' || inboxCurrentItem?.task_id !== taskId) return;
        if (!result.ok || data.status !== 'success') throw new Error('inbox');
        const task = data.tasks.find(item => item.id === taskId);
        if (task) openTaskEditModal(task);
        else inboxStatus('inbox-reader-status', 'inbox_task_missing');
    } catch (_) {
        if (inboxCurrentItem?.task_id === taskId) inboxStatus('inbox-reader-status', 'inbox_error');
    }
}

function refreshInboxAfterRuns(runs) {
    if (currentView === 'inbox' && inboxOffset <= 30 &&
        runs.some(run => run.status === 'done' && run.output_preview)) {
        loadInbox(false, true);
    }
}

inboxElement('inbox-refresh')?.addEventListener('click', () => loadInbox());
inboxElement('inbox-more')?.addEventListener('click', () => loadInbox(true));
inboxElement('inbox-back')?.addEventListener('click', () => closeInboxReader(true));
inboxElement('inbox-open-task')?.addEventListener('click', () => openInboxTask(inboxCurrentItem?.task_id));
inboxElement('inbox-open-chat')?.addEventListener('click', () => {
    if (inboxCurrentItem?.session_id) switchSession(inboxCurrentItem.session_id, inboxCurrentItem.agent_id);
});
document.querySelectorAll('[data-inbox-filter]').forEach(button => {
    button.addEventListener('click', () => {
        if (inboxFilter === button.dataset.inboxFilter) return;
        inboxFilter = button.dataset.inboxFilter;
        document.querySelectorAll('[data-inbox-filter]').forEach(filter => {
            filter.setAttribute('aria-pressed', String(filter === button));
        });
        inboxItems.clear();
        inboxOffset = 0;
        closeInboxReader();
        loadInbox();
    });
});
