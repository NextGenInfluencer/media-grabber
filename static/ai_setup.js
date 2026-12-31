/* AI Setup, AI Engines and Downloads & Storage sheets, plus first-use notices.
 * Shared by every page. Nothing downloads unless the user presses Download in a sheet that
 * shows the size and names the parts with their makers and licenses first.
 */
(() => {
    'use strict';

    const NOTICE_KEY = name => `mg.notice.${name}`;
    const ROLE_LABELS = {helper: T('Helper (mixed-language lines)'), translator: T('Translator'), speech: T('Speech')};
    const PROFILE_LABELS = {essentials: T('Essentials (no AI)'), laptop: T('Laptop / CPU'), gpu_mid: T('GPU 6–10 GB'), gpu_high: T('GPU 12–16 GB'), gpu_ultra: T('GPU 24 GB+')};
    const DOCS = 'https://github.com/NextGenInfluencer/media-grabber/blob/main/docs/';
    const NOTICES = {
        download_copyright: {
            icon: '©️', title: T('Before your first download'),
            subtitle: T('Being able to download something does not mean you may re-use it.'),
            points: [
                T('Download only content you own, have permission to use, or that the law lets you use (for example private study).'),
                T('Respect each platform’s terms of service; automated access can get accounts rate-limited or suspended.'),
                T('Keep credits: the source link is saved next to every download so you can attribute the creator.'),
                T('Only use your own logged-in session, and never share your cookies file.'),
            ],
            doc: 'RESPONSIBLE_USE.md', agree: T('I understand and will only download content I am allowed to use.'),
        },
    };

    // ------------------------------------------------------------------ helpers

    const token = () => document.querySelector('meta[name="media-token"]')?.content || '';

    async function api(url, {method = 'GET', body} = {}) {
        const options = {method, headers: {}};
        if (method !== 'GET') options.headers['X-Media-Token'] = token();
        if (body !== undefined) {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        const response = await fetch(url, options);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const error = new Error(translateMessage(data.error) || T('The app answered with error {status}.', { status: response.status }));
            Object.assign(error, {status: response.status, setupHint: data.setup_hint, consentRequired: data.consent_required, data});
            throw error;
        }
        return data;
    }

    function h(tag, props = {}, ...children) {
        const node = document.createElement(tag);
        for (const [key, value] of Object.entries(props || {})) {
            if (value === undefined || value === null || value === false) continue;
            if (key === 'class') node.className = value;
            else if (key === 'text') node.textContent = value;
            else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2), value);
            else if (value === true) node.setAttribute(key, '');
            else node.setAttribute(key, value);
        }
        for (const child of children.flat()) {
            if (child === null || child === undefined || child === false) continue;
            node.append(child instanceof Node ? child : document.createTextNode(String(child)));
        }
        return node;
    }

    const safeUrl = value => {
        try { const url = new URL(value); return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null; } catch { return null; }
    };
    const link = (href, text) => (safeUrl(href) ? h('a', {href: safeUrl(href), target: '_blank', rel: 'noopener noreferrer'}, text) : h('span', {}, text));

    function bytes(value) {
        if (value === null || value === undefined) return T('size unknown');
        if (value < 1024 ** 2) return `${Math.max(1, Math.round(value / 1024))} KB`;
        if (value < 1024 ** 3) return `${Math.round(value / 1024 ** 2)} MB`;
        return `${(value / 1024 ** 3).toFixed(1)} GB`;
    }
    const eta = seconds => (!seconds ? '' : seconds < 90 ? T('~{seconds} s', {seconds: Math.max(1, Math.round(seconds))}) : T('~{minutes} min', {minutes: Math.round(seconds / 60)}));
    const chip = (text, kind = '') => h('span', {class: `ais-chip ${kind}`.trim(), text});
    const localChip = local => chip(local === false ? T('Cloud') : T('Local'), local === false ? 'cloud' : 'local');
    const ncBadge = () => chip(T('Personal / non-commercial use only'), 'nc');
    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
    /** Captions Studio has no toasts: it says it above the preview. */
    const toast = (title, message) => (typeof window.showToast === 'function' ? window.showToast(title, message)
        : window.dispatchEvent(new CustomEvent('ai-setup-says', {detail: message ? `${title}. ${message}` : title})));

    function emptyState(icon, title, text, action) {
        return h('div', {class: 'ais-empty'}, h('div', {class: 'ais-empty-icon', text: icon}), h('h4', {text: title}), h('p', {text}), action || null);
    }

    function errorNote(error) {
        return h('p', {class: 'ais-note error', role: 'alert', text: translateMessage(error.message || String(error))});
    }

    // ------------------------------------------------------------------ sheet shell

    let activeSheet = null;

    function openSheet({icon, title, subtitle, onClose}) {
        activeSheet?.close();
        const previousFocus = document.activeElement;
        const body = h('div', {class: 'ais-body'});
        const foot = h('div', {class: 'ais-foot'});
        const closeButton = h('button', {class: 'ais-close', type: 'button', 'aria-label': T('Close'), text: '×'});
        const titleId = `ais-title-${Date.now()}`;
        const sheet = h('div', {class: 'ais-sheet', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId},
            h('div', {class: 'ais-head'}, h('div', {class: 'ais-head-icon', text: icon}),
                h('div', {}, h('h2', {id: titleId, text: title}), subtitle ? h('p', {text: subtitle}) : null), closeButton),
            body, foot);
        const overlay = h('div', {class: 'ais-overlay'}, sheet);
        let closed = false;
        const api_ = {
            body, foot,
            set(...nodes) { body.replaceChildren(...nodes.flat().filter(Boolean)); },
            footer(...nodes) { foot.replaceChildren(...nodes.flat().filter(Boolean)); foot.hidden = !foot.childNodes.length; },
            close() {
                if (closed) return;
                closed = true;
                document.removeEventListener('keydown', onKey, true);
                overlay.remove();
                if (activeSheet === api_) activeSheet = null;
                onClose?.();
                previousFocus?.focus?.();
            },
            title(text) { document.getElementById(titleId).textContent = text; },
            get closed() { return closed; },
        };
        function onKey(event) {
            if (event.key === 'Escape') { event.stopPropagation(); api_.close(); }
        }
        closeButton.addEventListener('click', () => api_.close());
        overlay.addEventListener('mousedown', event => { if (event.target === overlay) api_.close(); });
        document.addEventListener('keydown', onKey, true);
        document.body.append(overlay);
        activeSheet = api_;
        closeButton.focus();
        api_.set(h('div', {class: 'ais-empty'}, h('span', {class: 'ais-spinner'}), h('p', {text: T('Checking this PC…')})));
        api_.footer();
        return api_;
    }

    // ------------------------------------------------------------------ first-use notices

    function noticeAcceptedLocally(name) {
        try { return localStorage.getItem(NOTICE_KEY(name)) === '1'; } catch { return false; }
    }
    function rememberNotice(name) {
        try { localStorage.setItem(NOTICE_KEY(name), '1'); } catch { /* storage disabled: server copy still applies */ }
    }

    /** Resolve true once the notice is accepted (now or earlier); false if the user cancels. */
    window.ensureNoticeAccepted = async function ensureNoticeAccepted(name) {
        const notice = NOTICES[name];
        if (!notice) throw new Error(`Unknown notice: ${name}`);
        if (noticeAcceptedLocally(name)) return true;
        try {
            const settings = await api('/api/ai/settings');
            if (settings.notices?.[name]) { rememberNotice(name); return true; }
        } catch { /* offline settings: ask again rather than assume */ }
        return new Promise(resolve => {
            let accepted = false;
            const sheet = openSheet({icon: notice.icon, title: notice.title, subtitle: notice.subtitle, onClose: () => resolve(accepted)});
            const agree = h('input', {type: 'checkbox'});
            const proceed = h('button', {class: 'ais-btn primary', type: 'button', text: T('Continue'), disabled: true});
            agree.addEventListener('change', () => { proceed.disabled = !agree.checked; });
            proceed.addEventListener('click', async () => {
                accepted = true;
                rememberNotice(name);
                api('/api/ai/settings', {method: 'POST', body: {notices: {[name]: true}}}).catch(() => {});
                sheet.close();
            });
            sheet.set(
                h('ul', {class: 'ais-points'}, notice.points.map(point => h('li', {text: point}))),
                h('p', {class: 'ais-note'}, `${T('Full policy:')} `, link(DOCS + notice.doc, notice.doc), ' · ', link(DOCS + 'PRIVACY.md', 'PRIVACY.md')),
                h('label', {class: 'ais-check'}, agree, h('span', {text: notice.agree})));
            sheet.footer(h('span', {class: 'ais-spacer'}),
                h('button', {class: 'ais-btn', type: 'button', text: T('Cancel'), onclick: () => sheet.close()}), proceed);
        });
    };

    // ------------------------------------------------------------------ AI Engine Pack (Python packages)

    /** The bar and the last lines of the installer while the AI pack is being changed. `failed` can add what to do when it did not work. */
    function packProgress(failed) {
        const bar = h('div', {class: 'ais-progress'}, h('div'));
        const label = h('div', {class: 'ais-row-meta', text: T('Starting…')});
        const log = h('div', {class: 'ais-log'});
        const panel = h('div', {}, h('div', {class: 'ais-row-title', text: T('Installing the AI Engine Pack')}), bar, label, log);
        follow('/api/ai_status', current => {
            bar.firstChild.style.width = `${current.install_progress || 5}%`;
            label.textContent = translateMessage(current.install_status || '');
            log.textContent = (current.install_log || []).map(translateMessage).join('\n');
            return !current.is_installing;
        }).then(last => { if (last.install_error) throw new Error(last.install_error); }).then(() => {
            bar.classList.add('done');
            panel.append(h('p', {class: 'ais-note', text: T('Installed and verified. Restart the app to load the new AI libraries.')}),
                h('button', {class: 'ais-btn primary', type: 'button', text: T('Restart now'), onclick: async event => {
                    const button = event.target;
                    button.disabled = true;
                    const why = await restartApp();
                    if (why) { button.disabled = false; toast(T("Can't restart yet"), why); }
                }}));
        }).catch(error => { bar.classList.add('failed'); panel.append(errorNote(error), ...(failed?.() || [])); });
        return panel;
    }

    const UPDATE_KEY = 'mg.pack.update', LATER_KEY = 'mg.pack.later';
    const kept = (store, key, value) => {
        try {
            if (value === undefined) return store.getItem(key);
            if (value === null) store.removeItem(key); else store.setItem(key, value);
        } catch { /* storage disabled */ }
        return null;
    };

    /** What an update of the AI pack would download, or null when the pack is up to date. */
    async function newerPack() {
        try { return (await api('/api/install_ai/update')).update; } catch { return null; }
    }

    /** A newer AI pack is only offered, and only installed when somebody presses Update. */
    function packUpdateCard(offer, onLater) {
        if (!offer) return null;
        return h('div', {class: 'ais-card'},
            h('div', {class: 'ais-row-title'}, T('A newer AI pack is ready'), chip(bytes(offer.download_mb * 1024 ** 2))),
            h('p', {class: 'ais-note', text: T('It brings newer parts for subtitles, translation and the other AI tools. Yours keeps working until you press Update, and your models stay.')}),
            offer.blocked ? h('p', {class: 'ais-note warn', text: translateMessage(offer.blocked)}) : null,
            h('div', {class: 'ais-total'}, h('span', {class: 'ais-spacer'}),
                onLater ? h('button', {class: 'ais-btn', type: 'button', text: T('Later'), onclick: onLater}) : null,
                h('button', {class: 'ais-btn primary', type: 'button', text: T('Update'), disabled: Boolean(offer.blocked), onclick: () => updatePack(offer.pack)})));
    }

    /** Update the AI pack in a sheet of its own. `again` is set after the restart that lets go of the old files. */
    async function updatePack(pack, again = false) {
        document.querySelector('.ais-newer')?.remove();
        const sheet = openSheet({icon: '⬆️', title: T('AI pack update'), subtitle: T('You can close this window. The update goes on.')});
        const retry = () => h('button', {class: 'ais-btn primary', type: 'button', text: T('Try again'), onclick: () => updatePack(pack)});
        try {
            await api('/api/install_ai', {method: 'POST', body: {accept: true, pack, update: true}});
        } catch (error) {
            let problem = error;
            if (error.data?.restart && !again) {
                sheet.set(h('p', {class: 'ais-note', text: T('The AI pack is in use, so the app restarts first. Then the update goes on by itself.')}));
                kept(sessionStorage, UPDATE_KEY, pack);
                const why = await restartApp();
                if (!why) return;
                kept(sessionStorage, UPDATE_KEY, null);
                problem = new Error(why);
            }
            sheet.set(errorNote(problem), retry());
            return;
        }
        sheet.set(packProgress(() => [h('p', {class: 'ais-note', text: T('The update did not finish. Press "Try again" to finish it, or to repair the pack.')}), retry()]));
    }

    /** Say it once on the start screen, in a corner. "Later" hides it there until the next newer pack; the setup screen still has it. */
    async function sayNewerPack() {
        if (window.location.pathname.startsWith('/captions') && !document.body.classList.contains('no-project')) return;  // not over someone's work
        const offer = await newerPack();
        if (!offer || activeSheet || kept(localStorage, LATER_KEY) === offer.version) return;
        const card = packUpdateCard(offer, () => { kept(localStorage, LATER_KEY, offer.version); card.remove(); });
        card.classList.add('ais-newer');
        card.setAttribute('role', 'status');
        document.body.append(card);
    }

    /** Restart, wait until the app is back, and open the same page again. Returns the reason when it can't restart now. */
    async function restartApp() {
        const before = await api('/api/health_check').then(health => health.started_at).catch(() => null);
        try { await api('/api/restart', {method: 'POST'}); } catch (error) {
            if (error.status) return error.message;
        }
        toast(T('Restarting'), T('The app comes back in a few seconds.'));
        for (let tries = 0; tries < 40; tries++) {
            await sleep(1500);
            try { if ((await api('/api/health_check')).started_at !== before) break; } catch (error) {
                if (error.status && error.status !== 503) break;  // the new app is there, and does not know this page yet
            }
        }
        window.location.reload();
        return '';
    }

    // ------------------------------------------------------------------ setting up: what is downloaded

    const RUN_KEY = 'mg.setup';
    let run = null;             // the downloads that go on now: {parts, stopping}. A part is {id, pack, bytes, state, share, said}
    let failures = new Map();   // part id -> what went wrong the last time
    let runChanged = null;      // the open setup sheet listens here

    /** The page can change while something downloads, for example from Home to Captions Studio. The next one goes on with it. */
    function keepRun(parts) {
        try {
            if (parts?.length) sessionStorage.setItem(RUN_KEY, JSON.stringify(parts.map(({id, pack, bytes}) => ({id, pack, bytes}))));
            else sessionStorage.removeItem(RUN_KEY);
        } catch { /* without storage it only goes on while this page is open */ }
    }
    function keptRun() {
        try { return JSON.parse(sessionStorage.getItem(RUN_KEY)) || []; } catch { return []; }
    }

    /** Ask again and again until `finished(answer)`. A lost connection for a moment is no failure. */
    async function follow(url, finished) {
        for (let lost = 0; ;) {
            try {
                const answer = await api(url);
                lost = 0;
                if (finished(answer)) return answer;
            } catch (error) { if (error.status || ++lost > 10) throw error; }
            runChanged?.();
            await sleep(1000);
        }
    }

    async function installPack(part) {
        const now = await api('/api/ai_status');
        if (!now.is_installing) {
            if (now.all_installed) return;
            const notice = await api('/api/install_ai/notice');
            await api('/api/install_ai', {method: 'POST', body: {accept: true, pack: notice.pack}});
        }
        const last = await follow('/api/ai_status', status => {
            part.share = (status.install_progress || 0) / 100;
            part.said = status.is_installing ? translateMessage(status.install_status || '') : '';
            return !status.is_installing;
        });
        if (last.install_error) throw new Error(translateMessage(last.install_error));
    }

    async function installItem(part) {
        const {job_id: id} = await api('/api/ai/install', {method: 'POST', body: {item_id: part.id, accept_license: true}});
        part.cancel = () => api(`/api/ai/jobs/${id}/cancel`, {method: 'POST'}).catch(() => {});
        if (run.stopping) part.cancel();
        const job = await follow(`/api/ai/jobs/${id}`, status => {
            part.share = status.progress || 0;
            part.said = translateMessage(status.message || '');
            return !['queued', 'running'].includes(status.state);
        });
        if (job.state !== 'done') throw Object.assign(new Error(translateMessage(job.error || job.message) || T('Install stopped.')), {stopped: job.state === 'cancelled'});
    }

    /** Download the parts one after the other. One that fails does not keep the others from being tried. */
    async function startRun(parts) {
        if (run) return;
        failures = new Map();
        run = {parts: parts.map(part => ({...part, state: 'waiting', share: 0, said: ''})), stopping: false};
        for (const part of run.parts) {
            if (run.stopping) break;
            keepRun(run.parts.filter(one => one.state === 'waiting'));
            part.state = 'busy';
            runChanged?.();
            try {
                await (part.pack ? installPack(part) : installItem(part));
                Object.assign(part, {state: 'done', share: 1});
            } catch (error) {
                part.state = 'failed';
                if (!error.stopped) failures.set(part.id, error.message);
            }
        }
        keepRun(null);
        const stopped = run.stopping;
        run = null;
        if (!runChanged && !stopped) toast(failures.size ? T('Something did not download') : T('Downloads finished'), failures.size ? T('Open the setup again to see what is missing.') : '');
        runChanged?.();
        refreshBadges();
        window.dispatchEvent(new Event('ai-setup-changed'));
    }

    function stopRun() {
        run.stopping = true;
        run.parts.find(part => part.state === 'busy')?.cancel?.();
        runChanged?.();
    }

    // ------------------------------------------------------------------ setting up: the screen

    /** What people can do, in their words. The model names are in the details. */
    const GOALS = {
        words: {title: T('Get the words of a song or video'), about: T('The app listens, writes the captions and times every word.')},
        translate: {title: T('Translate the words'), about: T('Into the language you choose, line by line.')},
        second: {title: T('A second opinion on a translation'), about: T('Another translator, for a line you are not sure about.')},
        person: {title: T('Put words behind a person'), about: T('Finds the person in your video, so that words can lie behind them.')},
        background: {title: T('Remove a background'), about: T('From the pictures and clips you put on top of your video.')},
        sharper: {title: T('Make pictures and videos larger and sharper'), about: T('In Media Tools, under Upscale.')},
    };
    const MAIN = ['words', 'translate'];
    const goalText = goal => GOALS[goal.id] || {title: translateMessage(goal.title), about: translateMessage(goal.about || '')};
    const loadPlan = hint => api(`/api/ai/setup${hint ? `?hint=${encodeURIComponent(hint)}` : ''}`);

    /** Is the thing that a message with this hint asked for on this PC by now? */
    window.aiSetupReady = async function aiSetupReady(hint) {
        try {
            const plan = await loadPlan(hint);
            return Boolean(plan.goals.find(goal => goal.id === plan.focus)?.ready) && !(await packWaits());
        } catch { return false; }
    };
    /** The AI pack was installed since the app started, so it works from the next start on. */
    async function packWaits() {
        const status = await api('/api/ai_status');
        return !status.is_installing && status.install_status === 'complete';
    }

    function hardwareCard(plan, onProfile) {
        const hw = plan.hardware || {};
        const select = h('select', {class: 'ais-select', 'aria-label': T('Kind of PC')},
            h('option', {value: '', text: T('Automatic ({profile})', {profile: PROFILE_LABELS[plan.detected_profile] || plan.detected_profile})}),
            plan.profiles.map(name => h('option', {value: name, text: PROFILE_LABELS[name] || name})));
        select.value = plan.override || '';
        select.addEventListener('change', () => onProfile(select.value || null));
        const stat = (name, value) => h('div', {class: 'ais-stat'}, h('span', {text: name}), h('strong', {text: value}));
        return h('div', {class: 'ais-section'}, h('h3', {text: T('This PC')}),
            h('div', {class: 'ais-card'},
                h('div', {class: 'ais-grid'},
                    stat(T('Graphics'), hw.gpu_name ? `${hw.gpu_name}${hw.vram_gb ? ` · ${Math.round(hw.vram_gb)} GB` : ''}` : T('No dedicated GPU')),
                    stat(T('Memory'), hw.ram_gb ? `${Math.round(hw.ram_gb)} GB RAM` : T('Unknown')),
                    stat(T('Free disk'), bytes(plan.free_bytes))),
                h('label', {class: 'ais-pick'}, h('span', {class: 'ais-row-meta', text: T('The models are picked for this kind of PC. Change it only if it is wrong.')}), select)));
    }

    /** Every part with its maker, license and size: what somebody agrees to before a download, and can look up afterwards. */
    function partsCard(plan, goals) {
        const row = (name, size, about, maker, license, there) => h('div', {class: 'ais-row'}, h('div', {class: 'ais-row-main'},
            h('div', {class: 'ais-row-title'}, name, chip(size), there ? chip(T('Installed'), 'ok') : null),
            about ? h('div', {class: 'ais-row-meta', text: about}) : null,
            h('div', {class: 'ais-row-meta'}, maker, ` · ${T('License')} `, license)));
        const seen = new Set(), rows = [];
        for (const goal of goals) for (const item of goal.items) {
            if (seen.has(item.id)) continue;
            seen.add(item.id);
            rows.push(row(translateMessage(item.name), bytes(item.size_bytes), translateMessage(item.purpose || ''), [T('By'), ' ', link(item.source?.url, item.source?.publisher || T('source'))],
                link(item.license?.url, item.license?.name || T('see source')), item.installed));
        }
        const pack = goals.some(goal => goal.pack) ? h('div', {class: 'ais-section'}, h('h3', {text: translateMessage(plan.pack.name)}),
            h('div', {class: 'ais-card'}, h('p', {class: 'ais-note', text: `${translateMessage(plan.pack.summary)} ${translateMessage(plan.pack.reason)}`}),
                plan.pack.items.map(item => row(translateMessage(item.name), `~${bytes(item.approx_mb * 1024 ** 2)}`, translateMessage(item.purpose), link(item.source, T('source')), link(item.license_url, item.license), plan.pack.installed)))) : null;
        return [rows.length ? h('div', {class: 'ais-section'}, h('h3', {text: T('Models and programs')}), h('div', {class: 'ais-card'}, rows)) : null, pack,
            h('p', {class: 'ais-note', text: T('Each file is pinned to an exact version and verified (SHA-256) before use. Downloads can be cancelled and resume later.')})];
    }

    const HERO_SIGNS = {ready: '✓', choose: '↓', restart: '↻', failed: '!', blocked: '!', off: '–'};

    // ``onClose`` runs when the sheet closes. ``hint`` is what a message asked for: a model, 'ai_pack' or nothing in particular.
    window.openAISetup = async function openAISetup(hint, {onClose} = {}) {
        if (hint === 'engines') return window.openAIEngines();
        if (hint === 'storage') return window.openAIStorage();
        const wanted = typeof hint === 'string' ? hint : null;
        const inStudio = window.location.pathname.startsWith('/captions');
        const sheet = openSheet({icon: '✨', title: T('Set up subtitles & translation'), subtitle: T('Everything runs on your own computer.'),
            onClose: () => { runChanged = null; onClose?.(); }});
        let plan = null, newer = null, restart = false, picked = new Map(), agreed = false, open = false, restarting = false, refused = '';
        const shown = () => (plan.focus && !MAIN.includes(plan.focus) ? plan.goals.filter(goal => goal.id === plan.focus) : plan.goals);
        const isPicked = goal => !goal.ready && !(goal.pack && plan.pack.blocked) && (goal.needed || (picked.get(goal.id) ?? (goal.id === 'translate' || goal.id === plan.focus)));

        async function load() {
            try { [plan, restart, newer] = await Promise.all([loadPlan(wanted), packWaits(), newerPack()]); } catch (error) {
                if (!sheet.closed) { sheet.set(errorNote(error)); sheet.footer(h('span', {class: 'ais-spacer'}), button(T('Try again'), load, true)); }
                return;
            }
            draw();
        }
        const button = (text, onclick, main = false, disabled = false) => h('button', {class: `ais-btn${main ? ' primary' : ''}`, type: 'button', text, onclick, disabled});

        /** What the picked goals still need, each part once, and the AI pack first. */
        function partsOf(goals) {
            const parts = new Map();
            if (!plan.pack.installed && goals.some(goal => goal.pack)) parts.set('pack', {id: 'pack', pack: true, bytes: plan.pack.download_bytes});
            for (const goal of goals) for (const item of goal.items) if (!item.installed) parts.set(item.id, {id: item.id, bytes: item.size_bytes});
            return [...parts.values()];
        }
        const sizeOf = parts => parts.reduce((sum, part) => sum + part.bytes, 0);
        /** What this goal adds to the picked ones above it, so that the sizes in the list add up. */
        function ownParts(goal) {
            const goals = shown(), above = new Set(partsOf(goals.slice(0, goals.indexOf(goal)).filter(isPicked)).map(part => part.id));
            return partsOf([goal]).filter(part => !above.has(part.id));
        }
        /** Everything the app picks by itself is there, so the rest are things to add, not boxes that look forgotten. */
        const nothingOpen = () => shown().every(goal => goal.ready || !(goal.needed || goal.id === 'translate' || goal.id === plan.focus));
        function download(parts) {
            failures = new Map();
            startRun(parts);
            draw();
        }
        /** Does the download that goes on now bring everything this goal still needs? */
        const loads = goal => partsOf([goal]).length > 0 && partsOf([goal]).every(part => run.parts.some(one => one.id === part.id));
        /** What is still missing on the drives, or 0. */
        function tooLittle(goals) {
            const pack = !plan.pack.installed && goals.some(goal => goal.pack) ? plan.pack.disk_bytes : 0;
            const files = sizeOf(partsOf(goals).filter(part => !part.pack));
            const lacks = (need, free) => (need && free !== null ? Math.max(0, need + plan.spare_bytes - free) : 0);
            return plan.one_drive ? lacks(files + pack, plan.free_bytes) : Math.max(lacks(files, plan.free_bytes), lacks(pack, plan.pack.free_bytes));
        }

        function hero(kind, title, text, extra) {
            return h('div', {class: `ais-hero ${kind}`, role: 'status'}, h('div', {class: 'ais-hero-sign', 'aria-hidden': 'true'}, kind === 'busy' ? h('span', {class: 'ais-spinner'}) : HERO_SIGNS[kind]),
                h('div', {class: 'ais-hero-text'}, h('h3', {text: title}), text ? h('p', {text}) : null, extra || null));
        }

        function goalRow(goal) {
            const {title, about} = goalText(goal);
            const parts = run && loads(goal) ? run.parts.filter(part => (part.pack ? ownParts(goal).some(one => one.pack) : goal.items.some(item => item.id === part.id))) : [];
            const failed = !run && (goal.items.map(item => failures.get(item.id)).find(Boolean) || (goal.pack && failures.get('pack')));
            const blocked = !goal.ready && goal.pack && plan.pack.blocked;
            const now = parts.find(part => part.state === 'busy'), left = parts.some(part => ['waiting', 'busy'].includes(part.state));
            const there = goal.ready || (parts.length > 0 && parts.every(part => part.state === 'done'));
            const free = !there && !goal.needed && !run && !blocked && shown().length > 1, choice = free && !nothingOpen();
            const box = choice ? h('input', {type: 'checkbox', checked: isPicked(goal), onchange: event => { picked.set(goal.id, event.target.checked); draw(); }, 'data-goal': goal.id}) : null;
            const size = there ? chip(T('Ready'), 'local')
                : free && !choice ? h('button', {class: 'ais-btn small', type: 'button', text: T('Add ({size})', {size: bytes(sizeOf(ownParts(goal)))}), 'aria-label': `${title}: ${T('Add ({size})', {size: bytes(sizeOf(ownParts(goal)))})}`,
                    disabled: tooLittle([goal]) > 0, onclick: () => download(partsOf([goal]))})
                : h('span', {class: 'ais-goal-size', text: bytes(sizeOf(ownParts(goal)))});
            const total = sizeOf(parts), done = parts.reduce((sum, part) => sum + part.bytes * part.share, 0);
            const row = h(choice ? 'label' : 'div', {class: `ais-goal${there ? ' ready' : ''}`},
                h('span', {class: 'ais-goal-sign'}, box || h('span', {'aria-hidden': 'true', text: there ? '✓' : failed || blocked ? '!' : free ? '+' : '↓'})),
                h('span', {class: 'ais-goal-main'},
                    h('span', {class: 'ais-goal-title'}, title, there || shown().length < 2 || free && !choice ? null : chip(goal.needed ? T('Needed') : T('Optional'), goal.needed ? 'needed' : '')),
                    about ? h('span', {class: 'ais-row-meta', text: about}) : null,
                    !there && goal.id !== 'words' && ownParts(goal).some(part => part.pack) ? h('span', {class: 'ais-row-meta', text: T('With the AI pack, which the subtitles use too.')}) : null,
                    left ? h('span', {class: 'ais-progress'}, h('div', {style: `width:${Math.round(100 * done / Math.max(1, total))}%`})) : null,
                    left ? h('span', {class: 'ais-row-meta', text: now ? T('{done} of {total}', {done: bytes(done), total: bytes(total)}) : T('Waiting')}) : null,
                    failed ? h('span', {class: 'ais-note error', text: failed}) : null),
                size);
            return row;
        }

        function busyHero() {
            const total = sizeOf(run.parts), done = run.parts.reduce((sum, part) => sum + part.bytes * part.share, 0);
            const now = run.parts.find(part => part.state === 'busy');
            const percent = Math.round(100 * done / Math.max(1, total));
            return hero('busy', run.stopping ? T('Stopping…') : T('Downloading: {percent}%', {percent}), T('You can close this window and go on working. Keep the app open until it is done.'),
                [h('div', {class: 'ais-progress', role: 'progressbar', 'aria-label': T('Downloads'), 'aria-valuenow': percent, 'aria-valuemin': 0, 'aria-valuemax': 100}, h('div', {style: `width:${percent}%`})),
                    now?.said ? h('p', {class: 'ais-hero-now', text: now.said}) : null]);
        }

        function draw() {
            if (sheet.closed || !plan) return;
            const goals = shown(), chosen = goals.filter(isPicked), parts = partsOf(chosen), words = plan.goals.find(goal => goal.id === 'words');
            const only = goals.length === 1 ? goals[0] : null, blocked = plan.pack.blocked && goals.some(goal => goal.pack && !goal.ready);
            const lacks = tooLittle(chosen);
            const needsDriver = blocked && !(words?.ready && parts.length) ? hero('blocked', T('Your graphics card needs a newer driver first'), translateMessage(plan.pack.blocked)) : null;
            const asks = chosen.flatMap(goal => goal.items).filter(item => item.asks && !item.installed);
            if (only) sheet.title(goalText(only).title);
            const listed = run ? goals.filter(goal => goal.ready || loads(goal)) : goals;
            const main = listed.filter(goal => MAIN.includes(goal.id) || only), extras = listed.filter(goal => !main.includes(goal));
            const list = [
                h('div', {class: 'ais-goals'}, main.map(goalRow)),
                extras.length ? h('div', {class: 'ais-section'}, h('h3', {text: T('Extras, only if you want them')}), h('div', {class: 'ais-goals'}, extras.map(goalRow))) : null];
            const details = h('details', {class: 'ais-details', open}, h('summary', {text: T('Details: models, licenses and this PC')}),
                h('div', {class: 'ais-details-in'}, partsCard(plan, goals), only || run ? null : hardwareCard(plan, async value => {
                    try { await api('/api/ai/profile', {method: 'POST', body: {profile: value}}); } catch (error) { toast(T('Kind of PC'), error.message); }
                    picked = new Map();
                    load();
                })));
            details.addEventListener('toggle', () => { open = details.open; });
            const back = inStudio && !only ? T('Back to my video') : T('Done');
            const focused = document.activeElement?.dataset?.goal, scrolled = sheet.body.scrollTop;
            let top, action;

            if (run) {
                top = busyHero();
                const stoppable = !run.stopping && !run.parts.some(part => part.pack && part.state === 'busy');
                action = [stoppable ? button(T('Stop'), stopRun) : null, button(T('Close and go on working'), () => sheet.close(), true)];
            } else if (!words && !only) {
                top = hero('off', T('Subtitles and translation are switched off'), T('You chose a PC without AI. Downloads, editing and your own captions work without it.'));
                action = [button(T('Close'), () => sheet.close()), button(T('Switch them on'), async () => {
                    try { await api('/api/ai/profile', {method: 'POST', body: {profile: null}}); } catch (error) { toast(T('Kind of PC'), error.message); }
                    load();
                }, true)];
            } else if (lacks) {
                top = hero('blocked', T('There is not enough free space'), chosen.some(goal => !goal.needed) && !only ? T('Make {size} free, or tick less.', {size: bytes(lacks)}) : T('Make {size} free, then check again.', {size: bytes(lacks)}));
                action = [button(T('Not now'), () => sheet.close()), button(T('Check again'), load, true)];
            } else if (needsDriver && !parts.length) {
                action = [button(T('Close'), () => sheet.close()), button(T('Check again'), load, true)];
            } else if (parts.length) {
                const text = only ? T('Press the button and wait until it is done.') : T('The right parts for this PC are already picked. Press the button and wait until it is done.');
                top = needsDriver || (failures.size ? hero('failed', T('Something did not download'), T('What is finished stays. Try again, and it goes on from where it was.'))
                    : hero('choose', !only && words.ready ? T('Subtitles are ready. This adds more.') : T('One download, and it works'), text));
                action = [button(T('Not now'), () => sheet.close()), button(failures.size ? T('Try again ({size})', {size: bytes(sizeOf(parts))}) : T('Download ({size})', {size: bytes(sizeOf(parts))}), () => download(parts), true, asks.length > 0 && !agreed)];
            } else if (restart) {
                top = hero('restart', refused ? T("Can't restart yet") : T('Almost done: restart the app once'), refused || T('Everything is downloaded. Your work is saved, and the app opens again where you are now.'));
                action = [button(T('Later'), () => sheet.close(), false, restarting), button(restarting ? T('Restarting…') : T('Restart now'), async () => {
                    restarting = true; draw();
                    refused = await restartApp();
                    if (refused) { restarting = false; draw(); }
                }, true, restarting)];
            } else {
                const both = goals.filter(goal => MAIN.includes(goal.id)).every(goal => goal.ready);
                top = only ? hero('ready', T('This is ready'), T('You can use it right away.'))
                    : hero('ready', both ? T('Everything is ready') : T('Subtitles are ready'), both ? T('There is nothing you have to do here.') : T('Tick translation below if you want it too.'));
                action = [button(back, () => sheet.close(), true)];
            }
            const agree = !run && (parts.length || extras.some(goal => !goal.ready)) ? h('div', {class: 'ais-agree'},
                h('span', {text: T('With the download you accept the licenses of its parts.')}), ' ',
                h('button', {class: 'ais-textlink', type: 'button', text: T('Read them'), onclick: () => { details.open = true; details.scrollIntoView({block: 'start'}); }}),
                asks.length ? h('label', {class: 'ais-check'}, h('input', {type: 'checkbox', checked: agreed, onchange: event => { agreed = event.target.checked; draw(); }}), ncBadge(),
                    h('span', {text: T('I accept this license and will use the model for personal, non-commercial purposes only.')})) : null) : null;
            sheet.set(top || needsDriver, run || restart ? null : packUpdateCard(newer), only && only.ready ? null : list, details);
            sheet.footer(agree, run || only ? null : button(T('Manage storage'), () => window.openAIStorage()), h('span', {class: 'ais-spacer'}), action);
            sheet.body.scrollTop = scrolled;
            if (focused) sheet.body.querySelector(`[data-goal="${focused}"]`)?.focus();
        }

        let running = Boolean(run);
        runChanged = () => {
            const ended = running && !run;
            running = Boolean(run);
            if (ended) load(); else draw();
        };
        await load();
    };

    // ------------------------------------------------------------------ Downloads & Storage

    window.openAIStorage = async function openAIStorage() {
        const sheet = openSheet({icon: '🗄️', title: T('Downloads & Storage'), subtitle: T('Everything the AI features installed on this PC, and space you can reclaim.')});
        const load = async () => {
            let data;
            try { data = await api('/api/ai/storage'); } catch (error) { sheet.set(errorNote(error)); return; }
            const newer = packUpdateCard(await newerPack());
            const installed = data.installed || [];
            const reclaim = data.reclaimable || [];
            const reclaimTotal = reclaim.reduce((acc, entry) => acc + (entry.size_bytes || 0), 0);
            const removeItem = item => async () => {
                if (!window.confirm(T('Remove {name} ({size})? Features that use it stop working until you install it again.', {name: item.name, size: bytes(item.size_bytes)}))) return;
                try { await api('/api/ai/remove', {method: 'POST', body: {item_id: item.id}}); toast(T('Removed'), item.name); } catch (error) { toast(T('Remove failed'), error.message); }
                load();
                refreshBadges();
            };
            const verifyItem = item => async () => {
                try { await api('/api/ai/storage/verify', {method: 'POST', body: {item_id: item.id}}); toast(T('Verified'), item.name); } catch (error) { toast(T('Verify failed'), error.message); }
                load();
            };
            const reclaimAll = async () => {
                if (!window.confirm(Tn(reclaim.length, 'Delete {count} file and free {size}? Only duplicates, obsolete models and stale partial downloads are listed here.', 'Delete {count} files and free {size}? Only duplicates, obsolete models and stale partial downloads are listed here.', {size: bytes(reclaimTotal)}))) return;
                for (const entry of reclaim) {
                    try { await api('/api/ai/remove', {method: 'POST', body: {id: entry.id}}); } catch (error) { toast(T('Could not remove a file'), error.message); }
                }
                load();
            };
            sheet.set(newer,
                h('div', {class: 'ais-section'}, h('h3', {text: T('Installed')}),
                    installed.length ? h('div', {class: 'ais-card'}, installed.map(item => h('div', {class: 'ais-row'},
                        h('div', {class: 'ais-row-main'},
                            h('div', {class: 'ais-row-title'}, translateMessage(item.name), chip(bytes(item.size_bytes)), item.verified === true ? chip(T('Verified'), 'ok') : item.verified === null ? chip(T('Checking…')) : chip(T('Not verified'), 'warn'),
                                item.non_commercial ? ncBadge() : null),
                            item.retired ? h('div', {class: 'ais-note warn', text: T('No longer used by the app. You can remove it to free space.')}) : item.features?.length ? h('div', {class: 'ais-row-meta', text: T('Used by: {features}', {features: item.features.map(translateMessage).join(', ')})}) : null,
                            item.missing_companions?.length ? h('div', {class: 'ais-note warn', text: T('Needs {names} to run', {names: item.missing_companions.join(', ')})}) : null,
                            item.path ? h('div', {class: 'ais-path', text: item.path}) : null),
                        item.verified !== true ? h('button', {class: 'ais-btn small', type: 'button', text: T('Verify'), onclick: verifyItem(item)}) : null,
                        h('button', {class: 'ais-btn small danger', type: 'button', text: T('Remove'), onclick: removeItem(item)}))))
                        : emptyState('📦', T('No AI models installed'), T('Set up subtitles and translation to pick models for this PC. Everything else works without them.'),
                            h('button', {class: 'ais-btn primary', type: 'button', text: T('Set up'), onclick: () => window.openAISetup()}))),
                h('div', {class: 'ais-section'}, h('h3', {text: T('Reclaim space')}),
                    reclaim.length ? h('div', {class: 'ais-card'},
                        reclaim.map(entry => h('div', {class: 'ais-row'}, h('div', {class: 'ais-row-main'},
                            h('div', {class: 'ais-row-title'}, translateMessage(entry.reason), chip(bytes(entry.size_bytes))),
                            entry.duplicate_of ? h('div', {class: 'ais-row-meta', text: T('Same file as {place}', {place: entry.duplicate_of})}) : null,
                            h('div', {class: 'ais-path', text: entry.path})))),
                        h('div', {class: 'ais-total', style: 'margin-top:10px'}, h('span', {}, `${T('Total')} `, h('strong', {text: bytes(reclaimTotal)})),
                            h('button', {class: 'ais-btn danger', type: 'button', text: T('Remove all ({size})', {size: bytes(reclaimTotal)}), onclick: reclaimAll})))
                        : h('div', {class: 'ais-card'}, h('p', {class: 'ais-note', text: T('Nothing to reclaim — no duplicate, obsolete or partial model files were found.')}))),
                h('p', {class: 'ais-note'}, T('Models: {models} · Engines: {engines} · Free: {size}', {models: data.models_dir, engines: data.engines_dir, size: bytes(data.disk_free_bytes)})));
            sheet.footer(h('button', {class: 'ais-btn', type: 'button', text: T('Models'), onclick: () => window.openAIEngines()}),
                h('span', {class: 'ais-spacer'}), h('button', {class: 'ais-btn primary', type: 'button', text: T('Done'), onclick: () => sheet.close()}));
            if (!sheet.closed && installed.some(i => i.verified === null)) {
                setTimeout(() => { if (!sheet.closed) load(); }, 1500);
            }
        };
        await load();
    };

    // ------------------------------------------------------------------ choosing a model

    /** One button per model: its name, what makes it different, and a mark on the chosen one.
     *  Each choice is {value, title, note, about, suggestions}. */
    const SUGGESTIONS_NOTE = window.suggestionsNote = T('The suggestions come from our own small tests on songs. A model without one did worse there, or was not tested.');
    window.modelChoices = function modelChoices(choices, value, label, onPick) {
        return h('div', {class: 'ais-choices', role: 'radiogroup', 'aria-label': label}, choices.map(choice => {
            const on = choice.value === value;
            return h('button', {class: `ais-choice${on ? ' active' : ''}`, type: 'button', role: 'radio', 'aria-checked': String(on), onclick: () => onPick(choice.value)},
                h('span', {class: 'ais-choice-title'}, choice.title, choice.note ? h('small', {text: choice.note}) : null),
                choice.suggestions?.length ? h('span', {class: 'ais-suggestions'}, choice.suggestions.map(one => h('span', {class: 'ais-suggestion', text: translateMessage(one.text)}))) : null,
                h('span', {class: 'ais-choice-about', text: choice.about}));
        }));
    };
    /** The models as choices: first the one suggested from the language of the song, then into `language`, then the ones suggested in general. */
    window.suggestedFirst = function suggestedFirst(models, language, from = '') {
        const rank = model => {
            const all = model.suggestions || [];
            if (from && all.some(one => one.from === from)) return 0;
            if (all.some(one => one.language === language)) return 1;
            return all.some(one => !one.language && !one.from) ? 2 : all.length ? 3 : 4;
        };
        return [...models].sort((a, b) => rank(a) - rank(b)).map(modelChoice);
    };
    const modelChoice = model => ({value: model.name ?? model.id, title: model.title || model.name, suggestions: model.suggestions, note: model.size_bytes ? bytes(model.size_bytes) : '',
        about: translateMessage(model.difference) || T('This one is not on the app’s own list, so there is no description of it.')});

    // ------------------------------------------------------------------ AI Engines

    const ENGINE_INFO = {
        ollama: {name: 'Ollama', text: T('Runs the translation models on the GPU.')},
        builtin: {name: T('Built-in engine'), text: T('llama.cpp on the processor, for laptops without a capable GPU.')},
    };

    window.openAIEngines = async function openAIEngines() {
        const sheet = openSheet({icon: '⚙️', title: T('Subtitle & translation models'), subtitle: T('Which local model does each job on this PC.')});
        const appLanguage = document.documentElement.lang;
        const opened = new Set();  // the lists that stay open when the sheet is drawn again
        const load = async () => {
            let engines, profile, models, settings, catalog;
            try {
                [engines, profile, models, settings, catalog] = await Promise.all([
                    api('/api/ai/engines'), api('/api/ai/profile'), api('/api/ai/models'), api('/api/ai/settings'), api('/api/ai/catalog')]);
            } catch (error) { sheet.set(errorNote(error)); return; }
            const engineRows = Object.entries(engines.engines || {}).map(([key, status]) => {
                const info = ENGINE_INFO[key] || {name: key, text: ''};
                const control = action => async () => {
                    try { await api(`/api/ai/engines/${key}/${action}`, {method: 'POST'}); } catch (error) { toast(info.name, error.message); }
                    load();
                };
                const actions = [];
                if (status.installed && key !== 'builtin') {
                    actions.push(status.running
                        ? h('button', {class: 'ais-btn small', type: 'button', text: T('Stop'), onclick: control('stop')})
                        : h('button', {class: 'ais-btn small', type: 'button', text: T('Start'), onclick: control('start')}));
                } else if (!status.installed && status.setup_hint) {
                    actions.push(h('button', {class: 'ais-btn small', type: 'button', text: T('Set up'), onclick: () => window.openAISetup(status.setup_hint)}));
                }
                return h('div', {class: 'ais-row'}, h('div', {class: 'ais-row-main'},
                    h('div', {class: 'ais-row-title'}, info.name, localChip(true),
                        status.running ? chip(T('Running'), 'ok') : status.installed ? chip(T('Installed')) : chip(T('Not installed'))),
                    h('div', {class: 'ais-row-meta', text: [info.text, status.version ? `v${status.version}` : ''].filter(Boolean).join(' · ')})), ...actions);
            });
            // Cohere is offered before it is there, on PCs with a card for it. Picking it opens its download with the size.
            const there = id => (catalog.items || []).some(item => item.id === id && item.status?.installed);
            const onRequest = item => item.backend === 'cohere' && ![item.id, ...item.companions].every(there) && (profile.profile || '').startsWith('gpu');
            const speechItems = (catalog.items || []).filter(item => item.kind === 'asr' && (item.status?.installed || onRequest(item)));
            const roleRows = ['speech', 'translator', 'helper'].map(role => {
                const resolved = profile.roles?.[role] || {};
                const options = role === 'speech'
                    ? window.suggestedFirst(speechItems.map(item => ({...item, title: item.name, name: item.id})), appLanguage).map(choice => {
                        const item = speechItems.find(one => one.id === choice.value);
                        return onRequest(item) ? {...choice, note: T('{size} download', {size: choice.note})} : choice;
                    })
                    : window.suggestedFirst(models.models || [], appLanguage);
                const auto = {value: '', title: T('Choose for me'), about: T('Not sure? Keep this. The app takes the best one for this PC and for the language.')};
                const list = h('details', {class: 'ais-change', open: opened.has(role)}, h('summary', {text: T('Compare and choose')}),
                    window.modelChoices([auto, ...options], settings.roles?.[role] || '', T('Model: {role}', {role: ROLE_LABELS[role]}), async value => {
                        try { await api('/api/ai/settings', {method: 'POST', body: {roles: {[role]: value || null}}}); } catch (error) { toast(T('Models'), error.message); }
                        load();
                        refreshBadges();
                        if (role === 'speech' && speechItems.some(item => item.id === value && onRequest(item))) window.openAISetup(value, {onClose: () => { load(); refreshBadges(); }});
                    }), h('p', {class: 'ais-note', text: SUGGESTIONS_NOTE}));
                list.addEventListener('toggle', () => (list.open ? opened.add(role) : opened.delete(role)));
                return h('div', {class: 'ais-row', style: 'align-items:center'}, h('div', {class: 'ais-row-main'},
                    h('div', {class: 'ais-row-title'}, ROLE_LABELS[role], resolved.available ? localChip(true) : chip(T('Not installed'))),
                    h('div', {class: 'ais-row-meta', text: resolved.available
                        ? `${resolved.title || resolved.model}${resolved.backend ? ` · ${resolved.backend}` : ''}${resolved.eta_seconds ? ` · ${T('{time} per answer', {time: eta(resolved.eta_seconds)})}` : ''}${resolved.vram_gb ? ` · ${resolved.vram_gb} GB VRAM` : ''}`
                        : translateMessage(resolved.error) || T('No local model')}),
                    resolved.available ? list : null),
                    resolved.available ? null : h('button', {class: 'ais-btn small', type: 'button', text: T('Set up'), onclick: () => window.openAISetup(resolved.setup_hint)}));
            });
            const nothingLocal = !Object.values(engines.engines || {}).some(s => s.installed) && !(models.models || []).length;
            sheet.set(
                nothingLocal ? emptyState('🧠', T('No local AI engine yet'), T('Set up subtitles and translation to choose the right models for this PC. Everything else works without them.'),
                    h('button', {class: 'ais-btn primary', type: 'button', text: T('Set up'), onclick: () => window.openAISetup()})) : null,
                h('div', {class: 'ais-section'}, h('h3', {text: T('Engines')}), h('div', {class: 'ais-card'}, engineRows)),
                h('div', {class: 'ais-section'}, h('h3', {text: T('Model roles')}), h('div', {class: 'ais-card'}, roleRows)));
            sheet.footer(h('button', {class: 'ais-btn', type: 'button', text: T('Downloads & Storage'), onclick: () => window.openAIStorage()}),
                h('button', {class: 'ais-btn', type: 'button', text: T('Set up'), onclick: () => window.openAISetup()}),
                h('span', {class: 'ais-spacer'}), h('button', {class: 'ais-btn primary', type: 'button', text: T('Done'), onclick: () => sheet.close()}));
        };
        await load();
    };

    // ------------------------------------------------------------------ model chips

    async function refreshBadges() {
        const chips = document.querySelectorAll('[data-ai-chip]');
        if (!chips.length) return;
        let profile;
        try { profile = await api('/api/ai/profile'); } catch { return; }
        chips.forEach(node => {
            const role = profile.roles?.[node.dataset.aiChip] || {};
            node.classList.toggle('missing', !role.available);
            node.textContent = role.available ? T('AI: {model} · Local', {model: role.title || role.model}) : T('AI: not installed · Set up');
            node.onclick = () => (role.available ? window.openAIEngines() : window.openAISetup(role.setup_hint));
        });
    }
    window.refreshAIBadges = refreshBadges;

    function start() {
        refreshBadges();
        const left = keptRun();
        if (left.length) startRun(left);
        if (window.location.hash === '#ai-setup') {
            history.replaceState(null, '', window.location.pathname + window.location.search);  // once, not after every restart
            window.openAISetup();
        }
        const pack = kept(sessionStorage, UPDATE_KEY);
        kept(sessionStorage, UPDATE_KEY, null);  // once, not after every restart
        if (pack) updatePack(pack, true);
        else if (!left.length) sayNewerPack();
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
})();
