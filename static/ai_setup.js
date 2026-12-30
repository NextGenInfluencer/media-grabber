/* AI Setup, AI Engines and Downloads & Storage sheets, plus first-use notices.
 * Shared by every page. Nothing downloads unless the user presses Install in a sheet that
 * shows the live size, source and license first.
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
    const toast = (title, message) => (typeof window.showToast === 'function' ? window.showToast(title, message) : null);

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

    async function enginePackStatus() {
        try { return await api('/api/ai_status'); } catch { return null; }
    }

    function enginePackPanel(status, onDone) {
        const panel = h('div', {class: 'ais-card'});
        const render = async () => {
            if (status?.is_installing) return renderProgress();
            let notice;
            try { notice = await api('/api/install_ai/notice'); } catch (error) { panel.replaceChildren(errorNote(error)); return; }
            const install = h('button', {class: 'ais-btn primary', type: 'button', text: T('Install AI Engine Pack (~{size})', {size: bytes(notice.approx_download_mb * 1024 ** 2)}),
                disabled: notice.enough_disk === false || Boolean(notice.blocked)});
            install.addEventListener('click', async () => {
                install.disabled = true;
                try {
                    await api('/api/install_ai', {method: 'POST', body: {accept: true, pack: notice.pack}});
                    status = {...(status || {}), is_installing: true};
                    renderProgress();
                } catch (error) { install.disabled = false; panel.append(errorNote(error)); }
            });
            panel.replaceChildren(
                h('div', {class: 'ais-row-title'}, translateMessage(notice.label), localChip(true)),
                h('p', {class: 'ais-note', text: `${translateMessage(notice.summary)} ${translateMessage(notice.reason)}`}),
                h('div', {}, notice.items.map(item => h('div', {class: 'ais-row'},
                    h('div', {class: 'ais-row-main'},
                        h('div', {class: 'ais-row-title'}, translateMessage(item.name), chip(`~${bytes(item.approx_mb * 1024 ** 2)}`)),
                        h('div', {class: 'ais-row-meta'}, translateMessage(item.purpose), ' · ', link(item.license_url, item.license), ' · ', link(item.source, T('source'))))))),
                h('div', {class: 'ais-total'}, h('span', {text: T('Disk needed ~{size} · free {free}', {size: bytes(notice.approx_disk_mb * 1024 ** 2), free: bytes(notice.disk_free_mb === null ? null : notice.disk_free_mb * 1024 ** 2)})}), install),
                notice.blocked ? h('p', {class: 'ais-note warn', text: translateMessage(notice.blocked)}) : null,
                notice.enough_disk === false ? h('p', {class: 'ais-note warn', text: T('Not enough free disk space for this pack.')}) : null,
                h('p', {class: 'ais-note', text: translateMessage(notice.note)}));
        };
        const renderProgress = async () => {
            const bar = h('div', {class: 'ais-progress'}, h('div'));
            const label = h('div', {class: 'ais-row-meta', text: T('Starting…')});
            const log = h('div', {class: 'ais-log'});
            panel.replaceChildren(h('div', {class: 'ais-row-title', text: T('Installing the AI Engine Pack')}), bar, label, log);
            for (;;) {
                const current = await enginePackStatus();
                if (!current) { await sleep(2000); continue; }
                bar.firstChild.style.width = `${current.install_progress || 5}%`;
                label.textContent = translateMessage(current.install_status || '');
                log.textContent = (current.install_log || []).map(translateMessage).join('\n');
                if (!current.is_installing) {
                    if (current.install_error) {
                        bar.classList.add('failed');
                        panel.append(h('p', {class: 'ais-note error', text: translateMessage(current.install_error)}));
                    } else {
                        bar.classList.add('done');
                        panel.append(h('p', {class: 'ais-note', text: T('Installed and verified. Restart the app to load the new AI libraries.')}),
                            h('button', {class: 'ais-btn primary', type: 'button', text: T('Restart now'), onclick: restartApp}));
                        onDone?.();
                    }
                    return;
                }
                await sleep(1500);
            }
        };
        render();
        return panel;
    }

    /** An NVIDIA pack from version 1.2.1 or earlier can lose its second set of NVIDIA files. Only offered here, and only done when pressed. */
    async function smallerPackCard() {
        let offer = null;
        try { offer = (await api('/api/install_ai/smaller')).smaller; } catch { /* nothing to offer */ }
        if (!offer) return null;
        const panel = h('div', {class: 'ais-card'});
        const button = h('button', {class: 'ais-btn', type: 'button', text: T('Make it smaller'), disabled: Boolean(offer.blocked)});
        button.addEventListener('click', async () => {
            button.disabled = true;
            try {
                await api('/api/install_ai', {method: 'POST', body: {accept: true, pack: 'gpu', smaller: true}});
                panel.replaceChildren(enginePackPanel({is_installing: true}));
            } catch (error) { button.disabled = false; panel.append(errorNote(error)); }
        });
        panel.append(
            h('div', {class: 'ais-row-title'}, T('Make the AI pack smaller'), chip(T('frees {size}', {size: bytes(offer.saves_bytes)}))),
            h('p', {class: 'ais-note', text: T('Your AI pack has some files from NVIDIA twice. This downloads about {size}, puts smaller files in their place and removes the second copy. Nothing works differently afterwards, so you can also leave it as it is.', {size: bytes(offer.download_mb * 1024 ** 2)})}),
            offer.blocked ? h('p', {class: 'ais-note warn', text: translateMessage(offer.blocked)}) : null,
            h('div', {class: 'ais-total'}, h('span', {}), button));
        return panel;
    }

    async function restartApp() {
        try { await api('/api/restart', {method: 'POST'}); } catch { /* server going down */ }
        toast(T('Restarting'), T('The app will reload in a few seconds.'));
        setTimeout(() => window.location.reload(), 6000);
    }

    // ------------------------------------------------------------------ AI Setup wizard

    function hardwareCard(profile, onProfile) {
        const hw = profile.hardware || {};
        const select = h('select', {class: 'ais-select', 'aria-label': T('Hardware profile')},
            h('option', {value: '', text: T('Automatic ({profile})', {profile: PROFILE_LABELS[profile.detected_profile] || profile.detected_profile})}),
            (profile.profiles || []).map(name => h('option', {value: name, text: PROFILE_LABELS[name] || name})));
        select.value = profile.override || '';
        select.addEventListener('change', () => onProfile(select.value || null));
        return h('div', {class: 'ais-section'}, h('h3', {text: T('1 · This PC')}),
            h('div', {class: 'ais-card'},
                h('div', {class: 'ais-grid'},
                    h('div', {class: 'ais-stat'}, h('span', {text: T('Graphics')}), h('strong', {text: hw.gpu_name ? `${hw.gpu_name}${hw.vram_gb ? ` · ${Math.round(hw.vram_gb)} GB` : ''}` : T('No dedicated GPU')})),
                    h('div', {class: 'ais-stat'}, h('span', {text: T('Memory')}), h('strong', {text: hw.ram_gb ? `${Math.round(hw.ram_gb)} GB RAM` : T('Unknown')})),
                    h('div', {class: 'ais-stat'}, h('span', {text: T('Free disk')}), h('strong', {text: hw.disk_free_gb ? `${Math.round(hw.disk_free_gb)} GB` : T('Unknown')})),
                    h('div', {class: 'ais-stat'}, h('span', {text: T('Profile')}), h('strong', {text: PROFILE_LABELS[profile.profile] || profile.profile}))),
                h('div', {class: 'ais-row', style: 'margin-top:10px;align-items:center'},
                    h('span', {class: 'ais-row-meta', text: T('Recommended models follow this profile. Override it if detection is wrong.')}), h('span', {class: 'ais-spacer', style: 'flex:1'}), select)));
    }

    function itemRow(itemId, state) {
        const box = h('input', {type: 'checkbox', 'aria-label': T('Install {name}', {name: itemId})});
        const ncBox = h('input', {type: 'checkbox'});
        const title = h('div', {class: 'ais-row-title', text: itemId});
        const meta = h('div', {class: 'ais-row-meta', text: T('Reading live size from the source…')});
        const extra = h('div');
        const bar = h('div', {class: 'ais-progress', hidden: true}, h('div'));
        const status = h('div', {class: 'ais-row-meta'});
        const cancel = h('button', {class: 'ais-btn small', type: 'button', text: T('Cancel'), hidden: true});
        const row = h('div', {class: 'ais-row'}, box, h('div', {class: 'ais-row-main'}, title, meta, extra, bar, status), cancel);
        const entry = {id: itemId, row, box, ncBox, notice: null, bar, status, cancel,
            get selected() { return box.checked && !box.disabled; },
            get ready() { return !entry.notice?.non_commercial || entry.notice.license_accepted || ncBox.checked; }};
        api(`/api/ai/notice/${encodeURIComponent(itemId)}`).then(notice => {
            entry.notice = notice;
            // A model whose own libraries are missing can be installed again: only the missing part downloads.
            const complete = notice.installed && !notice.companions?.some(c => !c.installed);
            // DOM replaceChildren() stringifies null, so drop absent badges first.
            title.replaceChildren(...[translateMessage(notice.name), localChip(notice.local), complete ? chip(T('Installed'), 'ok') : null,
                notice.non_commercial ? ncBadge() : null].filter(Boolean));
            const parts = [];
            if (notice.features?.length) parts.push(T('Unlocks: {features}', {features: notice.features.map(translateMessage).join(', ')}));
            parts.push(complete ? T('Already on this PC') : [T('Download {size}', {size: bytes(notice.download_bytes)}), eta(notice.eta_download_seconds)].filter(Boolean).join(' · '));
            if (notice.vram_gb) parts.push(`${notice.vram_gb} GB VRAM`);
            else if (notice.ram_gb) parts.push(`${notice.ram_gb} GB RAM`);
            meta.replaceChildren(parts.join(' · '));
            const source = notice.source || {};
            extra.replaceChildren(h('div', {class: 'ais-row-meta'},
                T('By'), ' ', link(source.url, source.publisher || T('source')), ` · ${T('License')} `, link(notice.license?.url, notice.license?.name || T('see source')),
                notice.companions?.some(c => !c.installed) ? ` · ${T('includes {names}', {names: notice.companions.filter(c => !c.installed).map(c => c.license?.name ? T('{name} (license: {license})', {name: c.name, license: c.license.name}) : c.name).join(', ')})}` : ''));
            if (notice.non_commercial && !notice.license_accepted) {
                extra.append(h('label', {class: 'ais-check'}, ncBox,
                    h('span', {text: T('I accept this license and will use the model for personal, non-commercial purposes only.')})));
                ncBox.addEventListener('change', state.refresh);
            }
            if (!notice.disk_ok && !complete) extra.append(h('p', {class: 'ais-note warn', text: T('Not enough free disk space for this download.')}));
            box.checked = !complete;
            box.disabled = complete;
            state.refresh();
        }).catch(error => {
            meta.replaceChildren(translateMessage(error.message));
            box.disabled = true;
            state.refresh();
        });
        box.addEventListener('change', state.refresh);
        return entry;
    }

    async function installEntry(entry) {
        entry.bar.hidden = false;
        entry.box.disabled = true;
        entry.status.textContent = T('Starting…');
        const started = await api('/api/ai/install', {method: 'POST', body: {item_id: entry.id, accept_license: true}});
        entry.cancel.hidden = false;
        entry.cancel.onclick = () => api(`/api/ai/jobs/${started.job_id}/cancel`, {method: 'POST'}).catch(() => {});
        for (;;) {
            const job = await api(`/api/ai/jobs/${started.job_id}`);
            entry.bar.firstChild.style.width = `${Math.round((job.progress || 0) * 100)}%`;
            const amount = job.bytes_total ? ` · ${T('{done} of {total}', {done: bytes(job.bytes_done), total: bytes(job.bytes_total)})}` : '';
            entry.status.textContent = `${translateMessage(job.message || job.state)}${amount}`;
            if (!['queued', 'running'].includes(job.state)) {
                entry.cancel.hidden = true;
                if (job.state === 'done') {
                    entry.bar.classList.add('done');
                    entry.bar.firstChild.style.width = '100%';
                    entry.status.textContent = T('Installed and verified');
                    return true;
                }
                entry.bar.classList.add('failed');
                entry.status.textContent = translateMessage(job.error || job.message) || T('Install stopped.');
                return false;
            }
            await sleep(1000);
        }
    }

    // ``pack: false`` is for an item that runs without the AI Engine Pack. ``onClose`` runs when the sheet closes.
    window.openAISetup = async function openAISetup(itemId, {pack: needsPack = true, onClose} = {}) {
        const target = typeof itemId === 'string' && !['ai_setup', 'ai_pack'].includes(itemId) ? itemId : null;
        const sheet = openSheet({icon: '✨', title: target ? T('Set up a local model') : T('Set up subtitles & translation'),
            subtitle: T('Everything runs on your computer. Sizes, sources and licenses are shown before anything downloads.'), onClose});
        const load = async () => {
            let profile, pack;
            try { [profile, pack] = await Promise.all([api('/api/ai/profile'), enginePackStatus()]); } catch (error) {
                sheet.set(errorNote(error)); return;
            }
            const state = {entries: [], installing: false, refresh: () => {}};
            const total = h('strong', {text: '—'});
            const disk = h('span', {class: 'ais-row-meta'});
            const install = h('button', {class: 'ais-btn primary', type: 'button', text: T('Install selected')});
            state.refresh = () => {
                const selected = state.entries.filter(e => e.selected);
                const sum = selected.reduce((acc, e) => acc + (e.notice?.download_bytes || 0), 0);
                total.textContent = selected.length ? bytes(sum) : T('Nothing selected');
                const free = state.entries.find(e => e.notice)?.notice.disk_free_bytes;
                disk.textContent = free ? T('Free on the models drive: {size}', {size: bytes(free)}) : '';
                install.disabled = state.installing || !selected.length || selected.some(e => !e.ready || !e.notice);
            };
            const ids = target ? [target] : (profile.bundle || []).map(item => item.id);
            state.entries = ids.map(id => itemRow(id, state));
            install.addEventListener('click', async () => {
                state.installing = true;
                state.refresh();
                for (const entry of state.entries.filter(e => e.selected)) {
                    try { await installEntry(entry); } catch (error) { entry.status.textContent = translateMessage(error.message); entry.bar.classList.add('failed'); }
                }
                state.installing = false;
                toast(T('Installs finished'), T('Check each row for its result.'));
                refreshBadges();
            });
            const packMissing = needsPack && pack && !pack.all_installed;
            const checklist = state.entries.length
                ? h('div', {class: 'ais-card'}, state.entries.map(e => e.row))
                : emptyState('🌿', T('Essentials profile'), T('This profile uses no local models. Downloads, editing and captions work without AI.'));
            sheet.set(
                packMissing ? h('div', {class: 'ais-section'}, h('h3', {text: T('AI Engine Pack (required first)')}),
                    enginePackPanel(pack, refreshBadges)) : null,
                target ? null : hardwareCard(profile, async value => {
                    try { await api('/api/ai/profile', {method: 'POST', body: {profile: value}}); } catch (error) { toast(T('Profile'), error.message); }
                    load();
                }),
                h('div', {class: 'ais-section'}, h('h3', {text: target ? T('Model') : T('2 · Recommended for {profile}', {profile: PROFILE_LABELS[profile.profile] || profile.profile})}), checklist),
                state.entries.length ? h('div', {class: 'ais-section'}, h('h3', {text: target ? T('Install') : T('3 · Install')}),
                    h('div', {class: 'ais-card'}, h('div', {class: 'ais-total'}, h('span', {}, `${T('Total download')} `, total), disk),
                        h('p', {class: 'ais-note', text: T('Each file is pinned to an exact version and verified (SHA-256) before use. Downloads can be cancelled and resume later.')}))) : null);
            state.refresh();
            sheet.footer(
                h('button', {class: 'ais-btn', type: 'button', text: T('Downloads & Storage'), onclick: () => window.openAIStorage()}),
                h('span', {class: 'ais-spacer'}),
                h('button', {class: 'ais-btn', type: 'button', text: T('Close'), onclick: () => sheet.close()}),
                state.entries.length ? install : null);
        };
        await load();
    };

    // ------------------------------------------------------------------ Downloads & Storage

    window.openAIStorage = async function openAIStorage() {
        const sheet = openSheet({icon: '🗄️', title: T('Downloads & Storage'), subtitle: T('Everything the AI features installed on this PC, and space you can reclaim.')});
        const load = async () => {
            let data;
            try { data = await api('/api/ai/storage'); } catch (error) { sheet.set(errorNote(error)); return; }
            const smaller = await smallerPackCard();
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
            sheet.set(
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
                    smaller,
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
        if (window.location.hash === '#ai-setup') window.openAISetup();
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
})();
