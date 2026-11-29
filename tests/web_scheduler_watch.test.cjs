const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

test('scheduler polls completed runs and only notifies for an actual release alert', async () => {
    const notifications = [];
    let refreshed = 0;
    let request;
    let pollFinished;
    const polled = new Promise(resolve => { pollFinished = resolve; });
    const base = { status: 'done', action_type: 'github_release', session_id: 'chat' };
    const sandbox = {
        window: { addEventListener() {} },
        setTimeout: pollFinished,
        fetch(url) {
            request = url;
            return Promise.resolve({
                json: async () => ({
                    status: 'success',
                    runs: [
                        { ...base, run_id: 'quiet' },
                        { ...base, run_id: 'feed-baseline', action_type: 'feed_watch' },
                        { ...base, run_id: 'new', output_preview: 'GitHub · v2.0' },
                    ],
                }),
            });
        },
        claimScheduledRunNotify: () => true,
        t: key => key,
        firstLineSnippet: text => text,
        sessionTitleOf: () => 'Original chat',
        forceScheduledNotification: (...args) => notifications.push(args),
        isScheduledWatch: type => ['github_release', 'feed_watch'].includes(type),
        refreshScheduledWatches: () => { refreshed += 1; },
        refreshInboxAfterRuns: () => {},
    };
    const script = path.join(__dirname, '../channel/web/static/js/chat/scheduler-notify.js');
    vm.runInNewContext(fs.readFileSync(script, 'utf8'), sandbox);
    sandbox.startSchedulerNotifyPolling();
    await polled;

    assert.match(request, /[?&]finished_since=\d+/);
    assert.equal(refreshed, 1);
    assert.deepEqual(notifications, [['Original chat', 'notify_task_done: GitHub · v2.0', 'chat', '']]);
});

test('desktop scheduler notifications use the native bridge and keep the conversation owner', () => {
    const notifications = [];
    const sandbox = {
        localStorage: { getItem: () => null },
        document: { title: 'Navora', hidden: true, addEventListener() {} },
        window: {
            electronAPI: {
                notify(payload) {
                    notifications.push({ ...payload });
                    return Promise.resolve(true);
                },
            },
        },
    };
    const script = path.join(__dirname, '../channel/web/static/js/core/notify.js');
    vm.runInNewContext(fs.readFileSync(script, 'utf8'), sandbox);
    sandbox.forceScheduledNotification('New version', 'v2.0', 'chat', 'owner-agent');
    assert.deepEqual(notifications, [{
        title: 'New version',
        body: 'v2.0',
        sessionId: 'chat',
        agentId: 'owner-agent',
        force: true,
    }]);
});
