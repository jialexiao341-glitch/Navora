/* Personal Todos & Automated Daily/Weekly Reviews view.
   Classic script sharing global scope; see channel/web/README.md. */

let todosActiveTab = 'today';
let todosReviewPeriod = 'daily';
let todosDoneExpanded = false;

function _todoPriorityBadge(priority) {
    const p = (priority || 'p1').toUpperCase();
    const cls = p === 'P0'
        ? 'bg-rose-500/15 text-rose-600 dark:text-rose-300'
        : p === 'P1'
            ? 'bg-amber-500/15 text-amber-600 dark:text-amber-300'
            : 'bg-slate-500/15 text-slate-600 dark:text-slate-300';
    return `<span class="px-1.5 py-0.5 rounded text-[11px] font-semibold ${cls}">${escapeHtml(p)}</span>`;
}

function _todoSourceBadge(sourceType) {
    const map = {
        dreaming: { icon: 'fa-moon', label: t('todos_src_dreaming') },
        daily_summary: { icon: 'fa-brain', label: t('todos_src_memory') },
        chat: { icon: 'fa-message', label: t('todos_src_chat') },
        local_folder: { icon: 'fa-folder-open', label: t('sources_type_local') },
        github: { icon: 'fa-code-branch', label: 'GitHub' },
        imap_email: { icon: 'fa-envelope', label: 'Email' },
        manual: { icon: 'fa-pen', label: t('todos_src_manual') },
    };
    const info = map[sourceType] || map.manual;
    return `<span class="inline-flex items-center gap-1 text-[11px] text-slate-400 dark:text-slate-500"><i class="fas ${info.icon} text-[10px]"></i>${escapeHtml(info.label)}</span>`;
}

function _updateTodoBadges(counts) {
    if (!counts) return;
    const todayN = Number(counts.today || 0);
    const inboxN = Number(counts.inbox || 0);
    const doneN = Number(counts.done || 0);
    const todayBadge = document.getElementById('todos-badge-today');
    const inboxBadge = document.getElementById('todos-badge-inbox');
    if (todayBadge) {
        todayBadge.textContent = String(todayN);
        todayBadge.classList.toggle('hidden', todayN <= 0);
    }
    if (inboxBadge) {
        inboxBadge.textContent = String(inboxN);
        inboxBadge.classList.toggle('hidden', inboxN <= 0);
    }
    const statToday = document.getElementById('todos-stat-today');
    const statInbox = document.getElementById('todos-stat-inbox');
    const statDone = document.getElementById('todos-stat-done');
    if (statToday) statToday.textContent = String(todayN);
    if (statInbox) statInbox.textContent = String(inboxN);
    if (statDone) statDone.textContent = String(doneN);
}

function switchTodosTab(tab) {
    const allowed = ['today', 'inbox', 'reviews', 'sources', 'work'];
    const target = allowed.indexOf(tab) !== -1 ? tab : 'today';
    todosActiveTab = target;
    routeNoteTab('todos', target);

    allowed.forEach(name => {
        const btn = document.getElementById('todos-tab-' + name);
        if (!btn) return;
        btn.classList.toggle('is-active', name === target);
    });

    const quickAdd = document.getElementById('todos-quick-add');
    const listPane = document.getElementById('todos-list-pane');
    const reviewsPane = document.getElementById('todos-reviews-pane');
    const sourcesPane = document.getElementById('todos-sources-pane');
    const workPane = document.getElementById('todos-work-pane');
    const isList = target === 'today' || target === 'inbox';
    if (quickAdd) quickAdd.classList.toggle('hidden', !isList);
    if (listPane) listPane.classList.toggle('hidden', !isList);
    if (reviewsPane) reviewsPane.classList.toggle('hidden', target !== 'reviews');
    if (sourcesPane) sourcesPane.classList.toggle('hidden', target !== 'sources');
    if (workPane) workPane.classList.toggle('hidden', target !== 'work');

    if (target === 'reviews') {
        loadReviewsList();
        loadWorkQuota(false);
    } else if (target === 'sources') {
        loadConnectorsView();
        loadSideReviewPreview();
        loadWorkQuota(false);
    } else if (target === 'work') {
        loadWorkView();
        loadSideReviewPreview();
    } else {
        loadTodosList(target);
        loadSideReviewPreview();
        loadWorkQuota(false);
    }
}

function loadTodosView(tab) {
    switchTodosTab(tab || todosActiveTab || 'today');
}

function refreshTodosView() {
    const refreshBtn = document.getElementById('todos-refresh-btn');
    if (refreshBtn) {
        refreshBtn.classList.remove('todos-spin-once');
        void refreshBtn.offsetWidth;
        refreshBtn.classList.add('todos-spin-once');
    }
    if (todosActiveTab === 'reviews') loadReviewsList();
    else if (todosActiveTab === 'sources') loadConnectorsView();
    else if (todosActiveTab === 'work') loadWorkView();
    else {
        loadTodosList(todosActiveTab);
        loadSideReviewPreview();
    }
}

function _renderTodoCard(item) {
    const isDone = item.status === 'done';
    const isInbox = item.status === 'inbox';
    const isRunning = item.status === 'in_progress';
    const attachments = Array.isArray(item.attachments) ? item.attachments : [];
    const attHtml = attachments.map(att =>
        `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 dark:bg-white/10 text-[11px] text-slate-600 dark:text-slate-300"><i class="fas fa-paperclip text-[10px]"></i>${escapeHtml(att)}</span>`
    ).join('');
    const dueHtml = item.due_at
        ? `<span class="inline-flex items-center gap-1 text-xs text-amber-600 dark:text-amber-300"><i class="fas fa-clock text-[10px]"></i>${escapeHtml(item.due_at.replace('T', ' '))}</span>`
        : '';
    const runningHtml = isRunning
        ? `<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] bg-primary-500/15 text-primary-600 dark:text-primary-300"><i class="fas fa-spinner fa-spin text-[10px]"></i>${escapeHtml(t('todos_status_running'))}</span>`
        : '';

    const actions = [];
    if (isInbox) {
        actions.push(
            `<button type="button" onclick="confirmInboxTodo('${escapeHtml(item.id)}')" class="px-2.5 py-1 rounded-lg text-xs font-medium bg-primary-500/15 text-primary-600 dark:text-primary-300 hover:bg-primary-500/25 cursor-pointer">${escapeHtml(t('todos_accept_today'))}</button>`
        );
    }
    if (!isDone) {
        if (item.session_id) {
            actions.push(
                `<button type="button" onclick="openTodoSession('${escapeHtml(item.session_id)}', '${escapeHtml(item.agent_id || '')}')" class="px-2.5 py-1 rounded-lg text-xs font-medium border border-slate-200 dark:border-white/10 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-white/5 cursor-pointer inline-flex items-center gap-1"><i class="fas fa-message text-[10px]"></i>${escapeHtml(t('todos_open_chat'))}</button>`
            );
            actions.push(
                `<button type="button" onclick="navigateTo('artifacts')" class="px-2.5 py-1 rounded-lg text-xs font-medium border border-slate-200 dark:border-white/10 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-white/5 cursor-pointer inline-flex items-center gap-1"><i class="fas fa-layer-group text-[10px]"></i>${escapeHtml(t('todos_open_artifacts'))}</button>`
            );
        } else {
            actions.push(
                `<button type="button" onclick="launchWorkFromTodo('${escapeHtml(item.id)}')" class="todos-btn-anim px-2.5 py-1 rounded-lg text-xs font-medium bg-indigo-500 hover:bg-indigo-600 text-white cursor-pointer inline-flex items-center gap-1"><i class="fas fa-gears text-[10px]"></i>${escapeHtml(t('todos_tab_work'))}</button>`
            );
            actions.push(
                `<button type="button" onclick="dispatchTodoToWork('${escapeHtml(item.id)}')" title="${escapeHtml(t('todos_dispatch_tip'))}" class="todos-btn-anim px-2.5 py-1 rounded-lg text-xs font-medium bg-primary-500 hover:bg-primary-600 text-white cursor-pointer inline-flex items-center gap-1"><i class="fas fa-paper-plane text-[10px]"></i>${escapeHtml(t('todos_dispatch_btn'))}</button>`
            );
        }
    }
    actions.push(
        `<button type="button" onclick="deleteTodoItem('${escapeHtml(item.id)}')" class="p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-500/10 cursor-pointer transition-colors" title="${escapeHtml(t('todos_delete'))}"><i class="fas fa-trash text-xs"></i></button>`
    );

    return `
        <div class="todo-card todos-fade-in" data-priority="${escapeHtml((item.priority || 'p1').toLowerCase())}">
            <button type="button" onclick="toggleTodoDone('${escapeHtml(item.id)}', ${isDone ? 'false' : 'true'})"
                    class="todo-check-btn mt-0.5 w-5 h-5 rounded-full border ${isDone ? 'bg-emerald-500 border-emerald-500 text-white' : 'border-slate-300 dark:border-slate-600 hover:border-primary-500'} flex items-center justify-center shrink-0 cursor-pointer">
                ${isDone ? '<i class="fas fa-check text-[10px]"></i>' : ''}
            </button>
            <div class="flex-1 min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                    <span class="text-sm font-medium ${isDone ? 'line-through text-slate-400' : 'text-slate-800 dark:text-slate-100'}">${escapeHtml(item.title)}</span>
                    ${_todoPriorityBadge(item.priority)}
                    ${runningHtml}
                </div>
                ${item.source_excerpt ? `<p class="text-xs text-slate-500 dark:text-slate-400 mt-1 line-clamp-2">${escapeHtml(item.source_excerpt)}</p>` : ''}
                <div class="flex flex-wrap items-center gap-3 mt-2">
                    ${dueHtml}
                    ${_todoSourceBadge(item.source_type)}
                    ${attHtml}
                </div>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">${actions.join('')}</div>
        </div>
    `;
}

function loadTodosList(scope) {
    const listEl = document.getElementById('todos-list');
    const emptyEl = document.getElementById('todos-empty');
    const emptyTextEl = document.getElementById('todos-empty-text');
    const doneSection = document.getElementById('todos-done-section');
    const doneList = document.getElementById('todos-done-list');
    const doneCount = document.getElementById('todos-done-count');
    if (!listEl) return;

    fetch(`/api/todos?scope=${encodeURIComponent(scope || 'today')}`)
        .then(r => r.json())
        .then(data => {
            if (!data || data.status !== 'success') return;
            _updateTodoBadges(data.counts);
            const items = data.todos || [];
            if (!items.length) {
                listEl.innerHTML = '';
                if (emptyEl) {
                    emptyEl.classList.remove('hidden');
                    emptyEl.classList.add('flex');
                }
                if (emptyTextEl) {
                    emptyTextEl.textContent = scope === 'inbox' ? t('todos_empty_inbox') : t('todos_empty_today');
                }
            } else {
                if (emptyEl) {
                    emptyEl.classList.add('hidden');
                    emptyEl.classList.remove('flex');
                }
                listEl.innerHTML = items.map(_renderTodoCard).join('');
            }
        })
        .catch(() => {});

    if (scope === 'today' && doneSection && doneList && doneCount) {
        fetch('/api/todos?scope=done&limit=30')
            .then(r => r.json())
            .then(data => {
                const doneItems = (data && data.status === 'success' && Array.isArray(data.todos)) ? data.todos : [];
                doneCount.textContent = `(${doneItems.length})`;
                doneSection.classList.toggle('hidden', doneItems.length === 0);
                doneList.innerHTML = doneItems.map(_renderTodoCard).join('');
            })
            .catch(() => {});
    } else if (doneSection) {
        doneSection.classList.add('hidden');
    }
}

function toggleDoneTodos() {
    todosDoneExpanded = !todosDoneExpanded;
    const list = document.getElementById('todos-done-list');
    const chev = document.getElementById('todos-done-chevron');
    if (list) list.classList.toggle('hidden', !todosDoneExpanded);
    if (chev) {
        chev.classList.toggle('fa-chevron-right', !todosDoneExpanded);
        chev.classList.toggle('fa-chevron-down', todosDoneExpanded);
    }
}

function submitQuickTodo(event) {
    event.preventDefault();
    const titleEl = document.getElementById('todo-new-title');
    const prioEl = document.getElementById('todo-new-priority');
    const dueEl = document.getElementById('todo-new-due');
    if (!titleEl) return;
    const title = titleEl.value.trim();
    if (!title) return;

    const payload = {
        title: title,
        priority: prioEl ? prioEl.value : 'p1',
        status: todosActiveTab === 'inbox' ? 'inbox' : 'today',
        due_at: dueEl && dueEl.value ? dueEl.value : null,
        source_type: 'manual',
    };
    fetch('/api/todos', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
    })
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                titleEl.value = '';
                if (dueEl) dueEl.value = '';
                loadTodosList(todosActiveTab);
            }
        })
        .catch(() => {});
}

function toggleTodoDone(todoId, done) {
    fetch('/api/todos/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: todoId, status: done ? 'done' : 'today' }),
    })
        .then(r => r.json())
        .then(() => loadTodosList(todosActiveTab))
        .catch(() => {});
}

function confirmInboxTodo(todoId) {
    fetch('/api/todos/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: todoId, status: 'today' }),
    })
        .then(r => r.json())
        .then(() => loadTodosList(todosActiveTab))
        .catch(() => {});
}

function deleteTodoItem(todoId) {
    fetch('/api/todos/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: todoId }),
    })
        .then(r => r.json())
        .then(() => loadTodosList(todosActiveTab))
        .catch(() => {});
}

function openTodoSession(sid, agentId) {
    if (!sid) return;
    navigateTo('chat');
    if (typeof switchSession === 'function') switchSession(sid, agentId || undefined);
}

function dispatchTodoToWork(todoId) {
    fetch('/api/todos/dispatch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: todoId }),
    })
        .then(r => r.json())
        .then(data => {
            if (!data || data.status !== 'success') return;
            _updateTodoBadges(data.counts);
            navigateTo('chat');
            if (typeof switchSession === 'function' && data.session_id) {
                switchSession(data.session_id, data.agent_id || undefined);
            }
            const input = document.getElementById('chat-input');
            if (input && data.prompt) {
                input.value = data.prompt;
                if (typeof sendMessage === 'function') {
                    setTimeout(() => sendMessage(), 80);
                }
            }
        })
        .catch(() => {});
}

function setReviewPeriodFilter(period) {
    todosReviewPeriod = period === 'weekly' ? 'weekly' : 'daily';
    const dBtn = document.getElementById('reviews-filter-daily');
    const wBtn = document.getElementById('reviews-filter-weekly');
    if (dBtn && wBtn) {
        const isDaily = todosReviewPeriod === 'daily';
        dBtn.className = isDaily
            ? 'px-3 py-1.5 rounded-md text-xs font-medium cursor-pointer bg-panel text-slate-800 dark:text-slate-100 shadow-sm'
            : 'px-3 py-1.5 rounded-md text-xs font-medium cursor-pointer text-slate-500 dark:text-slate-400';
        wBtn.className = !isDaily
            ? 'px-3 py-1.5 rounded-md text-xs font-medium cursor-pointer bg-panel text-slate-800 dark:text-slate-100 shadow-sm'
            : 'px-3 py-1.5 rounded-md text-xs font-medium cursor-pointer text-slate-500 dark:text-slate-400';
    }
    loadReviewsList();
}

function _renderReviewCard(rev) {
    const progress = Array.isArray(rev.progress) ? rev.progress : [];
    const nextSteps = Array.isArray(rev.next_steps) ? rev.next_steps : [];
    const stats = rev.stats || {};
    return `
        <article class="p-4 rounded-xl bg-panel border border-slate-200 dark:border-white/10">
            <header class="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-100 dark:border-white/10">
                <div class="flex items-center gap-2">
                    <span class="font-semibold text-sm text-slate-800 dark:text-slate-100">${escapeHtml(rev.title)}</span>
                    <span class="text-xs text-slate-400">${escapeHtml(rev.date_range || rev.period_key)}</span>
                </div>
                <span class="text-[11px] text-slate-400">
                    ${escapeHtml(t('reviews_stats_fmt').replace('{done}', String(stats.completed_count || 0)).replace('{pending}', String(stats.pending_count || 0)))}
                </span>
            </header>
            <div class="grid md:grid-cols-2 gap-4 pt-3">
                <div>
                    <h4 class="text-xs font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 mb-2">${escapeHtml(t('reviews_progress'))}</h4>
                    <ul class="space-y-1.5 text-sm text-slate-700 dark:text-slate-200">
                        ${progress.map(p => `<li class="flex items-start gap-2"><i class="fas fa-circle-check text-emerald-500 text-xs mt-1 shrink-0"></i><span>${escapeHtml(p)}</span></li>`).join('')}
                    </ul>
                </div>
                <div>
                    <h4 class="text-xs font-semibold uppercase tracking-wider text-primary-600 dark:text-primary-400 mb-2">${escapeHtml(t('reviews_next_steps'))}</h4>
                    <ul class="space-y-1.5 text-sm text-slate-700 dark:text-slate-200">
                        ${nextSteps.map(n => `<li class="flex items-start gap-2"><i class="fas fa-arrow-right text-primary-500 text-xs mt-1 shrink-0"></i><span>${escapeHtml(n)}</span></li>`).join('')}
                    </ul>
                </div>
            </div>
        </article>
    `;
}

function loadReviewsList() {
    const listEl = document.getElementById('reviews-list');
    const emptyEl = document.getElementById('reviews-empty');
    if (!listEl) return;
    fetch(`/api/reviews?period_type=${encodeURIComponent(todosReviewPeriod)}&limit=20`)
        .then(r => r.json())
        .then(data => {
            const reviews = (data && data.status === 'success' && Array.isArray(data.reviews)) ? data.reviews : [];
            if (!reviews.length) {
                listEl.innerHTML = '';
                if (emptyEl) {
                    emptyEl.classList.remove('hidden');
                    emptyEl.classList.add('flex');
                }
            } else {
                if (emptyEl) {
                    emptyEl.classList.add('hidden');
                    emptyEl.classList.remove('flex');
                }
                listEl.innerHTML = reviews.map(_renderReviewCard).join('');
            }
        })
        .catch(() => {});
}

function loadSideReviewPreview() {
    const box = document.getElementById('todos-side-review');
    if (!box) return;
    fetch('/api/reviews?limit=2')
        .then(r => r.json())
        .then(data => {
            const reviews = (data && data.status === 'success' && Array.isArray(data.reviews)) ? data.reviews : [];
            if (!reviews.length) {
                box.innerHTML = `
                    <div class="todos-side-card text-center py-8">
                        <div class="w-10 h-10 rounded-xl bg-indigo-50 dark:bg-indigo-900/20 flex items-center justify-center mx-auto mb-2.5">
                            <i class="fas fa-calendar-check text-indigo-400 text-sm"></i>
                        </div>
                        <p class="text-xs font-medium text-slate-700 dark:text-slate-200">${escapeHtml(t('reviews_empty'))}</p>
                        <p class="text-[11px] text-slate-400 mt-1 leading-relaxed">${escapeHtml(t('reviews_empty_hint'))}</p>
                    </div>
                `;
                return;
            }
            const rev = reviews[0];
            const progress = Array.isArray(rev.progress) ? rev.progress.slice(0, 4) : [];
            const nextSteps = Array.isArray(rev.next_steps) ? rev.next_steps.slice(0, 4) : [];
            box.innerHTML = `
                <div class="todos-side-card space-y-3">
                    <div class="flex items-center justify-between gap-2 pb-2 border-b border-slate-100 dark:border-white/10">
                        <span class="text-xs font-semibold text-slate-800 dark:text-slate-100">${escapeHtml(rev.title)}</span>
                        <span class="text-[11px] text-slate-400">${escapeHtml(rev.date_range || rev.period_key)}</span>
                    </div>
                    <div>
                        <h4 class="text-[11px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 mb-1.5">${escapeHtml(t('reviews_progress'))}</h4>
                        <ul class="space-y-1.5 text-xs text-slate-600 dark:text-slate-300">
                            ${progress.map(p => `<li class="flex items-start gap-1.5"><i class="fas fa-circle-check text-emerald-500 text-[10px] mt-0.5 shrink-0"></i><span>${escapeHtml(p)}</span></li>`).join('')}
                        </ul>
                    </div>
                    <div class="pt-2 border-t border-slate-100 dark:border-white/10">
                        <h4 class="text-[11px] font-semibold uppercase tracking-wider text-primary-600 dark:text-primary-400 mb-1.5">${escapeHtml(t('reviews_next_steps'))}</h4>
                        <ul class="space-y-1.5 text-xs text-slate-600 dark:text-slate-300">
                            ${nextSteps.map(n => `<li class="flex items-start gap-1.5"><i class="fas fa-arrow-right text-primary-500 text-[10px] mt-0.5 shrink-0"></i><span>${escapeHtml(n)}</span></li>`).join('')}
                        </ul>
                    </div>
                </div>
            `;
        })
        .catch(() => {});
}

function generateCurrentReview(triggerBtn) {
    const btn = triggerBtn || document.getElementById('reviews-generate-btn');
    const origHtml = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<i class="fas fa-spinner fa-spin text-[11px] mr-1"></i>${escapeHtml(t('reviews_generating'))}`;
    }
    fetch('/api/reviews/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ period_type: todosReviewPeriod }),
    })
        .then(r => r.json())
        .then(() => {
            loadReviewsList();
            loadSideReviewPreview();
            if (btn) {
                btn.classList.add('todos-btn-success');
                btn.innerHTML = `<i class="fas fa-check text-[11px] mr-1"></i>${escapeHtml(t('reviews_generated'))}`;
                setTimeout(() => {
                    btn.classList.remove('todos-btn-success');
                    btn.innerHTML = origHtml;
                }, 1400);
            }
        })
        .catch(() => {
            if (btn) btn.innerHTML = origHtml;
        })
        .finally(() => { if (btn) btn.disabled = false; });
}

let todoReminderPollStarted = false;
let workPollTimer = null;

function _formatTokenCount(n) {
    const num = Number(n || 0);
    if (num >= 1000000) return (num / 1000000).toFixed(2) + 'M';
    if (num >= 1000) return (num / 1000).toFixed(1) + 'k';
    return String(num);
}

function _renderQuotaRing(pct) {
    const val = Math.max(0, Math.min(100, Number(pct || 0)));
    const r = 8.5;
    const c = 2 * Math.PI * r;
    const offset = c * (1 - val / 100);
    const stroke = val >= 50 ? '#22c55e' : val >= 20 ? '#f59e0b' : '#f43f5e';
    return `
        <svg width="22" height="22" viewBox="0 0 22 22" class="shrink-0 -rotate-90" aria-hidden="true">
            <circle cx="11" cy="11" r="${r}" fill="none" stroke="currentColor" stroke-opacity="0.14" stroke-width="2.4"></circle>
            <circle cx="11" cy="11" r="${r}" fill="none" stroke="${stroke}" stroke-width="2.4" stroke-linecap="round"
                    stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"
                    style="transition: stroke-dashoffset .45s cubic-bezier(.22,1,.36,1);"></circle>
        </svg>
    `;
}

const _QUOTA_COLLAPSE_KEY = 'cow_quota_cards_collapsed';

function _getQuotaCollapsedMap() {
    try {
        return JSON.parse(localStorage.getItem(_QUOTA_COLLAPSE_KEY) || '{}') || {};
    } catch (_) {
        return {};
    }
}

function toggleQuotaModelCard(modelKey) {
    const map = _getQuotaCollapsedMap();
    const next = !map[modelKey];
    map[modelKey] = next;
    try { localStorage.setItem(_QUOTA_COLLAPSE_KEY, JSON.stringify(map)); } catch (_) {}
    const body = document.getElementById('quota-card-body-' + modelKey);
    const chev = document.getElementById('quota-card-chev-' + modelKey);
    if (body) body.classList.toggle('hidden', next);
    if (chev) chev.style.transform = next ? 'rotate(-90deg)' : 'rotate(0deg)';
}

function _renderModelUsageColumn(usage) {
    const u = usage || {};
    return `
        <div class="pl-2.5 border-l border-slate-100 dark:border-white/10 space-y-1.5 text-[11px] tabular-nums">
            <div class="flex items-center justify-between gap-1">
                <span class="text-slate-400">${escapeHtml(t('work_usage_in'))}</span>
                <strong class="text-slate-700 dark:text-slate-200 font-medium">${_formatTokenCount(u.input_tokens)}</strong>
            </div>
            <div class="flex items-center justify-between gap-1">
                <span class="text-slate-400">${escapeHtml(t('work_usage_out'))}</span>
                <strong class="text-slate-700 dark:text-slate-200 font-medium">${_formatTokenCount(u.output_tokens)}</strong>
            </div>
            <div class="flex items-center justify-between gap-1">
                <span class="text-slate-400">${escapeHtml(t('work_usage_cache_hit'))}</span>
                <strong class="text-emerald-600 dark:text-emerald-400 font-semibold">${Number(u.cache_hit_rate || 0).toFixed(1)}%</strong>
            </div>
            <div class="flex items-center justify-between gap-1 pt-1 border-t border-slate-100 dark:border-white/5">
                <span class="text-slate-400">Token</span>
                <strong class="text-slate-700 dark:text-slate-200 font-semibold">${_formatTokenCount(u.total_tokens)}</strong>
            </div>
        </div>
    `;
}

function _renderPinQuotaCard(modelKey, title, isOnline, leftHtml, usage, collapsedMap) {
    const collapsed = !!collapsedMap[modelKey];
    return `
        <section class="todos-side-card !p-0 overflow-hidden">
            <button type="button" onclick="toggleQuotaModelCard('${escapeHtml(modelKey)}')"
                    class="w-full px-3.5 py-2.5 flex items-center justify-between gap-2 hover:bg-slate-50/70 dark:hover:bg-white/5 transition-colors cursor-pointer">
                <div class="flex items-center gap-2 min-w-0">
                    <span class="w-2 h-2 rounded-full shrink-0 ${isOnline ? 'bg-emerald-500' : 'bg-slate-400'}"></span>
                    <span class="text-xs font-semibold text-slate-800 dark:text-slate-100 truncate">${escapeHtml(title)}</span>
                </div>
                <i id="quota-card-chev-${escapeHtml(modelKey)}" class="fas fa-chevron-down text-[10px] text-slate-400 transition-transform duration-150"
                   style="transform:${collapsed ? 'rotate(-90deg)' : 'rotate(0deg)'}"></i>
            </button>
            <div id="quota-card-body-${escapeHtml(modelKey)}" class="${collapsed ? 'hidden ' : ''}px-3.5 pb-3 pt-2 border-t border-slate-100 dark:border-white/10">
                <div class="grid grid-cols-12 gap-2.5 items-start">
                    <div class="col-span-7 min-w-0 space-y-2">${leftHtml}</div>
                    <div class="col-span-5 min-w-0">${_renderModelUsageColumn(usage)}</div>
                </div>
            </div>
        </section>
    `;
}

function loadWorkQuota(forceRefresh) {
    const bodyEl = document.getElementById('work-quota-body');
    const refreshBtn = document.getElementById('work-quota-refresh-btn');
    if (!bodyEl) return;

    if (refreshBtn) {
        refreshBtn.classList.remove('todos-spin-once');
        void refreshBtn.offsetWidth;
        refreshBtn.classList.add('todos-spin-once');
    }

    const url = forceRefresh ? '/api/work/quota?refresh=1' : '/api/work/quota';
    fetch(url)
        .then(r => r.json())
        .then(data => {
            if (!data || data.status !== 'success') return;
            const agy = data.antigravity || data.quota || {};
            const ds = data.deepseek || {};
            const gem = data.gemini_cli || {};
            const collapsedMap = _getQuotaCollapsedMap();

            // Board 1: Antigravity
            const agyGroups = Array.isArray(agy.groups) ? agy.groups : [];
            const agyLeft = (agy.available && agyGroups.length)
                ? agyGroups.map(g => `
                    <div class="space-y-1.5">
                        <div class="text-[10px] font-semibold text-slate-500 dark:text-slate-400 truncate">${escapeHtml(g.name)}</div>
                        ${(g.buckets || []).map(b => `
                            <div class="flex items-center justify-between gap-1.5">
                                <div class="min-w-0">
                                    <div class="text-[11px] text-slate-700 dark:text-slate-200 leading-tight">${escapeHtml(b.label)}</div>
                                    ${b.reset_label ? `<div class="text-[9px] text-slate-400 truncate">${escapeHtml(b.reset_label)}</div>` : ''}
                                </div>
                                <div class="flex items-center gap-1 shrink-0">
                                    <span class="text-[11px] text-slate-600 dark:text-slate-300 tabular-nums">${b.remaining_pct}%</span>
                                    ${_renderQuotaRing(b.remaining_pct)}
                                </div>
                            </div>
                        `).join('')}
                    </div>
                `).join('<div class="my-1.5 border-t border-slate-100 dark:border-white/5"></div>')
                : `<p class="text-[11px] text-slate-400">${escapeHtml(agy.error || t('work_quota_unavailable'))}</p>`;

            // Board 2: DeepSeek
            const balances = Array.isArray(ds.balances) ? ds.balances : [];
            const dsLeft = (ds.available && balances.length)
                ? balances.map(b => `
                    <div class="text-[11px] text-slate-400 truncate">${escapeHtml(ds.model || 'DeepSeek')}</div>
                    <div class="text-lg font-bold text-slate-800 dark:text-slate-100 tabular-nums leading-tight">${escapeHtml(b.symbol || '')}${escapeHtml(b.total_balance)}</div>
                    <div class="text-[10px] text-slate-400 space-y-0.5 tabular-nums">
                        <div>充值 ${escapeHtml(b.symbol || '')}${escapeHtml(b.topped_up_balance)}</div>
                        <div>赠送 ${escapeHtml(b.symbol || '')}${escapeHtml(b.granted_balance)}</div>
                    </div>
                `).join('')
                : `<p class="text-[11px] text-slate-400">${escapeHtml(ds.error || '未获取余额')}</p>`;

            // Board 3: Gemini CLI
            const gemLeft = `
                <div class="text-xs font-medium ${gem.available ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'}">${gem.available ? 'CLI 已就绪' : '未安装'}</div>
                <div class="text-[11px] text-slate-600 dark:text-slate-300">${escapeHtml(gem.auth_mode || '独立日配额')}</div>
                <p class="text-[10px] text-slate-400 leading-snug">${escapeHtml(gem.note || '')}</p>
            `;

            bodyEl.innerHTML = [
                _renderPinQuotaCard('antigravity', 'Antigravity', !!agy.available, agyLeft, agy.usage, collapsedMap),
                _renderPinQuotaCard('deepseek', 'DeepSeek', !!ds.available, dsLeft, ds.usage, collapsedMap),
                _renderPinQuotaCard('gemini_cli', 'Gemini CLI', !!gem.available, gemLeft, gem.usage, collapsedMap),
            ].join('');
        })
        .catch(() => {});
}

function _renderWorkWorkerCard(w) {
    const isMaker = w.role === 'maker';
    const pct = Math.max(0, Math.min(100, Number(w.progress_pct || 0)));
    const barColor = w.status === 'failed'
        ? 'bg-rose-500'
        : w.status === 'done'
            ? 'bg-emerald-500'
            : isMaker ? 'bg-primary-500' : 'bg-indigo-500';
    const roleLabel = isMaker ? '执行者' : '独立核对';
    const hasTokens = Number(w.total_tokens || 0) > 0 || Number(w.input_tokens || 0) > 0;
    const tokenHtml = hasTokens ? `
        <div class="pt-1.5 border-t border-slate-200/70 dark:border-white/5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-slate-400 tabular-nums">
            <span>${escapeHtml(t('work_usage_in'))} ${_formatTokenCount(w.input_tokens)}</span>
            <span>${escapeHtml(t('work_usage_out'))} ${_formatTokenCount(w.output_tokens)}</span>
            <span>${escapeHtml(t('work_usage_cache_hit'))} ${Number(w.cache_hit_rate || 0).toFixed(1)}%</span>
        </div>
    ` : '';
    return `
        <div class="p-3 rounded-lg border border-slate-200 dark:border-white/10 bg-canvas/60 space-y-2">
            <div class="flex items-center justify-between gap-2 text-xs">
                <span class="font-semibold text-slate-700 dark:text-slate-200">${escapeHtml(roleLabel)}</span>
                <span class="px-1.5 py-0.5 rounded text-[10px] font-mono bg-slate-200/70 dark:bg-white/10 text-slate-600 dark:text-slate-300">${escapeHtml(w.engine)}</span>
            </div>
            <div class="w-full h-1.5 rounded-full bg-slate-200 dark:bg-white/10 overflow-hidden">
                <div class="h-full ${barColor} transition-all duration-300" style="width:${pct}%"></div>
            </div>
            <div class="flex items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                <span class="truncate">${escapeHtml(w.output_summary || w.progress_label || w.status)}</span>
                <span class="font-mono shrink-0">${pct}%</span>
            </div>
            ${tokenHtml}
        </div>
    `;
}

function _renderWorkRunCard(run) {
    const statusCls = run.status === 'completed'
        ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300'
        : run.status === 'failed'
            ? 'bg-rose-500/15 text-rose-600 dark:text-rose-300'
            : 'bg-primary-500/15 text-primary-600 dark:text-primary-300';
    const workers = Array.isArray(run.workers) ? run.workers : [];
    const artifacts = Array.isArray(run.artifacts) ? run.artifacts : [];
    const usage = run.usage || {};
    const runUsageHtml = Number(usage.total_tokens || 0) > 0 ? `
        <span class="text-[11px] text-slate-400 tabular-nums">
            ${escapeHtml(t('work_usage_in'))} ${_formatTokenCount(usage.input_tokens)} ·
            ${escapeHtml(t('work_usage_out'))} ${_formatTokenCount(usage.output_tokens)} ·
            ${escapeHtml(t('work_usage_cache_hit'))} ${Number(usage.cache_hit_rate || 0).toFixed(1)}%
        </span>
    ` : '';
    const artHtml = artifacts.map(a =>
        `<a href="${escapeHtml(a.url)}" target="_blank" rel="noopener" class="todos-btn-anim inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-primary-500/10 text-primary-600 dark:text-primary-300 text-xs font-medium hover:bg-primary-500/20"><i class="fas fa-arrow-up-right-from-square text-[10px]"></i>${escapeHtml(t('work_preview_html'))}</a>`
    ).join('');
    return `
        <article class="todos-fade-in p-4 rounded-xl border border-slate-200 dark:border-white/10 bg-panel space-y-3">
            <header class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0">
                    <span class="text-sm font-semibold text-slate-800 dark:text-slate-100 truncate">${escapeHtml(run.title)}</span>
                    <span class="px-2 py-0.5 rounded-full text-[11px] font-medium ${statusCls}">${escapeHtml(run.status)}</span>
                </div>
                <div class="flex items-center gap-2">
                    ${runUsageHtml}${artHtml}
                    <button type="button" onclick="deleteWorkRunItem('${escapeHtml(run.id)}')" title="删除该执行记录"
                            class="p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-500/10 cursor-pointer transition-colors">
                        <i class="fas fa-trash text-xs"></i>
                    </button>
                </div>
            </header>
            <div class="grid md:grid-cols-2 gap-3">
                ${workers.map(_renderWorkWorkerCard).join('')}
            </div>
            ${run.verification_summary ? `<p class="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5"><i class="fas fa-shield-check text-[11px]"></i><span>${escapeHtml(run.verification_summary)}</span></p>` : ''}
        </article>
    `;
}

function loadWorkView() {
    const strip = document.getElementById('work-engines-strip');
    const mcpHint = document.getElementById('work-mcp-hint');
    if (strip) {
        fetch('/api/work/engines')
            .then(r => r.json())
            .then(data => {
                if (!data || data.status !== 'success') return;
                strip.innerHTML = (data.engines || []).map(e => {
                    const dotCls = e.available
                        ? 'bg-emerald-500'
                        : e.desktop_installed
                            ? 'bg-amber-400'
                            : 'bg-slate-400';
                    const textCls = (e.available || e.desktop_installed)
                        ? 'text-slate-700 dark:text-slate-200'
                        : 'text-slate-400 opacity-65';
                    return `
                    <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-white/10 ${textCls}" title="${escapeHtml(e.path || e.command || '')}">
                        <span class="w-2 h-2 rounded-full ${dotCls}"></span>
                        <span>${escapeHtml(e.label)}</span>
                    </span>`;
                }).join('');
                if (mcpHint && data.mcp_command) {
                    mcpHint.textContent = 'MCP: ' + data.mcp_command;
                }
                if (Array.isArray(data.model_options)) {
                    _populateWorkModelSelects(data.model_options);
                }
            })
            .catch(() => {});
    }

    const listEl = document.getElementById('work-runs-list');
    const emptyEl = document.getElementById('work-runs-empty');
    loadWorkQuota(false);
    if (!listEl) return;

    fetch('/api/work/runs?limit=20')
        .then(r => r.json())
        .then(data => {
            const runs = (data && data.status === 'success' && Array.isArray(data.runs)) ? data.runs : [];
            if (!runs.length) {
                listEl.innerHTML = '';
                if (emptyEl) { emptyEl.classList.remove('hidden'); emptyEl.classList.add('flex'); }
            } else {
                if (emptyEl) { emptyEl.classList.add('hidden'); emptyEl.classList.remove('flex'); }
                listEl.innerHTML = runs.map(_renderWorkRunCard).join('');
            }
            const hasActive = runs.some(r => r.status === 'queued' || r.status === 'running' || r.status === 'verifying');
            if (workPollTimer) { clearTimeout(workPollTimer); workPollTimer = null; }
            if (hasActive && todosActiveTab === 'work') {
                workPollTimer = setTimeout(loadWorkView, 1500);
            }
        })
        .catch(() => {});
}

function _populateWorkModelSelects(options) {
    const makerSel = document.getElementById('work-maker-model');
    const checkerSel = document.getElementById('work-checker-model');
    if (!makerSel && !checkerSel) return;

    const groups = [];
    const byGroup = {};
    for (const opt of options) {
        const g = opt.group || '其他';
        if (!byGroup[g]) {
            byGroup[g] = [];
            groups.push(g);
        }
        byGroup[g].push(opt);
    }
    const htmlStr = groups.map(g => `
        <optgroup label="${escapeHtml(g)}">
            ${byGroup[g].map(o => `<option value="${escapeHtml(o.value)}" ${o.available ? '' : 'disabled'}>${escapeHtml(o.label)}${o.available ? '' : ' (未配置)'}</option>`).join('')}
        </optgroup>
    `).join('');

    const availVals = options.filter(o => o.available).map(o => o.value);
    const pickDefault = (saved, preferredList) => {
        if (saved && availVals.includes(saved)) return saved;
        for (const p of preferredList) {
            if (availVals.includes(p)) return p;
        }
        return availVals[0] || 'internal:builtin';
    };

    if (makerSel) {
        const saved = localStorage.getItem('navora_work_maker_model') || '';
        makerSel.innerHTML = htmlStr;
        makerSel.value = pickDefault(saved, ['antigravity_cli:gemini-4-neon-medium', 'deepseek:deepseek-flash', 'deepseek:deepseek-chat', 'internal:builtin']);
    }
    if (checkerSel) {
        const saved = localStorage.getItem('navora_work_checker_model') || '';
        checkerSel.innerHTML = htmlStr;
        checkerSel.value = pickDefault(saved, ['deepseek:deepseek-flash', 'deepseek:deepseek-v4-pro', 'internal:builtin', 'antigravity_cli:gemini-4-carbon-medium']);
    }
}

function saveWorkModelSelection() {
    const makerSel = document.getElementById('work-maker-model');
    const checkerSel = document.getElementById('work-checker-model');
    if (makerSel && makerSel.value) localStorage.setItem('navora_work_maker_model', makerSel.value);
    if (checkerSel && checkerSel.value) localStorage.setItem('navora_work_checker_model', checkerSel.value);
}

function submitWorkRun(event) {
    event.preventDefault();
    const titleEl = document.getElementById('work-title');
    const modeEl = document.getElementById('work-mode');
    const promptEl = document.getElementById('work-prompt');
    const attEl = document.getElementById('work-attachment');
    const makerSel = document.getElementById('work-maker-model');
    const checkerSel = document.getElementById('work-checker-model');
    const btn = document.getElementById('work-start-btn');
    const title = titleEl ? titleEl.value.trim() : '';
    if (!title) return;
    if (btn) btn.disabled = true;

    const attachments = attEl && attEl.value.trim() ? [attEl.value.trim()] : [];
    fetch('/api/work/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            title: title,
            prompt: promptEl ? promptEl.value.trim() : '',
            mode: modeEl ? modeEl.value : 'maker_checker',
            maker_model: makerSel ? makerSel.value : '',
            checker_model: checkerSel ? checkerSel.value : '',
            attachments: attachments,
        }),
    })
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                if (titleEl) titleEl.value = '';
                if (promptEl) promptEl.value = '';
                if (attEl) attEl.value = '';
                loadWorkView();
            }
        })
        .catch(() => {})
        .finally(() => { if (btn) btn.disabled = false; });
}

function launchWorkFromTodo(todoId) {
    const makerModel = localStorage.getItem('navora_work_maker_model') || '';
    const checkerModel = localStorage.getItem('navora_work_checker_model') || '';
    fetch('/api/work/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            todo_id: todoId,
            mode: 'maker_checker',
            maker_model: makerModel,
            checker_model: checkerModel,
        }),
    })
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                switchTodosTab('work');
            }
        })
        .catch(() => {});
}

function deleteWorkRunItem(runId) {
    fetch('/api/work/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: runId }),
    })
        .then(r => r.json())
        .then(() => loadWorkView())
        .catch(() => {});
}

let _audioEnginesCache = null;

function _loadAudioEnginesHint() {
    const hintEl = document.getElementById('conn-audio-engines-hint');
    if (!hintEl) return;
    const render = (data) => {
        if (!data || !data.engines) return;
        const e = data.engines;
        const chips = [];
        if (e.funasr?.installed) chips.push('FunASR ✓');
        if (e.faster_whisper?.installed) chips.push('Whisper ✓');
        if (e.silero_vad?.installed) chips.push('Silero VAD ✓');
        if (e.gemini_native_audio?.installed) chips.push('Gemini ✓');
        hintEl.textContent = chips.length
            ? `${t('audio_engines_ready')}: ${chips.join(' · ')}`
            : t('audio_engines_none');
        hintEl.title = chips.length
            ? chips.join(', ')
            : 'pip install funasr modelscope 或 pip install faster-whisper';
    };
    if (_audioEnginesCache) {
        render(_audioEnginesCache);
        return;
    }
    fetch('/api/audio/engines')
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                _audioEnginesCache = data;
                render(data);
            }
        })
        .catch(() => {});
}

function onConnectorTypeChange() {
    const typeEl = document.getElementById('conn-type');
    const kind = typeEl ? typeEl.value : 'local_folder';
    const localEl = document.getElementById('conn-fields-local');
    const audioModeEl = document.getElementById('conn-fields-audio-mode');
    const ghEl = document.getElementById('conn-fields-github');
    const imapEl = document.getElementById('conn-fields-imap');
    const notionEl = document.getElementById('conn-fields-notion');
    const feishuEl = document.getElementById('conn-fields-feishu');
    const isLocalPath = kind === 'local_folder' || kind === 'local_audio';
    if (localEl) localEl.classList.toggle('hidden', !isLocalPath);
    if (audioModeEl) audioModeEl.classList.toggle('hidden', kind !== 'local_audio');
    if (kind === 'local_audio') _loadAudioEnginesHint();
    if (ghEl) ghEl.classList.toggle('hidden', kind !== 'github');
    if (imapEl) imapEl.classList.toggle('hidden', kind !== 'imap_email');
    if (notionEl) notionEl.classList.toggle('hidden', kind !== 'notion');
    if (feishuEl) feishuEl.classList.toggle('hidden', kind !== 'feishu');
}

function submitNewConnector(event) {
    event.preventDefault();
    const typeEl = document.getElementById('conn-type');
    const nameEl = document.getElementById('conn-name');
    const intervalEl = document.getElementById('conn-interval');
    const statusEl = document.getElementById('conn-form-status');
    const kind = typeEl ? typeEl.value : 'local_folder';
    const name = nameEl ? nameEl.value.trim() : '';
    if (!name) return;

    const config = {};
    if (kind === 'local_folder' || kind === 'local_audio') {
        config.path = (document.getElementById('conn-local-path')?.value || '').trim();
        if (kind === 'local_audio') {
            config.audio_mode = (document.getElementById('conn-audio-mode')?.value || 'local').trim();
        }
    } else if (kind === 'github') {
        config.repos = (document.getElementById('conn-gh-repos')?.value || '').trim();
        config.token = (document.getElementById('conn-gh-token')?.value || '').trim();
    } else if (kind === 'imap_email') {
        config.host = (document.getElementById('conn-imap-host')?.value || '').trim();
        config.username = (document.getElementById('conn-imap-user')?.value || '').trim();
        config.password = (document.getElementById('conn-imap-pass')?.value || '').trim();
    } else if (kind === 'notion') {
        config.token = (document.getElementById('conn-notion-token')?.value || '').trim();
        config.query = (document.getElementById('conn-notion-query')?.value || '').trim();
    } else if (kind === 'feishu') {
        config.app_id = (document.getElementById('conn-feishu-app-id')?.value || '').trim();
        config.app_secret = (document.getElementById('conn-feishu-app-secret')?.value || '').trim();
        config.chat_ids = (document.getElementById('conn-feishu-chats')?.value || '').trim();
        config.doc_tokens = (document.getElementById('conn-feishu-docs')?.value || '').trim();
    }

    fetch('/api/connectors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            connector_type: kind,
            name: name,
            sync_interval_minutes: Number(intervalEl?.value || 30),
            config: config,
        }),
    })
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                if (nameEl) nameEl.value = '';
                [
                    'conn-local-path', 'conn-gh-repos', 'conn-gh-token',
                    'conn-imap-host', 'conn-imap-user', 'conn-imap-pass',
                    'conn-notion-token', 'conn-notion-query',
                    'conn-feishu-app-id', 'conn-feishu-app-secret',
                    'conn-feishu-chats', 'conn-feishu-docs',
                ].forEach(id => {
                    const el = document.getElementById(id);
                    if (el) el.value = '';
                });
                if (statusEl) statusEl.textContent = t('sources_added');
                loadConnectorsView();
            } else if (statusEl) {
                statusEl.textContent = (data && data.message) || 'Error';
            }
        })
        .catch(() => {});
}

function _renderConnectorCard(c) {
    const icon = c.connector_type === 'github'
        ? 'fa-code-branch'
        : c.connector_type === 'imap_email'
            ? 'fa-envelope'
            : c.connector_type === 'local_audio'
                ? 'fa-microphone-lines'
                : c.connector_type === 'notion'
                    ? 'fa-book-open'
                    : c.connector_type === 'feishu'
                        ? 'fa-comments'
                        : 'fa-folder-open';
    const statusCls = c.last_status === 'error'
        ? 'bg-rose-500/15 text-rose-600 dark:text-rose-300'
        : c.last_status === 'ok'
            ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-300'
            : 'bg-slate-500/15 text-slate-500';
    const audioModeLabels = {
        local: t('audio_mode_short_local'),
        cloud_gemini: t('audio_mode_short_cloud'),
        waveform_only: t('audio_mode_short_waveform'),
    };
    const summary = c.connector_type === 'local_audio'
        ? `${c.config?.path || ''}${c.config?.audio_mode ? ` · ${audioModeLabels[c.config.audio_mode] || c.config.audio_mode}` : ''}`
        : c.connector_type === 'local_folder'
            ? (c.config?.path || '')
            : c.connector_type === 'github'
            ? (c.config?.repos || '')
            : c.connector_type === 'notion'
                ? (c.config?.query ? `Notion · 过滤: ${c.config.query}` : 'Notion · 全部已授权页面')
                : c.connector_type === 'feishu'
                    ? [c.config?.chat_ids ? `群聊: ${c.config.chat_ids}` : '', c.config?.doc_tokens ? `文档: ${c.config.doc_tokens}` : ''].filter(Boolean).join(' · ')
                    : `${c.config?.username || ''} @ ${c.config?.host || ''}`;
    return `
        <div class="p-3.5 rounded-xl border border-slate-200 dark:border-white/10 bg-panel flex flex-wrap items-center justify-between gap-3">
            <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2">
                    <i class="fas ${icon} text-xs text-primary-500"></i>
                    <span class="text-sm font-medium text-slate-800 dark:text-slate-100">${escapeHtml(c.name)}</span>
                    <span class="px-1.5 py-0.5 rounded text-[11px] font-medium ${statusCls}">${escapeHtml(c.last_status || 'idle')}</span>
                    <span class="text-[11px] text-slate-400">${escapeHtml(String(c.sync_interval_minutes || 30))}m</span>
                </div>
                <p class="text-xs text-slate-500 dark:text-slate-400 mt-1 truncate">${escapeHtml(summary)}</p>
                ${c.last_error ? `<p class="text-xs text-rose-500 mt-1">${escapeHtml(c.last_error)}</p>` : ''}
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
                ${c.connector_type === 'github' ? `
                <button type="button" onclick="updateGithubConnectorToken('${escapeHtml(c.id)}')"
                        title="设置或更新 GitHub Token"
                        class="p-1.5 rounded-lg text-slate-400 hover:text-primary-500 hover:bg-primary-500/10 cursor-pointer transition-colors">
                    <i class="fas fa-key text-xs"></i>
                </button>` : ''}
                <button type="button" onclick="syncConnectorNow('${escapeHtml(c.id)}', this)"
                        class="todos-btn-anim px-2.5 py-1.5 rounded-lg bg-primary-500 hover:bg-primary-600 text-white text-xs font-medium cursor-pointer inline-flex items-center gap-1.5">
                    <i class="fas fa-rotate text-[10px]"></i><span>${escapeHtml(t('sources_sync_now'))}</span>
                </button>
                <button type="button" onclick="deleteConnectorItem('${escapeHtml(c.id)}')"
                        class="p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-500/10 cursor-pointer transition-colors">
                    <i class="fas fa-trash text-xs"></i>
                </button>
            </div>
        </div>
    `;
}

function loadConnectorsView() {
    const listEl = document.getElementById('connectors-list');
    const emptyEl = document.getElementById('connectors-empty');
    const eventsEl = document.getElementById('connectors-events-list');
    const statsEl = document.getElementById('connectors-events-stats');
    if (!listEl) return;

    fetch('/api/connectors')
        .then(r => r.json())
        .then(data => {
            const items = (data && data.status === 'success' && Array.isArray(data.connectors)) ? data.connectors : [];
            if (!items.length) {
                listEl.innerHTML = '';
                if (emptyEl) { emptyEl.classList.remove('hidden'); emptyEl.classList.add('flex'); }
            } else {
                if (emptyEl) { emptyEl.classList.add('hidden'); emptyEl.classList.remove('flex'); }
                listEl.innerHTML = items.map(_renderConnectorCard).join('');
            }
            if (statsEl && data && data.stats) {
                const s = data.stats;
                statsEl.textContent = `${s.total || 0} total · ${s.pending || 0} pending · ${s.ignored || 0} filtered`;
            }
        })
        .catch(() => {});

    if (eventsEl) {
        fetch('/api/connectors/events?limit=20')
            .then(r => r.json())
            .then(data => {
                const evs = (data && data.status === 'success' && Array.isArray(data.events)) ? data.events : [];
                if (!evs.length) {
                    eventsEl.innerHTML = `<p class="text-xs text-slate-400 py-3">${escapeHtml(t('sources_events_empty'))}</p>`;
                    return;
                }
                eventsEl.innerHTML = evs.map(ev => `
                    <div class="p-2.5 rounded-lg border border-slate-200 dark:border-white/10 bg-panel flex items-center justify-between gap-2 text-xs">
                        <div class="min-w-0 flex-1">
                            <span class="font-medium text-slate-700 dark:text-slate-200">${escapeHtml(ev.title || '(untitled)')}</span>
                            <span class="text-slate-400 ml-2">${escapeHtml(ev.source)}</span>
                        </div>
                        <span class="px-1.5 py-0.5 rounded text-[10px] ${ev.dream_status === 'ignored' ? 'bg-slate-200/70 dark:bg-white/10 text-slate-500' : 'bg-primary-500/15 text-primary-600 dark:text-primary-300'}">
                            ${escapeHtml(ev.filter_reason || ev.dream_status)}
                        </span>
                    </div>
                `).join('');
            })
            .catch(() => {});
    }
}

function syncConnectorNow(cid, btn) {
    const origHtml = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<i class="fas fa-rotate fa-spin text-[10px]"></i><span>${escapeHtml(t('sources_syncing'))}</span>`;
    }
    fetch('/api/connectors/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: cid }),
    })
        .then(r => r.json())
        .then(data => {
            const isErr = !data || data.status !== 'success' || (data.result && data.result.status === 'error');
            const added = (data && data.result && typeof data.result.ingested === 'number') ? data.result.ingested : 0;
            if (btn) {
                if (isErr) {
                    btn.innerHTML = origHtml;
                } else {
                    btn.classList.add('todos-btn-success');
                    btn.innerHTML = `<i class="fas fa-check text-[10px]"></i><span>${escapeHtml(t('sources_synced'))}${added > 0 ? ' +' + added : ''}</span>`;
                }
            }
            setTimeout(() => {
                loadConnectorsView();
                loadTodosList('today');
            }, isErr ? 150 : 900);
        })
        .catch(() => {
            if (btn) btn.innerHTML = origHtml;
        })
        .finally(() => { if (btn) btn.disabled = false; });
}

function updateGithubConnectorToken(cid) {
    const token = window.prompt('请输入 GitHub Personal Access Token（留空则自动使用本机 Git 凭据）：', '');
    if (token === null) return;
    fetch('/api/connectors/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: cid, config: { token: token.trim() } }),
    })
        .then(r => r.json())
        .then(data => {
            if (data && data.status === 'success') {
                syncConnectorNow(cid, null);
            }
        })
        .catch(() => {});
}

function deleteConnectorItem(cid) {
    fetch('/api/connectors/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: cid }),
    })
        .then(r => r.json())
        .then(() => loadConnectorsView())
        .catch(() => {});
}

function startTodoReminderPolling() {
    if (todoReminderPollStarted) return;
    todoReminderPollStarted = true;

    function tick() {
        fetch('/api/todos/reminders?agent_id=')
            .then(r => r.json())
            .then(data => {
                if (!data || data.status !== 'success' || !Array.isArray(data.reminders) || !data.reminders.length) {
                    return;
                }
                for (const todo of data.reminders) {
                    if (typeof forceTodoReminderNotification === 'function') {
                        forceTodoReminderNotification(todo);
                    }
                }
                if (typeof currentView !== 'undefined' && currentView === 'todos') {
                    refreshTodosView();
                }
            })
            .catch(() => { /* transient */ })
            .finally(() => setTimeout(tick, 30000));
    }
    tick();
}

if (typeof window !== 'undefined') {
    window.addEventListener('load', () => {
        if (typeof requestAuthGatedStart === 'function') {
            requestAuthGatedStart(startTodoReminderPolling);
        }
    });
}
