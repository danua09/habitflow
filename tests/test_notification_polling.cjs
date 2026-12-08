// Проверки поведения опроса без браузера, сети и дополнительных зависимостей.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../app/static/js/notifications.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
const reply = count => ({ok: true, status: 200, redirected: false,
    json: async () => ({unread_count: count})});

function page({hidden = false, withBell = true, fetcher = async () => reply(1)} = {}) {
    const listeners = {};
    const state = {calls: 0, cleared: false, badge: null, interval: null};
    const bell = {
        dataset: {countUrl: '/notifications/count'},
        querySelector: () => state.badge,
        appendChild: badge => { state.badge = badge; },
        setAttribute: (name, value) => { state[name] = value; },
    };
    const document = {
        hidden,
        querySelector: () => withBell ? bell : null,
        createElement: () => ({remove() { state.badge = null; }}),
        addEventListener: (name, handler) => { listeners[name] = handler; },
    };
    vm.runInNewContext(script, {
        document,
        window: {addEventListener: (name, handler) => { listeners[name] = handler; }},
        fetch: (...args) => { state.calls++; return fetcher(...args); },
        setInterval: (handler, delay) => { state.interval = handler; state.delay = delay; return 1; },
        clearInterval: () => { state.cleared = true; },
    });
    return {state, document, listeners};
}

test('проверка сразу и каждые 5 секунд; нулевой счётчик убирает значок', async () => {
    let count = 2;
    const {state} = page({fetcher: async (url, options) => {
        assert.equal(url, '/notifications/count');
        assert.equal(options.credentials, 'same-origin');
        assert.equal(options.cache, 'no-store');
        return reply(count);
    }});
    await flush();
    assert.equal(state.calls, 1);
    assert.equal(state.delay, 5000);
    assert.equal(state.badge.textContent, '2');
    assert.match(state['aria-label'], /2/);
    count = 0;
    await state.interval();
    assert.equal(state.calls, 2);
    assert.equal(state.badge, null);
});

test('скрытая вкладка не опрашивается, возвращение и фокус запускают проверку', async () => {
    const {state, document, listeners} = page({hidden: true});
    await state.interval();
    assert.equal(state.calls, 0);
    document.hidden = false;
    await listeners.visibilitychange();
    assert.equal(state.calls, 1);
    await listeners.focus();
    assert.equal(state.calls, 2);
    document.hidden = true;
    await listeners.focus();
    await state.interval();
    assert.equal(state.calls, 2);
});

test('пока идёт запрос, таймер и фокус не создают параллельных запросов', async () => {
    let finish;
    const {state, listeners} = page({fetcher: () => new Promise(resolve => { finish = resolve; })});
    await state.interval();
    await listeners.focus();
    await listeners.visibilitychange();
    assert.equal(state.calls, 1);
    finish(reply(3));
    await flush();
    assert.equal(state.badge.textContent, '3');
});

test('после временной ошибки сети опрос восстанавливается', async () => {
    let fail = true;
    const {state} = page({fetcher: async () => {
        if (fail) throw new Error('offline');
        return reply(4);
    }});
    await flush();
    assert.equal(state.badge, null);
    fail = false;
    await state.interval();
    assert.equal(state.badge.textContent, '4');
});

test('при потере авторизации опрос прекращается', async () => {
    for (const response of [{ok: true, status: 200, redirected: true},
        {ok: false, status: 401}, {ok: false, status: 403}]) {
        const {state, listeners} = page({fetcher: async () => response});
        await flush();
        assert.equal(state.cleared, true);
        await state.interval();
        await listeners.focus();
        assert.equal(state.calls, 1);
    }
});

test('без колокольчика скрипт не создаёт таймер и не выполняет запросы', () => {
    const {state} = page({withBell: false});
    assert.equal(state.calls, 0);
    assert.equal(state.interval, null);
});

test('некорректные данные и ошибка сервера не заменяют текущий счётчик', async () => {
    let response = reply(5);
    const {state} = page({fetcher: async () => response});
    await flush();
    for (const count of [-1, 1.5, '8', null]) {
        response = reply(count);
        await state.interval();
        assert.equal(state.badge.textContent, '5');
    }
    response = {ok: false, status: 500};
    await state.interval();
    assert.equal(state.badge.textContent, '5');
});
