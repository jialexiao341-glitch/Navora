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
    const allowed = ['today', 'inbox', 'reviews'];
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
    const isReviews = target === 'reviews';
    if (quickAdd) quickAdd.classList.toggle('hidden', isReviews);
    if (listPane) listPane.classList.toggle('hidden', isReviews);
    if (reviewsPane) reviewsPane.classList.toggle('hidden', !isReviews);

    if (isReviews) loadReviewsList();
    else {
        loadTodosList(target);
        loadSideReviewPreview();
    }
}

function loadTodosView(tab) {
    switchTodosTab(tab || todosActiveTab || 'today');
}

function refreshTodosView() {
    if (todosActiveTab === 'reviews') loadReviewsList();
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
                `<button type="button" onclick="dispatchTodoToWork('${escapeHtml(item.id)}')" title="${escapeHtml(t('todos_dispatch_tip'))}" class="px-2.5 py-1 rounded-lg text-xs font-medium bg-primary-500 hover:bg-primary-600 text-white cursor-pointer inline-flex items-center gap-1"><i class="fas fa-paper-plane text-[10px]"></i>${escapeHtml(t('todos_dispatch_btn'))}</button>`
            );
        }
    }
    actions.push(
        `<button type="button" onclick="deleteTodoItem('${escapeHtml(item.id)}')" class="p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-500/10 cursor-pointer" title="${escapeHtml(t('todos_delete'))}"><i class="fas fa-trash text-xs"></i></button>`
    );

    return `
        <div class="todo-card" data-priority="${escapeHtml((item.priority || 'p1').toLowerCase())}">
            <button type="button" onclick="toggleTodoDone('${escapeHtml(item.id)}', ${isDone ? 'false' : 'true'})"
                    class="mt-0.5 w-5 h-5 rounded-full border ${isDone ? 'bg-emerald-500 border-emerald-500 text-white' : 'border-slate-300 dark:border-slate-600 hover:border-primary-500'} flex items-center justify-center shrink-0 cursor-pointer">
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

function generateCurrentReview() {
    const btn = document.getElementById('reviews-generate-btn');
    if (btn) btn.disabled = true;
    fetch('/api/reviews/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ period_type: todosReviewPeriod }),
    })
        .then(r => r.json())
        .then(() => {
            loadReviewsList();
            loadSideReviewPreview();
        })
        .catch(() => {})
        .finally(() => { if (btn) btn.disabled = false; });
}

let todoReminderPollStarted = false;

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
