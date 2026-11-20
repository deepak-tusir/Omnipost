// OmniPost Modern Studio - Frontend Application Router & Controller (v3.0)
let currentView = 'dashboard';
let currentMetaTab = 'general';
let currentAccounts = { youtube: [], facebook: [], instagram: [] };
let selectedFile = null;
let isScheduledMode = false;
let pollInterval = null;
let allHistoryPosts = [];
let currentHistFilter = 'ALL';
let calCurrentDate = new Date();

// =============================================================================
// INITIALIZATION & ROUTER
// =============================================================================
document.addEventListener('DOMContentLoaded', () => {
    initViewRouter();
    initDropZone();
    initBulkDropZone();
    initModeSwitcher();
    initMockupListeners();
    initSettingsListeners();
    loadAccounts();
    loadDashboardStats();

    // Set default schedule datetime picker to +30 mins
    setDefaultScheduleTime();

    // Listen to browser back/forward hash changes
    window.addEventListener('hashchange', () => {
        const hash = window.location.hash.replace('#', '');
        if (hash) switchView(hash, false);
    });
});

function initViewRouter() {
    const hash = window.location.hash.replace('#', '');
    const validViews = ['dashboard', 'ai', 'bulk', 'create', 'calendar', 'queue', 'history', 'templates', 'accounts', 'settings'];
    const initialView = validViews.includes(hash) ? hash : 'dashboard';
    switchView(initialView, false);
}

function switchView(viewName, updateHash = true) {
    currentView = viewName;
    if (updateHash) {
        window.location.hash = viewName;
    }

    // 1. Hide all views
    const views = [
        'viewDashboard', 'viewAi', 'viewBulk', 'viewCreate', 'viewCalendar',
        'viewQueue', 'viewHistory', 'viewTemplates',
        'viewAccounts', 'viewSettings'
    ];
    views.forEach(v => {
        const el = document.getElementById(v);
        if (el) el.classList.add('hidden');
    });

    // 2. Unhide target view
    const targetEl = document.getElementById(`view${capitalize(viewName)}`);
    if (targetEl) targetEl.classList.remove('hidden');

    // 3. Update sidebar active state
    document.querySelectorAll('.nav-item').forEach(item => {
        item.className = 'nav-item w-full flex items-center space-x-3 px-3.5 py-2.5 rounded-xl text-xs font-medium text-gray-400 hover:text-gray-200 hover:bg-gray-800/50 transition cursor-pointer';
    });
    const activeNav = document.getElementById(`nav-${viewName}`);
    if (activeNav) {
        activeNav.className = 'nav-item w-full flex items-center space-x-3 px-3.5 py-2.5 rounded-xl text-xs font-medium text-purple-400 bg-purple-600/10 border border-purple-500/20 transition cursor-pointer';
    }

    // 4. Update Header Title & Subtitle
    const viewMeta = {
        dashboard: { title: 'Dashboard Overview', sub: 'System Metrics & Live Activity' },
        ai: { title: 'AI Social Assistant', sub: 'Gemini AI Content Engine & Viral Metadata Generator' },
        bulk: { title: 'Bulk Upload & Scheduling', sub: 'Multi-Video Staging, AI Title Assignment & Batch Scheduling' },
        create: { title: 'Create & Publish Post', sub: 'Multi-Platform Video Studio' },
        calendar: { title: 'Visual Content Calendar', sub: 'Monthly Schedule & Publishing Grid' },
        queue: { title: 'Publishing Queue', sub: 'Auto-Post Slots & Pending Runs' },
        history: { title: 'Drafts & Post History', sub: 'Audit Log & Target Retry Hub' },
        templates: { title: 'Templates & Snippets', sub: 'Reusable Captions & Hashtag Presets' },
        accounts: { title: 'Connected Social Accounts', sub: 'Multi-Channel Social Graph' },
        settings: { title: 'Settings & Credentials', sub: 'API Keys & Engine Preferences' }
    };

    const titleEl = document.getElementById('viewTitle');
    const subEl = document.getElementById('viewSubtitle');
    if (titleEl && viewMeta[viewName]) titleEl.textContent = viewMeta[viewName].title;
    if (subEl && viewMeta[viewName]) subEl.textContent = viewMeta[viewName].sub;

    // 5. Trigger view-specific data fetches
    if (viewName === 'dashboard') loadDashboardStats();
    if (viewName === 'ai') loadAiHistory();
    if (viewName === 'bulk') { loadBulkBatches(); renderBulkAccounts(); }
    if (viewName === 'calendar') renderCalendar();
    if (viewName === 'queue') { loadQueueSettings(); loadQueueItems(); }
    if (viewName === 'history') loadHistoryPosts();
    if (viewName === 'templates') loadTemplates();
    if (viewName === 'accounts') loadAccounts();
    if (viewName === 'settings') loadSettings();

    if (window.lucide) lucide.createIcons();
}

function capitalize(s) {
    if (!s) return '';
    return s.charAt(0).toUpperCase() + s.slice(1);
}

function setDefaultScheduleTime(targetDate = null) {
    const input = document.getElementById('scheduleTime');
    if (!input) return;
    const date = targetDate || new Date();
    if (!targetDate) date.setMinutes(date.getMinutes() + 30);
    const localIso = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    input.value = localIso;
    input.min = new Date(Date.now() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

// =============================================================================
// PLATFORM TABS & LIVE MOCKUP PREVIEW
// =============================================================================
function switchMetaTab(tabName) {
    currentMetaTab = tabName;
    const tabs = ['general', 'youtube', 'facebook', 'instagram'];
    
    tabs.forEach(t => {
        const btn = document.getElementById(`tabBtn-${t}`);
        const content = document.getElementById(`metaTab-${t}`);
        if (btn) {
            btn.className = (t === tabName)
                ? 'meta-tab-btn py-2 px-3 text-xs font-medium border-b-2 border-purple-500 text-purple-300 transition flex items-center space-x-1.5 cursor-pointer'
                : 'meta-tab-btn py-2 px-3 text-xs font-medium border-b-2 border-transparent text-gray-400 hover:text-gray-200 transition flex items-center space-x-1.5 cursor-pointer';
        }
        if (content) {
            if (t === tabName) content.classList.remove('hidden');
            else content.classList.add('hidden');
        }
    });

    // Show "Copy from General" button only on platform override tabs
    const copyBtn = document.getElementById('copyFromGenBtn');
    if (copyBtn) {
        if (tabName !== 'general') copyBtn.classList.remove('hidden');
        else copyBtn.classList.add('hidden');
    }
}

function copyGeneralToCurrentTab() {
    const baseTitle = document.getElementById('title')?.value || '';
    const baseCaption = document.getElementById('caption')?.value || '';
    const baseTags = document.getElementById('tags')?.value || '';

    if (currentMetaTab === 'youtube') {
        const ytTitle = document.getElementById('ytCustomTitle');
        const ytDesc = document.getElementById('ytCustomDesc');
        const ytTags = document.getElementById('ytCustomTags');
        if (ytTitle) ytTitle.value = baseTitle;
        if (ytDesc) ytDesc.value = baseCaption;
        if (ytTags) ytTags.value = baseTags.replace(/#/g, '');
        updateMockups();
    } else if (currentMetaTab === 'facebook') {
        const fbDesc = document.getElementById('fbCustomDesc');
        const fbTags = document.getElementById('fbCustomTags');
        if (fbDesc) fbDesc.value = baseCaption;
        if (fbTags) fbTags.value = baseTags;
        updateMockups();
    } else if (currentMetaTab === 'instagram') {
        const igCaption = document.getElementById('igCustomCaption');
        if (igCaption) igCaption.value = `${baseCaption}\n\n${baseTags}`;
    }
}

function toggleMockupPreview() {
    const container = document.getElementById('mockupContainer');
    const chevron = document.getElementById('mockupChevron');
    if (!container) return;
    const isHidden = container.classList.contains('hidden');
    if (isHidden) {
        container.classList.remove('hidden');
        if (chevron) chevron.classList.add('rotate-180');
        updateMockups();
    } else {
        container.classList.add('hidden');
        if (chevron) chevron.classList.remove('rotate-180');
    }
}

function initMockupListeners() {
    const title = document.getElementById('title');
    const ytCustomTitle = document.getElementById('ytCustomTitle');
    const caption = document.getElementById('caption');
    const fbCustomDesc = document.getElementById('fbCustomDesc');

    [title, ytCustomTitle, caption, fbCustomDesc].forEach(el => {
        if (el) el.addEventListener('input', updateMockups);
    });
}

function updateMockups() {
    const ytTitleEl = document.getElementById('mockupYtTitle');
    const fbDescEl = document.getElementById('mockupFbDesc');

    const ytCustom = document.getElementById('ytCustomTitle')?.value.trim();
    const genTitle = document.getElementById('title')?.value.trim();
    const effectiveYtTitle = ytCustom || genTitle || 'Your video title will show here #Shorts';

    if (ytTitleEl) {
        ytTitleEl.textContent = effectiveYtTitle.includes('#Shorts') ? effectiveYtTitle : `${effectiveYtTitle} #Shorts`;
    }

    const fbCustom = document.getElementById('fbCustomDesc')?.value.trim();
    const genCaption = document.getElementById('caption')?.value.trim();
    const effectiveFbDesc = fbCustom || genCaption || 'Your caption description will display here...';

    if (fbDescEl) {
        fbDescEl.textContent = effectiveFbDesc;
    }
}

// =============================================================================
// VIDEO DRAG & DROP & PREVIEW
// =============================================================================
function initDropZone() {
    const dropZone = document.getElementById('dropZone');
    const videoInput = document.getElementById('videoInput');
    const dropPrompt = document.getElementById('dropPrompt');
    const previewContainer = document.getElementById('previewContainer');
    const videoPreview = document.getElementById('videoPreview');
    const metaFileName = document.getElementById('metaFileName');
    const metaFileSize = document.getElementById('metaFileSize');
    const removeVideoBtn = document.getElementById('removeVideoBtn');
    const titleInput = document.getElementById('title');
    const titleCounter = document.getElementById('titleCounter');

    if (!dropZone || !videoInput) return;

    dropZone.addEventListener('click', (e) => {
        if (!selectedFile && e.target !== removeVideoBtn) videoInput.click();
    });

    ['dragenter', 'dragover'].forEach(name => {
        dropZone.addEventListener(name, (e) => {
            e.preventDefault();
            dropZone.classList.add('border-purple-500', 'bg-purple-950/20');
        });
    });

    ['dragleave', 'drop'].forEach(name => {
        dropZone.addEventListener(name, (e) => {
            e.preventDefault();
            dropZone.classList.remove('border-purple-500', 'bg-purple-950/20');
        });
    });

    dropZone.addEventListener('drop', (e) => {
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
            handleSelectedFile(e.dataTransfer.files[0]);
        }
    });

    videoInput.addEventListener('change', () => {
        if (videoInput.files && videoInput.files.length > 0) {
            handleSelectedFile(videoInput.files[0]);
        }
    });

    function handleSelectedFile(file) {
        if (!file.type.startsWith('video/')) {
            alert('Please select a valid video file (MP4, MOV, WebM).');
            return;
        }
        selectedFile = file;
        metaFileName.textContent = file.name;
        metaFileSize.textContent = `${(file.size / (1024 * 1024)).toFixed(2)} MB`;
        videoPreview.src = URL.createObjectURL(file);
        dropPrompt.classList.add('hidden');
        previewContainer.classList.remove('hidden');

        if (titleInput && !titleInput.value) {
            const rawName = file.name.replace(/\.[^/.]+$/, "").replace(/[_-]/g, " ");
            titleInput.value = rawName.substring(0, 80);
            if (titleCounter) titleCounter.textContent = `${titleInput.value.length} / 100`;
            updateMockups();
        }
        if (window.lucide) lucide.createIcons();
    }

    if (removeVideoBtn) {
        removeVideoBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            selectedFile = null;
            videoInput.value = '';
            videoPreview.src = '';
            previewContainer.classList.add('hidden');
            dropPrompt.classList.remove('hidden');
        });
    }

    if (titleInput && titleCounter) {
        titleInput.addEventListener('input', () => {
            titleCounter.textContent = `${titleInput.value.length} / 100`;
        });
    }
}

// =============================================================================
// MODE SWITCHER (IMMEDIATE VS SCHEDULE)
// =============================================================================
function initModeSwitcher() {
    const modePostNow = document.getElementById('modePostNow');
    const modeSchedule = document.getElementById('modeSchedule');
    const scheduleTimeContainer = document.getElementById('scheduleTimeContainer');
    const publishBtnText = document.getElementById('publishBtnText');

    if (!modePostNow || !modeSchedule) return;

    modePostNow.addEventListener('click', () => {
        isScheduledMode = false;
        modePostNow.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 bg-purple-600 text-white shadow cursor-pointer';
        modeSchedule.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 text-gray-400 hover:text-white cursor-pointer';
        scheduleTimeContainer.classList.add('hidden');
        if (publishBtnText) publishBtnText.textContent = '🚀 Publish Everywhere';
    });

    modeSchedule.addEventListener('click', () => {
        isScheduledMode = true;
        modeSchedule.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 bg-purple-600 text-white shadow cursor-pointer';
        modePostNow.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 text-gray-400 hover:text-white cursor-pointer';
        scheduleTimeContainer.classList.remove('hidden');
        if (publishBtnText) publishBtnText.textContent = '⏰ Schedule Across Accounts';
    });

    const selectAllBtn = document.getElementById('selectAllAccountsBtn');
    const deselectAllBtn = document.getElementById('deselectAllAccountsBtn');
    if (selectAllBtn) {
        selectAllBtn.addEventListener('click', () => {
            document.querySelectorAll('.account-checkbox').forEach(cb => cb.checked = true);
        });
    }
    if (deselectAllBtn) {
        deselectAllBtn.addEventListener('click', () => {
            document.querySelectorAll('.account-checkbox').forEach(cb => cb.checked = false);
        });
    }
}

// =============================================================================
// ACCOUNTS LOADING & CHECKLIST RENDERING
// =============================================================================
async function loadAccounts() {
    try {
        const res = await fetch('/api/accounts');
        currentAccounts = await res.json();
        renderAccountsChecklist();
        renderAccountsViewLists();

        const ytCount = (currentAccounts.youtube || []).length;
        const fbCount = (currentAccounts.facebook || []).length;
        const igCount = (currentAccounts.instagram || []).length;

        const ytBadge = document.getElementById('topYtCount');
        const fbBadge = document.getElementById('topFbCount');
        const igBadge = document.getElementById('topIgCount');
        if (ytBadge) ytBadge.textContent = `YouTube (${ytCount})`;
        if (fbBadge) fbBadge.textContent = `Facebook (${fbCount})`;
        if (igBadge) igBadge.textContent = `Instagram (${igCount})`;
    } catch (e) {
        console.error('Failed to load accounts:', e);
    }
}

function renderAccountsChecklist() {
    const container = document.getElementById('accountTargetsContainer');
    if (!container) return;

    const ytList = currentAccounts.youtube || [];
    const igList = currentAccounts.instagram || [];
    const fbList = currentAccounts.facebook || [];

    if (ytList.length === 0 && igList.length === 0 && fbList.length === 0) {
        container.innerHTML = `
            <div class="text-center py-6 space-y-2">
                <p class="text-xs text-gray-400">No social accounts connected yet.</p>
                <button type="button" onclick="switchView('accounts')" class="text-xs text-purple-400 underline font-mono">Connect Facebook or YouTube now →</button>
            </div>
        `;
        return;
    }

    let html = '';

    if (ytList.length > 0) {
        html += `
            <div>
                <div class="text-[11px] font-semibold uppercase tracking-wider text-red-400 mb-2 flex items-center">
                    <i data-lucide="youtube" class="w-3.5 h-3.5 mr-1.5"></i> YouTube Channels (${ytList.length})
                </div>
                <div class="space-y-1.5">
                    ${ytList.map(a => `
                        <label class="flex items-center justify-between p-2.5 rounded-xl border border-gray-800 hover:border-gray-700 bg-gray-900/60 cursor-pointer transition">
                            <div class="flex items-center space-x-2 text-xs">
                                <span class="w-2 h-2 rounded-full bg-red-500"></span>
                                <span class="font-medium text-white">${escapeHtml(a.name)}</span>
                            </div>
                            <input type="checkbox" name="target_account" data-platform="youtube" data-id="${a.id}" data-name="${escapeHtml(a.name)}" checked class="account-checkbox w-4 h-4 rounded border-gray-700 text-purple-600 focus:ring-purple-500 bg-gray-800">
                        </label>
                    `).join('')}
                </div>
            </div>
        `;
    }

    if (fbList.length > 0) {
        html += `
            <div>
                <div class="text-[11px] font-semibold uppercase tracking-wider text-blue-400 mb-2 flex items-center">
                    <i data-lucide="facebook" class="w-3.5 h-3.5 mr-1.5"></i> Facebook Pages (${fbList.length})
                </div>
                <div class="space-y-1.5">
                    ${fbList.map(a => `
                        <label class="flex items-center justify-between p-2.5 rounded-xl border border-gray-800 hover:border-gray-700 bg-gray-900/60 cursor-pointer transition">
                            <div class="flex items-center space-x-2 text-xs">
                                <span class="w-2 h-2 rounded-full bg-blue-500"></span>
                                <span class="font-medium text-white">${escapeHtml(a.name)}</span>
                            </div>
                            <input type="checkbox" name="target_account" data-platform="facebook" data-id="${a.id}" data-name="${escapeHtml(a.name)}" checked class="account-checkbox w-4 h-4 rounded border-gray-700 text-purple-600 focus:ring-purple-500 bg-gray-800">
                        </label>
                    `).join('')}
                </div>
            </div>
        `;
    }

    if (igList.length > 0) {
        html += `
            <div>
                <div class="text-[11px] font-semibold uppercase tracking-wider text-pink-400 mb-2 flex items-center">
                    <i data-lucide="instagram" class="w-3.5 h-3.5 mr-1.5"></i> Instagram Accounts (${igList.length})
                </div>
                <div class="space-y-1.5">
                    ${igList.map(a => `
                        <label class="flex items-center justify-between p-2.5 rounded-xl border border-gray-800 hover:border-gray-700 bg-gray-900/60 cursor-pointer transition">
                            <div class="flex items-center space-x-2 text-xs">
                                <span class="w-2 h-2 rounded-full bg-pink-500"></span>
                                <span class="font-medium text-white">${escapeHtml(a.name)}</span>
                            </div>
                            <input type="checkbox" name="target_account" data-platform="instagram" data-id="${a.id}" data-name="${escapeHtml(a.name)}" checked class="account-checkbox w-4 h-4 rounded border-gray-700 text-purple-600 focus:ring-purple-500 bg-gray-800">
                        </label>
                    `).join('')}
                </div>
            </div>
        `;
    }

    container.innerHTML = html;
    if (window.lucide) lucide.createIcons();
}

function renderAccountsViewLists() {
    const ytCont = document.getElementById('mainYtList');
    const igCont = document.getElementById('mainIgList');
    const fbCont = document.getElementById('mainFbList');

    const renderList = (items, platform, color) => {
        if (!items || items.length === 0) {
            return `<div class="p-3 bg-gray-900/40 rounded-xl border border-gray-800 text-gray-500 text-xs font-mono">No ${platform} accounts connected.</div>`;
        }
        return items.map(a => `
            <div class="flex items-center justify-between p-3 rounded-xl bg-gray-900/70 border border-gray-800">
                <div class="flex items-center space-x-3">
                    <span class="w-2.5 h-2.5 rounded-full ${color}"></span>
                    <div>
                        <div class="font-medium text-white text-xs">${escapeHtml(a.name)}</div>
                        <div class="text-[10px] text-gray-500 font-mono">ID: ${a.id}</div>
                    </div>
                </div>
                <button type="button" onclick="deleteAccount('${platform}', '${a.id}')" class="text-xs text-red-400 hover:text-red-300 font-mono p-1 rounded hover:bg-red-950/30 transition cursor-pointer">
                    <i data-lucide="trash-2" class="w-4 h-4"></i>
                </button>
            </div>
        `).join('');
    };

    if (ytCont) ytCont.innerHTML = renderList(currentAccounts.youtube, 'youtube', 'bg-red-500');
    if (igCont) igCont.innerHTML = renderList(currentAccounts.instagram, 'instagram', 'bg-pink-500');
    if (fbCont) fbCont.innerHTML = renderList(currentAccounts.facebook, 'facebook', 'bg-blue-500');

    if (window.lucide) lucide.createIcons();
}

async function deleteAccount(platform, accountId) {
    if (!confirm(`Are you sure you want to disconnect this ${platform} account?`)) return;
    try {
        const res = await fetch(`/api/accounts/${platform}/${accountId}`, { method: 'DELETE' });
        if (res.ok) {
            await loadAccounts();
        } else {
            alert('Failed to delete account');
        }
    } catch (e) {
        alert(`Error deleting account: ${e.message}`);
    }
}

async function syncMetaAccounts() {
    const btn = document.getElementById('syncMetaBtnMain');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = 'Syncing Meta...';
    }
    try {
        const res = await fetch('/api/accounts/sync-meta', { method: 'POST' });
        const data = await res.json();
        if (res.ok) {
            alert(`Meta Sync Success! Synced ${data.synced_facebook_pages} FB Pages & ${data.synced_instagram_accounts} IG accounts.`);
            await loadAccounts();
        } else {
            alert(`Sync Failed: ${data.detail || 'Unknown error'}`);
        }
    } catch (e) {
        alert(`Network error syncing Meta: ${e.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<i data-lucide="refresh-cw" class="w-4 h-4 mr-2"></i><span>Sync Meta (FB Pages & Instagram)</span>';
            if (window.lucide) lucide.createIcons();
        }
    }
}

async function connectYouTubeChannel() {
    const label = prompt('Enter a label or Channel Name for this YouTube Channel:', 'My Channel');
    if (!label) return;
    try {
        const res = await fetch('/api/accounts/auth-youtube', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ label })
        });
        const data = await res.json();
        if (res.ok) {
            alert(`✓ Connected YouTube Channel: ${data.account.name}`);
            await loadAccounts();
        } else {
            alert(`YouTube Auth Failed: ${data.detail || 'Unknown error'}`);
        }
    } catch (e) {
        alert(`Error connecting YouTube: ${e.message}`);
    }
}

async function addManualPageId() {
    const input = document.getElementById('manualPageIdInputMain');
    const pageId = input ? input.value.trim() : '';
    if (!pageId) {
        alert('Please enter a Facebook Page ID.');
        return;
    }
    try {
        const res = await fetch('/api/accounts/add-facebook-page', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ page_id: pageId })
        });
        const data = await res.json();
        if (res.ok) {
            alert(`✓ Successfully added Page: ${data.account.name}`);
            input.value = '';
            await loadAccounts();
        } else {
            alert(`Failed: ${data.detail || 'Could not fetch page'}`);
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

// =============================================================================
// PUBLISH / SCHEDULE PIPELINE EXECUTION
// =============================================================================
const uploadForm = document.getElementById('uploadForm');
if (uploadForm) {
    uploadForm.addEventListener('submit', async (e) => {
        e.preventDefault();

        if (!selectedFile) {
            alert('Please select or drag a video file first.');
            return;
        }

        const selectedAccounts = [];
        document.querySelectorAll('.account-checkbox:checked').forEach(cb => {
            selectedAccounts.push({
                platform: cb.dataset.platform,
                account_id: cb.dataset.id,
                name: cb.dataset.name
            });
        });

        if (selectedAccounts.length === 0) {
            alert('Please select at least one target account destination.');
            return;
        }

        // Platform metadata overrides
        const platformMetadata = {
            youtube: {
                title: document.getElementById('ytCustomTitle')?.value.trim() || '',
                description: document.getElementById('ytCustomDesc')?.value.trim() || '',
                tags: document.getElementById('ytCustomTags')?.value.trim() || ''
            },
            facebook: {
                description: document.getElementById('fbCustomDesc')?.value.trim() || '',
                tags: document.getElementById('fbCustomTags')?.value.trim() || ''
            },
            instagram: {
                caption: document.getElementById('igCustomCaption')?.value.trim() || ''
            }
        };

        const formData = new FormData();
        formData.append('video', selectedFile);
        formData.append('title', document.getElementById('title').value.trim());
        formData.append('caption', document.getElementById('caption').value.trim());
        formData.append('tags', document.getElementById('tags').value.trim());
        formData.append('privacy', document.getElementById('privacy').value);
        formData.append('targets', JSON.stringify(selectedAccounts));
        formData.append('platform_metadata', JSON.stringify(platformMetadata));

        if (isScheduledMode) {
            const schedTimeVal = document.getElementById('scheduleTime').value;
            if (!schedTimeVal) {
                alert('Please select a target date and time.');
                return;
            }
            formData.append('is_scheduled', 'true');
            formData.append('schedule_time', new Date(schedTimeVal).toISOString());
        } else {
            formData.append('is_scheduled', 'false');
        }

        const publishBtn = document.getElementById('publishBtn');
        const publishBtnText = document.getElementById('publishBtnText');
        publishBtn.disabled = true;
        publishBtnText.textContent = isScheduledMode ? 'Scheduling...' : 'Uploading & Queuing...';

        try {
            const res = await fetch('/api/publish', {
                method: 'POST',
                body: formData
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Publishing request failed');

            if (data.scheduled) {
                alert(`✓ Post Scheduled successfully for ${data.job.scheduled_time}!`);
                publishBtn.disabled = false;
                publishBtnText.textContent = '⏰ Schedule Across Accounts';
                switchView('queue');
                return;
            }

            // Start Job Tracker
            startJobTracker(data.job_id);

        } catch (err) {
            alert(`Error: ${err.message}`);
            publishBtn.disabled = false;
            publishBtnText.textContent = '🚀 Publish Everywhere';
        }
    });
}

function startJobTracker(jobId) {
    const jobTrackerCard = document.getElementById('jobTrackerCard');
    const jobStatusBadge = document.getElementById('jobStatusBadge');
    const progressBar = document.getElementById('progressBar');
    const progressPercent = document.getElementById('progressPercent');
    const progressMessage = document.getElementById('progressMessage');
    const logTerminal = document.getElementById('logTerminal');
    const resultsBox = document.getElementById('resultsBox');
    const resultsLinks = document.getElementById('resultsLinks');

    if (jobTrackerCard) jobTrackerCard.classList.remove('hidden');
    if (logTerminal) logTerminal.innerHTML = '<div class="text-purple-400">Initializing multi-account upload stream...</div>';
    if (resultsBox) resultsBox.classList.add('hidden');
    if (resultsLinks) resultsLinks.innerHTML = '';

    if (pollInterval) clearInterval(pollInterval);

    pollInterval = setInterval(async () => {
        try {
            const res = await fetch(`/api/jobs/${jobId}`);
            if (!res.ok) return;
            const job = await res.json();

            if (progressBar) progressBar.style.width = `${job.progress}%`;
            if (progressPercent) progressPercent.textContent = `${job.progress}%`;

            if (job.status === 'QUEUED') {
                if (progressMessage) progressMessage.textContent = 'Job queued in background...';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-blue-500/20 text-blue-400 border border-blue-500/30';
                    jobStatusBadge.textContent = 'Queued';
                }
            } else if (job.status === 'RUNNING') {
                if (progressMessage) progressMessage.textContent = 'Uploading to destinations...';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-purple-500/20 text-purple-400 border border-purple-500/30';
                    jobStatusBadge.textContent = 'Uploading';
                }
            } else if (job.status === 'SUCCESS') {
                if (progressMessage) progressMessage.textContent = '✓ All uploads completed successfully!';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
                    jobStatusBadge.textContent = 'Success';
                }
                clearInterval(pollInterval);
                finishJob(job);
            } else if (job.status === 'PARTIAL') {
                if (progressMessage) progressMessage.textContent = 'Finished with some platform warnings/errors.';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-400 border border-amber-500/30';
                    jobStatusBadge.textContent = 'Partial Success';
                }
                clearInterval(pollInterval);
                finishJob(job);
            } else if (job.status === 'FAILED') {
                if (progressMessage) progressMessage.textContent = '❌ Upload failed across all targets.';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-red-500/20 text-red-400 border border-red-500/30';
                    jobStatusBadge.textContent = 'Failed';
                }
                clearInterval(pollInterval);
                finishJob(job);
            }

            // Stream logs
            if (logTerminal && job.logs) {
                logTerminal.innerHTML = job.logs.map(l => {
                    let color = 'text-gray-300';
                    if (l.includes('✅')) color = 'text-emerald-400 font-medium';
                    else if (l.includes('❌')) color = 'text-red-400 font-medium';
                    else if (l.includes('⚠️')) color = 'text-yellow-400 font-medium';
                    else if (l.includes('▶')) color = 'text-purple-300';
                    return `<div class="${color}">${escapeHtml(l)}</div>`;
                }).join('');
                logTerminal.scrollTop = logTerminal.scrollHeight;
            }

        } catch (e) {
            console.error('Polling error:', e);
        }
    }, 1200);
}

function finishJob(job) {
    const publishBtn = document.getElementById('publishBtn');
    const publishBtnText = document.getElementById('publishBtnText');
    if (publishBtn) publishBtn.disabled = false;
    if (publishBtnText) publishBtnText.textContent = '🚀 Publish Everywhere';

    const resultsBox = document.getElementById('resultsBox');
    const resultsLinks = document.getElementById('resultsLinks');

    if (job.results && Object.keys(job.results).length > 0) {
        if (resultsBox) resultsBox.classList.remove('hidden');
        if (resultsLinks) {
            resultsLinks.innerHTML = Object.entries(job.results).map(([target, url]) => `
                <div class="flex items-center justify-between p-2 rounded-lg bg-black/60 border border-gray-800">
                    <span class="text-white font-medium">${escapeHtml(target)}</span>
                    <a href="${url}" target="_blank" class="text-purple-400 hover:text-purple-300 underline flex items-center space-x-1">
                        <span>Open Video</span>
                        <i data-lucide="external-link" class="w-3 h-3"></i>
                    </a>
                </div>
            `).join('');
            if (window.lucide) lucide.createIcons();
        }
    }
    loadDashboardStats();
}

// =============================================================================
// SAVE CURRENT POST AS DRAFT
// =============================================================================
async function saveCurrentAsDraft() {
    const title = document.getElementById('title')?.value.trim() || 'Untitled Draft';
    const caption = document.getElementById('caption')?.value.trim() || '';
    const tags = document.getElementById('tags')?.value.trim() || '';
    const privacy = document.getElementById('privacy')?.value || 'public';

    const selectedAccounts = [];
    document.querySelectorAll('.account-checkbox:checked').forEach(cb => {
        selectedAccounts.push({
            platform: cb.dataset.platform,
            account_id: cb.dataset.id,
            name: cb.dataset.name
        });
    });

    const platformMetadata = {
        youtube: {
            title: document.getElementById('ytCustomTitle')?.value.trim() || '',
            description: document.getElementById('ytCustomDesc')?.value.trim() || '',
            tags: document.getElementById('ytCustomTags')?.value.trim() || ''
        },
        facebook: {
            description: document.getElementById('fbCustomDesc')?.value.trim() || '',
            tags: document.getElementById('fbCustomTags')?.value.trim() || ''
        },
        instagram: {
            caption: document.getElementById('igCustomCaption')?.value.trim() || ''
        }
    };

    const formData = new FormData();
    formData.append('title', title);
    formData.append('caption', caption);
    formData.append('tags', tags);
    formData.append('privacy', privacy);
    formData.append('targets', JSON.stringify(selectedAccounts));
    formData.append('platform_metadata', JSON.stringify(platformMetadata));

    if (selectedFile) {
        formData.append('video', selectedFile);
    }

    try {
        const res = await fetch('/api/drafts', { method: 'POST', body: formData });
        const data = await res.json();
        if (res.ok) {
            alert('✓ Draft saved successfully!');
            loadDashboardStats();
        } else {
            alert(`Failed to save draft: ${data.detail || 'Error'}`);
        }
    } catch (e) {
        alert(`Error saving draft: ${e.message}`);
    }
}

// =============================================================================
// DASHBOARD STATS
// =============================================================================
async function loadDashboardStats() {
    try {
        const res = await fetch('/api/dashboard/stats');
        const stats = await res.json();

        const totalEl = document.getElementById('statTotalPosts');
        const pubEl = document.getElementById('statPublished');
        const schedEl = document.getElementById('statScheduled');
        const draftsEl = document.getElementById('statDrafts');
        const queueBadge = document.getElementById('sidebarQueueBadge');

        if (totalEl) totalEl.textContent = stats.total_posts || 0;
        if (pubEl) pubEl.textContent = stats.published || 0;
        if (schedEl) schedEl.textContent = stats.scheduled || 0;
        if (draftsEl) draftsEl.textContent = stats.drafts || 0;
        if (queueBadge) queueBadge.textContent = stats.scheduled || 0;

        // Upcoming posts in dashboard
        const dashUpcoming = document.getElementById('dashUpcomingList');
        if (dashUpcoming) {
            if (!stats.upcoming || stats.upcoming.length === 0) {
                dashUpcoming.innerHTML = `<div class="text-xs text-gray-500 font-mono py-6 text-center">No scheduled posts in queue.</div>`;
            } else {
                dashUpcoming.innerHTML = stats.upcoming.map(u => {
                    const targetsStr = (u.targets || []).map(t => t.name || t.platform).join(', ');
                    const dateFormatted = new Date(u.scheduled_time).toLocaleString();
                    return `
                        <div class="p-3 rounded-xl bg-gray-900/60 border border-gray-800 flex items-center justify-between">
                            <div class="space-y-0.5">
                                <div class="text-xs font-semibold text-white truncate max-w-[280px]">${escapeHtml(u.title)}</div>
                                <div class="text-[10px] text-gray-400 font-mono">${dateFormatted} • Targets: ${escapeHtml(targetsStr)}</div>
                            </div>
                            <span class="text-[10px] font-mono px-2 py-0.5 rounded-full bg-blue-500/20 text-blue-400 border border-blue-500/30">Scheduled</span>
                        </div>
                    `;
                }).join('');
            }
        }
    } catch (e) {
        console.error('Error fetching dashboard stats:', e);
    }
}

// =============================================================================
// CONTENT CALENDAR
// =============================================================================
async function renderCalendar() {
    const grid = document.getElementById('calendarGrid');
    const titleEl = document.getElementById('calCurrentMonthTitle');
    if (!grid) return;

    const year = calCurrentDate.getFullYear();
    const month = calCurrentDate.getMonth();
    const monthNames = [
        'January', 'February', 'March', 'April', 'May', 'June',
        'July', 'August', 'September', 'October', 'November', 'December'
    ];
    if (titleEl) titleEl.textContent = `${monthNames[month]} ${year}`;

    // Fetch calendar events from API
    let events = [];
    try {
        const res = await fetch('/api/calendar/events');
        events = await res.json();
    } catch (e) {
        console.error('Failed to fetch calendar events:', e);
    }

    // Days calculation
    const firstDayIndex = new Date(year, month, 1).getDay();
    const totalDays = new Date(year, month + 1, 0).getDate();
    const today = new Date();

    let html = '';

    // Empty cells before start day
    for (let i = 0; i < firstDayIndex; i++) {
        html += `<div class="bg-gray-900/20 border border-gray-800/40 rounded-xl p-2 min-h-[90px] opacity-30"></div>`;
    }

    // Days of current month
    for (let day = 1; day <= totalDays; day++) {
        const dateStr = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
        const isToday = today.getFullYear() === year && today.getMonth() === month && today.getDate() === day;

        // Match events for this date
        const dayEvents = events.filter(ev => ev.start && ev.start.startsWith(dateStr));

        html += `
            <div onclick="calendarDayClicked('${dateStr}')" class="bg-gray-900/60 border ${isToday ? 'border-purple-500 ring-1 ring-purple-500' : 'border-gray-800'} hover:border-purple-500/60 rounded-xl p-2 min-h-[95px] flex flex-col justify-between transition cursor-pointer group">
                <div class="flex items-center justify-between">
                    <span class="text-xs font-mono font-semibold ${isToday ? 'text-purple-400 font-bold' : 'text-gray-400'}">${day}</span>
                    <span class="text-[9px] text-gray-600 opacity-0 group-hover:opacity-100 transition font-mono">+ Add</span>
                </div>
                <div class="space-y-1 mt-1 overflow-y-auto max-h-16">
                    ${dayEvents.map(ev => {
                        let badgeColor = 'bg-blue-600/20 text-blue-300 border-blue-500/30';
                        if (ev.status === 'PUBLISHED' || ev.status === 'SUCCESS') badgeColor = 'bg-emerald-600/20 text-emerald-300 border-emerald-500/30';
                        else if (ev.status === 'FAILED') badgeColor = 'bg-red-600/20 text-red-300 border-red-500/30';
                        else if (ev.status === 'DRAFT') badgeColor = 'bg-amber-600/20 text-amber-300 border-amber-500/30';

                        return `
                            <div onclick="event.stopPropagation(); openPostDetailModal('${ev.id}')" class="text-[10px] truncate p-1 rounded border ${badgeColor} font-sans hover:scale-105 transition">
                                ${escapeHtml(ev.title)}
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
        `;
    }

    grid.innerHTML = html;
}

function navigateCalendar(offset) {
    if (offset === 0) {
        calCurrentDate = new Date();
    } else {
        calCurrentDate.setMonth(calCurrentDate.getMonth() + offset);
    }
    renderCalendar();
}

function calendarDayClicked(dateStr) {
    setDefaultScheduleTime(new Date(`${dateStr}T12:00:00`));
    const modeSched = document.getElementById('modeSchedule');
    if (modeSched) modeSched.click();
    switchView('create');
}

// =============================================================================
// PUBLISHING QUEUE & AUTO-POST SLOTS
// =============================================================================
async function loadQueueSettings() {
    try {
        const res = await fetch('/api/queue/settings');
        const s = await res.json();
        const slotsInput = document.getElementById('queueSlotsInput');
        const tzInput = document.getElementById('queueTimezoneInput');
        const activeToggle = document.getElementById('queueActiveToggle');

        if (slotsInput) slotsInput.value = (s.slots || []).join(', ');
        if (tzInput) tzInput.value = s.timezone || 'Asia/Kolkata';
        if (activeToggle) activeToggle.checked = Boolean(s.is_active);
    } catch (e) {
        console.error('Failed to load queue settings:', e);
    }
}

async function saveQueueSettings() {
    const slotsInput = document.getElementById('queueSlotsInput');
    const tzInput = document.getElementById('queueTimezoneInput');
    const activeToggle = document.getElementById('queueActiveToggle');

    const slots = (slotsInput ? slotsInput.value : '09:00, 14:00, 19:00')
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);

    try {
        const res = await fetch('/api/queue/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                is_active: activeToggle ? activeToggle.checked : true,
                slots: slots,
                timezone: tzInput ? tzInput.value.trim() : 'Asia/Kolkata'
            })
        });
        if (res.ok) {
            alert('✓ Auto-post queue slots saved successfully!');
        } else {
            alert('Failed to save queue settings');
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function loadQueueItems() {
    const container = document.getElementById('fullQueueListContainer');
    if (!container) return;

    try {
        const res = await fetch('/api/posts?status=SCHEDULED');
        const posts = await res.json();

        if (!posts || posts.length === 0) {
            container.innerHTML = `<div class="text-xs text-gray-500 font-mono py-8 text-center">No pending scheduled posts. Schedule one from Create Post!</div>`;
            return;
        }

        container.innerHTML = posts.map(p => {
            const targetsStr = (p.targets || []).map(t => t.name || t.platform).join(', ');
            const dateFormatted = new Date(p.scheduled_time).toLocaleString();

            return `
                <div class="p-4 rounded-xl bg-gray-900/60 border border-gray-800 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                    <div class="space-y-1">
                        <div class="text-sm font-semibold text-white">${escapeHtml(p.title)}</div>
                        <div class="text-xs text-gray-400 font-mono">Scheduled: <span class="text-purple-300">${dateFormatted}</span> • Targets: ${escapeHtml(targetsStr)}</div>
                    </div>
                    <div class="flex items-center space-x-2">
                        <button type="button" onclick="openRescheduleModal('${p.id}', '${p.scheduled_time}')" class="py-1.5 px-3 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 text-xs font-mono transition cursor-pointer">
                            Reschedule
                        </button>
                        <button type="button" onclick="deletePost('${p.id}')" class="py-1.5 px-3 rounded-lg bg-red-950/40 hover:bg-red-900/60 text-red-400 text-xs font-mono transition cursor-pointer">
                            Cancel
                        </button>
                    </div>
                </div>
            `;
        }).join('');

        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Failed to load queue items:', e);
    }
}

function openRescheduleModal(postId, currentIso) {
    const modal = document.getElementById('rescheduleModal');
    const idInput = document.getElementById('reschedulePostId');
    const timeInput = document.getElementById('rescheduleTimeInput');
    if (!modal) return;

    if (idInput) idInput.value = postId;
    if (timeInput && currentIso) {
        const date = new Date(currentIso);
        timeInput.value = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    }
    modal.classList.remove('hidden');
}

function closeRescheduleModal() {
    const modal = document.getElementById('rescheduleModal');
    if (modal) modal.classList.add('hidden');
}

async function confirmReschedule() {
    const postId = document.getElementById('reschedulePostId')?.value;
    const timeInput = document.getElementById('rescheduleTimeInput')?.value;
    if (!postId || !timeInput) return;

    try {
        const res = await fetch('/api/calendar/reschedule', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                post_id: postId,
                new_time: new Date(timeInput).toISOString()
            })
        });
        if (res.ok) {
            closeRescheduleModal();
            loadQueueItems();
            loadDashboardStats();
            alert('✓ Post rescheduled successfully!');
        } else {
            alert('Failed to reschedule post');
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

// =============================================================================
// DRAFTS & POST HISTORY (WITH SAFE RETRY HUB)
// =============================================================================
async function loadHistoryPosts() {
    const container = document.getElementById('postsListContainer');
    if (!container) return;

    try {
        const res = await fetch('/api/posts');
        allHistoryPosts = await res.json();
        renderFilteredHistory();
    } catch (e) {
        console.error('Failed to load history:', e);
    }
}

function filterHistory(filterStatus) {
    currentHistFilter = filterStatus;
    document.querySelectorAll('.hist-filter-btn').forEach(b => {
        b.className = 'hist-filter-btn py-1.5 px-3 rounded-lg text-xs font-medium text-gray-400 hover:text-white cursor-pointer';
    });
    const activeBtn = document.getElementById(`filterHist-${filterStatus}`);
    if (activeBtn) {
        activeBtn.className = 'hist-filter-btn py-1.5 px-3 rounded-lg text-xs font-semibold bg-purple-600 text-white shadow cursor-pointer';
    }
    renderFilteredHistory();
}

function searchHistory(query) {
    renderFilteredHistory(query.toLowerCase());
}

function renderFilteredHistory(search = '') {
    const container = document.getElementById('postsListContainer');
    if (!container) return;

    let filtered = allHistoryPosts;
    if (currentHistFilter !== 'ALL') {
        filtered = filtered.filter(p => (p.status || '').toUpperCase() === currentHistFilter);
    }
    if (search) {
        filtered = filtered.filter(p => 
            (p.title || '').toLowerCase().includes(search) || 
            (p.tags || '').toLowerCase().includes(search)
        );
    }

    if (filtered.length === 0) {
        container.innerHTML = `<div class="text-xs text-gray-500 font-mono py-8 text-center">No posts found matching filter.</div>`;
        return;
    }

    container.innerHTML = filtered.map(p => {
        let badgeColor = 'bg-blue-600/20 text-blue-400 border-blue-500/30';
        if (p.status === 'PUBLISHED' || p.status === 'SUCCESS') badgeColor = 'bg-emerald-600/20 text-emerald-400 border-emerald-500/30';
        else if (p.status === 'FAILED') badgeColor = 'bg-red-600/20 text-red-400 border-red-500/30';
        else if (p.status === 'DRAFT') badgeColor = 'bg-amber-600/20 text-amber-400 border-amber-500/30';

        const targetsList = (p.targets || []).map(t => t.name || t.platform).join(', ');
        const dateFormatted = new Date(p.created_at || Date.now()).toLocaleDateString();

        const hasErrors = p.errors && Object.keys(p.errors).length > 0;
        const canRetry = p.status === 'FAILED' || p.status === 'PARTIAL' || hasErrors;

        return `
            <div class="p-4 rounded-xl bg-gray-900/60 border border-gray-800 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                <div class="flex items-start space-x-3">
                    <div class="w-10 h-10 rounded-lg bg-black/80 border border-gray-800 flex items-center justify-center shrink-0 text-purple-400">
                        <i data-lucide="video" class="w-5 h-5"></i>
                    </div>
                    <div class="space-y-1">
                        <div class="flex items-center space-x-2">
                            <span class="text-sm font-semibold text-white">${escapeHtml(p.title || 'Untitled')}</span>
                            <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border ${badgeColor}">${p.status}</span>
                        </div>
                        <p class="text-xs text-gray-400 line-clamp-1">${escapeHtml(p.caption || '')}</p>
                        <div class="text-[10px] text-gray-500 font-mono">${dateFormatted} • Destinations: ${escapeHtml(targetsList || 'None')}</div>
                    </div>
                </div>

                <div class="flex items-center space-x-2 shrink-0">
                    ${canRetry ? `
                        <button type="button" onclick="retryPostTargets('${p.id}')" class="py-1.5 px-3 rounded-lg bg-red-600/20 hover:bg-red-600/30 border border-red-500/30 text-red-300 text-xs font-semibold flex items-center space-x-1 cursor-pointer">
                            <i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i>
                            <span>Retry Failed</span>
                        </button>
                    ` : ''}
                    <button type="button" onclick="openPostDetailModal('${p.id}')" class="py-1.5 px-3 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 text-xs font-mono cursor-pointer">
                        Details & Logs
                    </button>
                    <button type="button" onclick="deletePost('${p.id}')" class="py-1.5 px-2.5 rounded-lg text-red-400 hover:bg-red-950/30 font-mono text-xs cursor-pointer">
                        <i data-lucide="trash-2" class="w-4 h-4"></i>
                    </button>
                </div>
            </div>
        `;
    }).join('');

    if (window.lucide) lucide.createIcons();
}

async function retryPostTargets(postId) {
    if (!confirm('Re-trigger upload for failed targets on this post?')) return;
    try {
        const res = await fetch(`/api/posts/${postId}/retry`, { method: 'POST' });
        const data = await res.json();
        if (res.ok) {
            alert(`✓ Retry started! Job ID: ${data.job_id}`);
            switchView('create');
            startJobTracker(data.job_id);
        } else {
            alert(`Retry failed: ${data.detail || 'Error'}`);
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function deletePost(postId) {
    if (!confirm('Are you sure you want to delete this post record?')) return;
    try {
        const res = await fetch(`/api/posts/${postId}`, { method: 'DELETE' });
        if (res.ok) {
            loadHistoryPosts();
            loadDashboardStats();
            loadQueueItems();
        } else {
            alert('Failed to delete post');
        }
    } catch (e) {
        alert(`Error deleting post: ${e.message}`);
    }
}

async function openPostDetailModal(postId) {
    const modal = document.getElementById('postDetailModal');
    const titleEl = document.getElementById('modalPostTitle');
    const contentEl = document.getElementById('modalPostContent');
    if (!modal) return;

    try {
        const res = await fetch(`/api/posts/${postId}`);
        const p = await res.json();

        if (titleEl) titleEl.textContent = p.title || 'Post Details';
        if (contentEl) {
            contentEl.innerHTML = `
                <div class="space-y-3 font-mono">
                    <div class="p-3 rounded-xl bg-gray-900 border border-gray-800 space-y-1">
                        <div><strong class="text-purple-400">Status:</strong> ${p.status}</div>
                        <div><strong class="text-purple-400">Created:</strong> ${p.created_at || 'N/A'}</div>
                        <div><strong class="text-purple-400">Scheduled:</strong> ${p.scheduled_time || 'None'}</div>
                        <div><strong class="text-purple-400">Published:</strong> ${p.published_time || 'None'}</div>
                    </div>

                    ${p.relative_video_url ? `
                        <div>
                            <strong class="text-gray-300 block mb-1">Attached Media:</strong>
                            <a href="/${p.relative_video_url}" target="_blank" class="text-purple-400 underline">${p.relative_video_url}</a>
                        </div>
                    ` : ''}

                    <div>
                        <strong class="text-gray-300 block mb-1">Description / Caption:</strong>
                        <div class="p-2.5 rounded-lg bg-black/60 border border-gray-800 text-gray-300 whitespace-pre-wrap">${escapeHtml(p.caption || 'No caption')}</div>
                    </div>

                    ${p.results && Object.keys(p.results).length > 0 ? `
                        <div>
                            <strong class="text-emerald-400 block mb-1">Published URLs:</strong>
                            <div class="p-2.5 rounded-lg bg-black/60 border border-emerald-500/30 space-y-1">
                                ${Object.entries(p.results).map(([target, url]) => `
                                    <div>${escapeHtml(target)}: <a href="${url}" target="_blank" class="text-purple-400 underline">${url}</a></div>
                                `).join('')}
                            </div>
                        </div>
                    ` : ''}

                    ${p.errors && Object.keys(p.errors).length > 0 ? `
                        <div>
                            <strong class="text-red-400 block mb-1">Platform Errors:</strong>
                            <div class="p-2.5 rounded-lg bg-black/60 border border-red-500/30 text-red-300 space-y-1">
                                ${Object.entries(p.errors).map(([target, err]) => `
                                    <div><strong>${escapeHtml(target)}:</strong> ${escapeHtml(String(err))}</div>
                                `).join('')}
                            </div>
                        </div>
                    ` : ''}

                    ${p.logs && p.logs.length > 0 ? `
                        <div>
                            <strong class="text-gray-400 block mb-1">Execution Logs:</strong>
                            <div class="p-2.5 rounded-lg bg-black/90 border border-gray-800 max-h-48 overflow-y-auto space-y-1 text-[11px]">
                                ${p.logs.map(l => `<div>${escapeHtml(l)}</div>`).join('')}
                            </div>
                        </div>
                    ` : ''}
                </div>
            `;
        }
        modal.classList.remove('hidden');
    } catch (e) {
        alert(`Failed to load post details: ${e.message}`);
    }
}

function closePostDetailModal() {
    const modal = document.getElementById('postDetailModal');
    if (modal) modal.classList.add('hidden');
}

// =============================================================================
// TEMPLATES & SNIPPETS
// =============================================================================
async function loadTemplates() {
    const container = document.getElementById('templatesListContainer');
    if (!container) return;

    try {
        const res = await fetch('/api/templates');
        const templates = await res.json();

        if (!templates || templates.length === 0) {
            container.innerHTML = `<div class="text-xs text-gray-500 font-mono py-8 text-center col-span-3">No templates created yet. Click "+ New Template" to create one!</div>`;
            return;
        }

        container.innerHTML = templates.map(t => `
            <div class="p-4 rounded-xl bg-gray-900/60 border border-gray-800 space-y-3 flex flex-col justify-between">
                <div class="space-y-2">
                    <div class="flex items-center justify-between">
                        <span class="text-xs font-semibold text-white">${escapeHtml(t.name)}</span>
                        <span class="text-[10px] font-mono px-2 py-0.5 rounded-full bg-purple-600/20 text-purple-300 border border-purple-500/30">${t.platform}</span>
                    </div>
                    ${t.title ? `<div class="text-xs text-gray-300 font-medium">${escapeHtml(t.title)}</div>` : ''}
                    <p class="text-xs text-gray-400 line-clamp-3">${escapeHtml(t.caption || '')}</p>
                    ${t.tags ? `<div class="text-[10px] text-purple-400 font-mono truncate">#${escapeHtml(t.tags)}</div>` : ''}
                </div>
                <div class="flex items-center justify-between pt-2 border-t border-gray-800">
                    <button type="button" onclick="applyTemplate('${escapeHtml(t.title || '')}', '${escapeHtml(t.caption || '')}', '${escapeHtml(t.tags || '')}')" class="text-xs text-purple-400 hover:text-purple-300 font-medium cursor-pointer">
                        Apply to Post →
                    </button>
                    <button type="button" onclick="deleteTemplate('${t.id}')" class="text-xs text-red-400 hover:text-red-300 font-mono cursor-pointer">
                        <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                    </button>
                </div>
            </div>
        `).join('');

        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Failed to load templates:', e);
    }
}

function applyTemplate(title, caption, tags) {
    const titleInput = document.getElementById('title');
    const captionInput = document.getElementById('caption');
    const tagsInput = document.getElementById('tags');

    if (titleInput && title) titleInput.value = title;
    if (captionInput && caption) captionInput.value = caption;
    if (tagsInput && tags) tagsInput.value = tags;

    updateMockups();
    switchView('create');
}

function openNewTemplateModal() {
    const modal = document.getElementById('newTemplateModal');
    if (modal) modal.classList.remove('hidden');
}

function closeNewTemplateModal() {
    const modal = document.getElementById('newTemplateModal');
    if (modal) modal.classList.add('hidden');
}

async function submitCreateTemplate() {
    const name = document.getElementById('tplNameInput')?.value.trim();
    const title = document.getElementById('tplTitleInput')?.value.trim();
    const caption = document.getElementById('tplCaptionInput')?.value.trim();
    const tags = document.getElementById('tplTagsInput')?.value.trim();

    if (!name) {
        alert('Please enter a template name.');
        return;
    }

    try {
        const res = await fetch('/api/templates', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, title, caption, tags })
        });
        if (res.ok) {
            closeNewTemplateModal();
            loadTemplates();
        } else {
            alert('Failed to save template');
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function deleteTemplate(tid) {
    if (!confirm('Delete this template?')) return;
    try {
        const res = await fetch(`/api/templates/${tid}`, { method: 'DELETE' });
        if (res.ok) loadTemplates();
        else alert('Failed to delete template');
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

// =============================================================================
// SETTINGS & CREDENTIALS
// =============================================================================
function initSettingsListeners() {
    const dropZone = document.getElementById('mainSecretsDropZone');
    const fileInput = document.getElementById('mainSecretsFileInput');
    if (!dropZone || !fileInput) return;

    dropZone.addEventListener('click', () => fileInput.click());
    dropZone.addEventListener('dragover', (e) => { e.preventDefault(); dropZone.classList.add('border-red-500'); });
    dropZone.addEventListener('dragleave', () => dropZone.classList.remove('border-red-500'));
    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.classList.remove('border-red-500');
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
            uploadClientSecrets(e.dataTransfer.files[0]);
        }
    });
    fileInput.addEventListener('change', () => {
        if (fileInput.files && fileInput.files.length > 0) {
            uploadClientSecrets(fileInput.files[0]);
        }
    });
}

async function loadSettings() {
    try {
        const res = await fetch('/api/settings');
        const s = await res.json();

        const appId = document.getElementById('mainMetaAppIdInput');
        const hint = document.getElementById('mainMetaTokenHint');
        const handle = document.getElementById('mainPrefCreatorHandle');
        const baseUrl = document.getElementById('mainPrefPublicBaseUrl');

        if (appId) appId.value = s.META_APP_ID || '';
        if (hint) hint.textContent = s.META_USER_ACCESS_TOKEN ? `Current: ${s.META_USER_ACCESS_TOKEN.slice(0, 14)}...` : 'No token set';
        if (handle) handle.value = s.CREATOR_HANDLE || '';
        if (baseUrl) baseUrl.value = s.PUBLIC_BASE_URL || '';
    } catch (e) {
        console.error('Failed to load settings:', e);
    }
}

async function saveMetaSettingsFromView() {
    const token = document.getElementById('mainMetaUserTokenInput')?.value.trim();
    const appId = document.getElementById('mainMetaAppIdInput')?.value.trim();
    const secret = document.getElementById('mainMetaAppSecretInput')?.value.trim();

    const payload = {};
    if (token) payload.META_USER_ACCESS_TOKEN = token;
    if (appId) payload.META_APP_ID = appId;
    if (secret) payload.META_APP_SECRET = secret;

    try {
        const res = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (res.ok) {
            alert('✓ Meta settings saved and pages synced successfully!');
            await loadAccounts();
            await loadSettings();
        } else {
            alert(`Error: ${data.detail || 'Failed to save settings'}`);
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function uploadClientSecrets(file) {
    if (!file.name.endsWith('.json')) {
        alert('Please upload a valid .json file');
        return;
    }
    const formData = new FormData();
    formData.append('file', file);
    try {
        const res = await fetch('/api/settings/upload-client-secrets', { method: 'POST', body: formData });
        if (res.ok) {
            alert('✓ Google Cloud client_secrets.json configured successfully!');
        } else {
            alert('Failed to upload client secrets');
        }
    } catch (e) {
        alert(`Upload error: ${e.message}`);
    }
}

async function savePreferencesFromView() {
    const handle = document.getElementById('mainPrefCreatorHandle')?.value.trim();
    const baseUrl = document.getElementById('mainPrefPublicBaseUrl')?.value.trim();

    try {
        const res = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                CREATOR_HANDLE: handle,
                PUBLIC_BASE_URL: baseUrl
            })
        });
        if (res.ok) {
            alert('✓ Preferences saved!');
        } else {
            alert('Failed to save preferences');
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function saveAiKeysFromView() {
    const geminiKey = document.getElementById('mainGeminiApiKeyInput')?.value.trim();
    const openaiKey = document.getElementById('mainOpenAiApiKeyInput')?.value.trim();

    const payload = {};
    if (geminiKey) payload.GEMINI_API_KEY = geminiKey;
    if (openaiKey) payload.OPENAI_API_KEY = openaiKey;

    try {
        const res = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (res.ok) {
            alert('✓ AI API Keys saved successfully!');
            await loadSettings();
        } else {
            alert(`Error saving AI keys: ${data.detail || 'Error'}`);
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

// =============================================================================
// MODULE 01: AI ASSISTANT FRONTEND LOGIC
// =============================================================================
let lastAiData = null;
let currentAiDescTab = 'general';

function setAiTopicPrompt(promptText) {
    const input = document.getElementById('aiTopicInput');
    if (input) {
        input.value = promptText;
        input.focus();
    }
}

async function triggerAiGeneration() {
    const topicInput = document.getElementById('aiTopicInput');
    const topic = topicInput ? topicInput.value.trim() : '';
    if (!topic) {
        alert('Please enter a video topic or brief idea.');
        return;
    }

    const platform = document.getElementById('aiPlatformSelect')?.value || 'all';
    const language = document.getElementById('aiLanguageSelect')?.value || 'hinglish';
    const tone = document.getElementById('aiToneSelect')?.value || 'viral';
    const count = parseInt(document.getElementById('aiCountSelect')?.value || '4');

    const btn = document.getElementById('aiGenerateBtn');
    const btnText = document.getElementById('aiGenerateBtnText');
    if (btn) btn.disabled = true;
    if (btnText) btnText.innerHTML = '<span class="animate-pulse">Generating with AI...</span>';

    try {
        const res = await fetch('/api/ai/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                topic,
                platform,
                language,
                tone,
                num_suggestions: count
            })
        });
        const json = await res.json();
        if (!res.ok) throw new Error(json.detail || 'Failed to generate content');

        renderAiResults(json.result);
        loadAiHistory();
    } catch (e) {
        alert(`AI Generation Error: ${e.message}`);
    } finally {
        if (btn) btn.disabled = false;
        if (btnText) btnText.textContent = 'Generate Complete Social Pack';
        if (window.lucide) lucide.createIcons();
    }
}

function renderAiResults(genResult) {
    lastAiData = genResult.data;

    const emptyState = document.getElementById('aiEmptyState');
    const resultCont = document.getElementById('aiResultContainer');
    const engineLabel = document.getElementById('aiEngineLabel');

    if (emptyState) emptyState.classList.add('hidden');
    if (resultCont) resultCont.classList.remove('hidden');
    if (engineLabel) engineLabel.textContent = genResult.model || 'Gemini 1.5 Flash';

    // 1. Render Title Variations
    const titlesList = document.getElementById('aiTitlesList');
    if (titlesList && lastAiData.titles) {
        titlesList.innerHTML = lastAiData.titles.map((t, idx) => `
            <label class="flex items-center space-x-3 p-3 rounded-xl bg-gray-900 border border-gray-800 hover:border-amber-500/60 transition cursor-pointer group">
                <input type="radio" name="selected_ai_title" value="${escapeHtml(t)}" ${idx === 0 ? 'checked' : ''} class="w-4 h-4 text-amber-500 focus:ring-amber-400 bg-gray-800 border-gray-700">
                <input type="text" id="aiTitleOption_${idx}" value="${escapeHtml(t)}" class="flex-1 bg-transparent text-xs text-white focus:outline-none focus:border-b focus:border-amber-400 py-0.5">
            </label>
        `).join('');
    }

    // 2. Render Descriptions (Default General)
    switchAiDescTab('general');

    // 3. Render Tags & Keywords Badges
    const ytCont = document.getElementById('aiYtTagsBadges');
    const metaCont = document.getElementById('aiMetaTagsBadges');

    if (ytCont && lastAiData.tags?.youtube) {
        ytCont.innerHTML = lastAiData.tags.youtube.map(kw => `
            <span class="inline-block px-2 py-0.5 m-0.5 rounded bg-red-950/40 text-red-300 border border-red-500/30 text-[10px]">${escapeHtml(kw)}</span>
        `).join('');
    }

    if (metaCont && (lastAiData.tags?.facebook || lastAiData.tags?.instagram)) {
        const metaTags = lastAiData.tags.facebook || lastAiData.tags.instagram || [];
        metaCont.innerHTML = metaTags.map(tg => `
            <span class="inline-block px-2 py-0.5 m-0.5 rounded bg-purple-950/40 text-purple-300 border border-purple-500/30 text-[10px]">${escapeHtml(tg)}</span>
        `).join('');
    }

    if (window.lucide) lucide.createIcons();
}

function switchAiDescTab(tabName) {
    currentAiDescTab = tabName;
    const tabs = ['general', 'youtube', 'facebook', 'instagram'];
    tabs.forEach(t => {
        const btn = document.getElementById(`aiDescTabBtn-${t}`);
        if (btn) {
            btn.className = (t === tabName)
                ? 'ai-desc-tab text-[11px] font-mono px-2 py-0.5 rounded border border-purple-500 text-purple-300 cursor-pointer'
                : 'ai-desc-tab text-[11px] font-mono px-2 py-0.5 rounded border border-transparent text-gray-400 hover:text-white cursor-pointer';
        }
    });

    const descTextarea = document.getElementById('aiSelectedDesc');
    if (descTextarea && lastAiData && lastAiData.descriptions) {
        descTextarea.value = lastAiData.descriptions[tabName] || lastAiData.descriptions['general'] || '';
    }
}

function copyAiCurrentDesc() {
    const descTextarea = document.getElementById('aiSelectedDesc');
    if (descTextarea && descTextarea.value) {
        navigator.clipboard.writeText(descTextarea.value);
        alert('✓ Description copied to clipboard!');
    }
}

function sendAiOutputToCreatePost() {
    if (!lastAiData) {
        alert('Please generate AI content first.');
        return;
    }

    // Get selected title
    let chosenTitle = '';
    const checkedRadio = document.querySelector('input[name="selected_ai_title"]:checked');
    if (checkedRadio) {
        const parentLabel = checkedRadio.closest('label');
        const textInput = parentLabel ? parentLabel.querySelector('input[type="text"]') : null;
        chosenTitle = textInput ? textInput.value.trim() : checkedRadio.value;
    }
    if (!chosenTitle && lastAiData.titles && lastAiData.titles.length > 0) {
        chosenTitle = lastAiData.titles[0];
    }

    const titleInput = document.getElementById('title');
    const captionInput = document.getElementById('caption');
    const tagsInput = document.getElementById('tags');

    // YouTube overrides
    const ytTitle = document.getElementById('ytCustomTitle');
    const ytDesc = document.getElementById('ytCustomDesc');
    const ytTags = document.getElementById('ytCustomTags');

    // Facebook overrides
    const fbDesc = document.getElementById('fbCustomDesc');
    const fbTags = document.getElementById('fbCustomTags');

    // Instagram overrides
    const igCaption = document.getElementById('igCustomCaption');

    // Populate General
    if (titleInput) titleInput.value = chosenTitle;
    if (captionInput) captionInput.value = lastAiData.descriptions?.general || '';
    if (tagsInput) tagsInput.value = (lastAiData.tags?.youtube || []).join(', ');

    // Populate YouTube
    if (ytTitle) ytTitle.value = chosenTitle;
    if (ytDesc) ytDesc.value = lastAiData.descriptions?.youtube || lastAiData.descriptions?.general || '';
    if (ytTags) ytTags.value = (lastAiData.tags?.youtube || []).join(', ');

    // Populate Facebook
    if (fbDesc) fbDesc.value = lastAiData.descriptions?.facebook || lastAiData.descriptions?.general || '';
    if (fbTags) fbTags.value = (lastAiData.tags?.facebook || []).join(' ');

    // Populate Instagram
    if (igCaption) igCaption.value = lastAiData.descriptions?.instagram || lastAiData.descriptions?.general || '';

    updateMockups();
    switchView('create');
    alert('✓ Content automatically filled into all Create Post platform tabs!');
}

async function loadAiHistory() {
    const container = document.getElementById('aiHistoryContainer');
    if (!container) return;

    try {
        const res = await fetch('/api/ai/history');
        const list = await res.json();
        if (!list || list.length === 0) {
            container.innerHTML = `<div class="text-xs text-gray-500 font-mono py-6 text-center">No past AI generations yet.</div>`;
            return;
        }

        container.innerHTML = list.map(item => {
            const dateFormatted = new Date(item.created_at).toLocaleString();
            const titlesCount = (item.results?.titles || []).length;

            return `
                <div class="p-3.5 rounded-xl bg-gray-900/60 border border-gray-800 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                    <div class="space-y-1">
                        <div class="text-xs font-semibold text-white truncate max-w-[360px]">${escapeHtml(item.topic)}</div>
                        <div class="text-[10px] text-gray-400 font-mono">${dateFormatted} • Tone: ${item.tone} • Language: ${item.language} • ${titlesCount} Titles</div>
                    </div>
                    <div class="flex items-center space-x-2">
                        <button type="button" onclick="reuseAiHistory('${item.id}')" class="py-1 px-2.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 text-xs font-mono transition cursor-pointer">
                            Load
                        </button>
                        <button type="button" onclick="deleteAiHistory('${item.id}')" class="py-1 px-2 rounded-lg text-red-400 hover:bg-red-950/40 font-mono text-xs cursor-pointer">
                            <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                        </button>
                    </div>
                </div>
            `;
        }).join('');

        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Error loading AI history:', e);
    }
}

async function reuseAiHistory(genId) {
    try {
        const res = await fetch('/api/ai/history');
        const list = await res.json();
        const found = list.find(x => x.id === genId);
        if (found && found.results) {
            renderAiResults({ model: 'History Record', data: found.results });
            const topicInput = document.getElementById('aiTopicInput');
            if (topicInput) topicInput.value = found.topic;
            window.scrollTo({ top: 0, behavior: 'smooth' });
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function deleteAiHistory(genId) {
    if (!confirm('Delete this AI generation record?')) return;
    try {
        const res = await fetch(`/api/ai/history/${genId}`, { method: 'DELETE' });
        if (res.ok) loadAiHistory();
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

// Quick AI Modal (Inside Create Post)
function openAiAssistModal() {
    const modal = document.getElementById('aiAssistModal');
    const existingTitle = document.getElementById('title')?.value.trim();
    const topicInput = document.getElementById('quickAiTopicInput');
    if (topicInput && existingTitle) topicInput.value = existingTitle;
    if (modal) modal.classList.remove('hidden');
}

function closeAiAssistModal() {
    const modal = document.getElementById('aiAssistModal');
    if (modal) modal.classList.add('hidden');
}

async function submitQuickAiGenerate() {
    const topic = document.getElementById('quickAiTopicInput')?.value.trim();
    if (!topic) {
        alert('Please describe your video topic.');
        return;
    }
    const lang = document.getElementById('quickAiLangSelect')?.value || 'hinglish';
    const tone = document.getElementById('quickAiToneSelect')?.value || 'viral';

    const btn = document.getElementById('quickAiSubmitBtn');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="animate-pulse">Generating...</span>';
    }

    try {
        const res = await fetch('/api/ai/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                topic,
                language: lang,
                tone,
                platform: 'all',
                num_suggestions: 3
            })
        });
        const json = await res.json();
        if (!res.ok) throw new Error(json.detail || 'Generation failed');

        lastAiData = json.result.data;
        sendAiOutputToCreatePost();
        closeAiAssistModal();
    } catch (e) {
        alert(`Error: ${e.message}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<i data-lucide="sparkles" class="w-3.5 h-3.5 mr-1.5"></i><span>Generate & Auto-Fill</span>';
            if (window.lucide) lucide.createIcons();
        }
    }
}

// Update loadSettings to reflect Gemini key status
const originalLoadSettings = loadSettings;
loadSettings = async function() {
    await originalLoadSettings();
    try {
        const res = await fetch('/api/settings');
        const s = await res.json();
        const geminiHint = document.getElementById('mainGeminiKeyHint');
        const openaiHint = document.getElementById('mainOpenAiKeyHint');
        const aiBadge = document.getElementById('mainAiStatusBadge');

        if (geminiHint) {
            geminiHint.textContent = s.has_gemini_key ? `Status: Active (${s.gemini_key_masked})` : 'Status: Not set (using built-in smart engine)';
        }
        if (openaiHint) {
            openaiHint.textContent = s.has_openai_key ? `Status: Active (${s.openai_key_masked})` : 'Status: Not set';
        }
        if (aiBadge) {
            aiBadge.textContent = s.has_gemini_key ? 'Gemini 1.5 Active' : 'Smart Viral Engine (Ready)';
        }
    } catch (e) {
        console.error('Settings load error:', e);
    }
};

// =============================================================================
// MODULE 02: BULK UPLOAD & BULK SCHEDULING CONTROLLER
// =============================================================================
let currentBulkBatch = null;
let currentBulkMode = 'queue';
let currentBulkBatchItems = [];

function initBulkDropZone() {
    const dropZone = document.getElementById('bulkDropZone');
    const input = document.getElementById('bulkVideoInput');
    if (!dropZone || !input) return;

    ['dragenter', 'dragover'].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.add('border-indigo-500', 'bg-indigo-950/20');
        }, false);
    });

    ['dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.remove('border-indigo-500', 'bg-indigo-950/20');
        }, false);
    });

    dropZone.addEventListener('drop', (e) => {
        const dt = e.dataTransfer;
        const files = dt.files;
        if (files && files.length > 0) {
            handleBulkFiles(files);
        }
    }, false);

    dropZone.addEventListener('click', (e) => {
        if (e.target.closest('button')) return;
        input.click();
    });

    input.addEventListener('change', (e) => {
        if (e.target.files && e.target.files.length > 0) {
            handleBulkFiles(e.target.files);
        }
    });
}

function setBulkMode(mode) {
    currentBulkMode = mode;
    ['queue', 'interval', 'custom'].forEach(m => {
        const btn = document.getElementById(`bulkModeBtn-${m}`);
        if (!btn) return;
        if (m === mode) {
            btn.className = 'bulk-mode-btn py-1.5 px-3 rounded-lg text-xs font-semibold bg-indigo-600 text-white shadow cursor-pointer';
        } else {
            btn.className = 'bulk-mode-btn py-1.5 px-3 rounded-lg text-xs font-medium text-gray-400 hover:text-white cursor-pointer';
        }
    });

    const intervalCont = document.getElementById('bulkIntervalSettings');
    if (intervalCont) {
        if (mode === 'interval') {
            intervalCont.classList.remove('hidden');
        } else {
            intervalCont.classList.add('hidden');
        }
    }
}

function renderBulkAccounts() {
    const cont = document.getElementById('bulkAccountsContainer');
    if (!cont) return;

    let html = '';
    // YouTube
    (currentAccounts.youtube || []).forEach(acc => {
        html += `
            <label class="flex items-center space-x-1.5 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 cursor-pointer hover:border-red-500/40">
                <input type="checkbox" class="bulk-acc-checkbox rounded bg-gray-800 border-gray-700 text-red-500 focus:ring-0" data-platform="youtube" data-id="${escapeHtml(acc.id)}" data-name="${escapeHtml(acc.name)}" checked>
                <i data-lucide="youtube" class="w-3.5 h-3.5 text-red-400"></i>
                <span class="text-xs text-gray-200">${escapeHtml(acc.name)}</span>
            </label>
        `;
    });
    // Facebook
    (currentAccounts.facebook || []).forEach(acc => {
        html += `
            <label class="flex items-center space-x-1.5 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 cursor-pointer hover:border-blue-500/40">
                <input type="checkbox" class="bulk-acc-checkbox rounded bg-gray-800 border-gray-700 text-blue-500 focus:ring-0" data-platform="facebook" data-id="${escapeHtml(acc.id)}" data-name="${escapeHtml(acc.name)}" checked>
                <i data-lucide="facebook" class="w-3.5 h-3.5 text-blue-400"></i>
                <span class="text-xs text-gray-200">${escapeHtml(acc.name)}</span>
            </label>
        `;
    });
    // Instagram
    (currentAccounts.instagram || []).forEach(acc => {
        html += `
            <label class="flex items-center space-x-1.5 bg-gray-900 border border-gray-800 rounded-lg px-2.5 py-1.5 cursor-pointer hover:border-pink-500/40">
                <input type="checkbox" class="bulk-acc-checkbox rounded bg-gray-800 border-gray-700 text-pink-500 focus:ring-0" data-platform="instagram" data-id="${escapeHtml(acc.id)}" data-name="${escapeHtml(acc.name)}" checked>
                <i data-lucide="instagram" class="w-3.5 h-3.5 text-pink-400"></i>
                <span class="text-xs text-gray-200">${escapeHtml(acc.name)}</span>
            </label>
        `;
    });

    if (!html) {
        cont.innerHTML = '<span class="text-xs text-gray-500 font-mono">No accounts connected. Go to Accounts view to connect.</span>';
    } else {
        cont.innerHTML = html;
    }
    if (window.lucide) lucide.createIcons();
}

async function handleBulkFiles(files) {
    if (!files || files.length === 0) return;

    const promptCont = document.getElementById('bulkDropPrompt');
    const progCont = document.getElementById('bulkUploadProgressCont');
    const bar = document.getElementById('bulkProgressBar');
    const pct = document.getElementById('bulkProgressPercent');
    const label = document.getElementById('bulkProgressLabel');

    if (promptCont) promptCont.classList.add('hidden');
    if (progCont) progCont.classList.remove('hidden');

    const formData = new FormData();
    for (let i = 0; i < files.length; i++) {
        formData.append('files', files[i]);
    }
    formData.append('mode', currentBulkMode);
    const intervalHours = parseFloat(document.getElementById('bulkIntervalHours')?.value || '2');
    formData.append('interval_hours', intervalHours);

    try {
        if (label) label.textContent = `Uploading ${files.length} video(s)...`;
        if (bar) bar.style.width = '45%';
        if (pct) pct.textContent = '45%';

        const res = await fetch('/api/bulk/upload', {
            method: 'POST',
            body: formData
        });

        if (bar) bar.style.width = '100%';
        if (pct) pct.textContent = '100%';

        const json = await res.json();
        if (!res.ok) throw new Error(json.detail || 'Upload failed');

        currentBulkBatch = json.batch;
        currentBulkBatchItems = json.items;

        // Reveal Batch Workspace
        const ws = document.getElementById('bulkBatchWorkspace');
        if (ws) ws.classList.remove('hidden');

        renderBulkBatchItems(json.items);
        renderBulkAccounts();

        // Refresh batches drawer
        loadBulkBatches();
    } catch (e) {
        alert(`Bulk Upload Error: ${e.message}`);
    } finally {
        setTimeout(() => {
            if (promptCont) promptCont.classList.remove('hidden');
            if (progCont) progCont.classList.add('hidden');
            if (bar) bar.style.width = '0%';
            if (pct) pct.textContent = '0%';
        }, 1200);
    }
}

function renderBulkBatchItems(items) {
    const tbody = document.getElementById('bulkTableBody');
    const badge = document.getElementById('bulkItemsCountBadge');
    if (badge) badge.textContent = `${items.length} Videos`;

    if (!tbody) return;
    if (!items || items.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="text-center py-6 text-gray-500 font-mono">No items in this batch.</td></tr>';
        return;
    }

    let rowsHtml = '';
    items.forEach((item, idx) => {
        const sizeMb = (item.file_size / (1024 * 1024)).toFixed(1);
        const isoTime = item.scheduled_time ? item.scheduled_time.slice(0, 16) : '';
        const statusClass = item.status === 'SCHEDULED' 
            ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20'
            : (item.status === 'FAILED' ? 'bg-red-500/10 text-red-300 border-red-500/20' : 'bg-gray-800 text-gray-300 border-gray-700');

        rowsHtml += `
            <tr id="bulkRow-${item.id}" class="hover:bg-gray-800/30 transition">
                <td class="py-3 px-3 text-gray-400 font-mono text-[11px]">${idx + 1}</td>
                <td class="py-3 px-3">
                    <div class="flex items-center space-x-2">
                        <i data-lucide="video" class="w-4 h-4 text-indigo-400 shrink-0"></i>
                        <div class="truncate max-w-[150px]">
                            <div class="font-medium text-gray-200 truncate text-xs" title="${escapeHtml(item.file_name)}">${escapeHtml(item.file_name)}</div>
                            <div class="text-[10px] text-gray-500 font-mono">${sizeMb} MB</div>
                        </div>
                    </div>
                </td>
                <td class="py-3 px-3">
                    <input type="text" value="${escapeHtml(item.title || '')}" 
                        onchange="updateBulkItemField('${item.id}', 'title', this.value)"
                        class="w-full bg-gray-900 border border-gray-800 focus:border-indigo-500 rounded-lg px-2.5 py-1 text-xs text-white" 
                        placeholder="Video Title...">
                </td>
                <td class="py-3 px-3">
                    <input type="datetime-local" value="${isoTime}" 
                        onchange="updateBulkItemField('${item.id}', 'scheduled_time', this.value)"
                        class="bg-gray-900 border border-gray-800 focus:border-indigo-500 rounded-lg px-2 py-1 text-xs text-indigo-300 font-mono">
                </td>
                <td class="py-3 px-3">
                    <span class="px-2 py-0.5 rounded-full text-[10px] font-mono border ${statusClass}">${item.status || 'STAGED'}</span>
                </td>
                <td class="py-3 px-3 text-right">
                    <button type="button" onclick="deleteBulkBatchItem('${item.id}')" class="p-1 rounded hover:bg-red-500/10 text-gray-500 hover:text-red-400 transition cursor-pointer" title="Delete">
                        <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                    </button>
                </td>
            </tr>
        `;
    });

    tbody.innerHTML = rowsHtml;
    if (window.lucide) lucide.createIcons();
}

async function updateBulkItemField(itemId, field, value) {
    try {
        const res = await fetch(`/api/bulk/items/${itemId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ [field]: value })
        });
        if (!res.ok) throw new Error('Failed to update item');
    } catch (e) {
        console.error('Update error:', e);
    }
}

async function deleteBulkBatchItem(itemId) {
    if (!confirm('Remove this video from the batch?')) return;
    try {
        const res = await fetch(`/api/bulk/items/${itemId}`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Failed to delete');
        
        currentBulkBatchItems = currentBulkBatchItems.filter(i => i.id !== itemId);
        renderBulkBatchItems(currentBulkBatchItems);
    } catch (e) {
        alert(`Delete failed: ${e.message}`);
    }
}

async function triggerBulkAiTitles() {
    if (!currentBulkBatch) {
        alert('No active batch selected.');
        return;
    }

    const btn = document.getElementById('bulkAiTitleBtn');
    const btnText = document.getElementById('bulkAiTitleBtnText');
    if (btn) btn.disabled = true;
    if (btnText) btnText.textContent = 'Generating AI Titles...';

    try {
        const res = await fetch(`/api/bulk/batches/${currentBulkBatch.id}/ai-titles`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ language: 'hinglish', tone: 'viral' })
        });
        const json = await res.json();
        if (!res.ok) throw new Error(json.detail || 'AI title generation failed');

        // Fetch refreshed batch items
        const bRes = await fetch(`/api/bulk/batches/${currentBulkBatch.id}`);
        const bJson = await bRes.json();
        currentBulkBatchItems = bJson.items;
        renderBulkBatchItems(currentBulkBatchItems);
    } catch (e) {
        alert(`AI Generation Error: ${e.message}`);
    } finally {
        if (btn) btn.disabled = false;
        if (btnText) btnText.textContent = '✨ AI Auto-Title All';
    }
}

async function confirmScheduleBulkBatch() {
    if (!currentBulkBatch) {
        alert('No active batch.');
        return;
    }

    // Gather selected targets
    const selectedBoxes = document.querySelectorAll('.bulk-acc-checkbox:checked');
    const targets = [];
    selectedBoxes.forEach(box => {
        targets.push({
            platform: box.dataset.platform,
            id: box.dataset.id,
            name: box.dataset.name
        });
    });

    if (targets.length === 0) {
        alert('Please select at least one social destination account before scheduling.');
        return;
    }

    const btn = document.getElementById('bulkScheduleConfirmBtn');
    if (btn) btn.disabled = true;

    try {
        const res = await fetch(`/api/bulk/batches/${currentBulkBatch.id}/schedule`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                targets: targets,
                privacy: 'public'
            })
        });
        const json = await res.json();
        if (!res.ok) throw new Error(json.detail || 'Scheduling failed');

        const scheduled = json.result.scheduled_count;
        alert(`Success! Scheduled ${scheduled} videos into the publishing queue.`);
        
        // Refresh batch items & past batches
        const bRes = await fetch(`/api/bulk/batches/${currentBulkBatch.id}`);
        const bJson = await bRes.json();
        currentBulkBatchItems = bJson.items;
        renderBulkBatchItems(currentBulkBatchItems);
        loadBulkBatches();

        // Switch to Queue or Calendar
        switchView('queue');
    } catch (e) {
        alert(`Scheduling Error: ${e.message}`);
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function loadBulkBatches() {
    const listCont = document.getElementById('bulkBatchesList');
    if (!listCont) return;

    try {
        const res = await fetch('/api/bulk/batches');
        const batches = await res.json();

        if (!batches || batches.length === 0) {
            listCont.innerHTML = '<div class="text-xs text-gray-500 font-mono py-4 text-center">No previous batches found.</div>';
            return;
        }

        let html = '';
        batches.forEach(b => {
            const dateStr = b.created_at ? new Date(b.created_at).toLocaleString() : 'N/A';
            const statusBadge = b.status === 'SCHEDULED'
                ? '<span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">SCHEDULED</span>'
                : '<span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/10 text-amber-400 border border-amber-500/20">STAGED</span>';

            html += `
                <div class="flex items-center justify-between p-3.5 bg-gray-900/60 border border-gray-800 rounded-xl hover:border-gray-700 transition">
                    <div class="space-y-1">
                        <div class="flex items-center space-x-2">
                            <span class="text-xs font-semibold text-gray-200">${escapeHtml(b.batch_name || 'Batch ' + b.id.slice(0, 8))}</span>
                            ${statusBadge}
                            <span class="text-[10px] font-mono text-gray-400 bg-gray-800 px-1.5 py-0.5 rounded">${b.total_items} items</span>
                        </div>
                        <div class="text-[10px] text-gray-500 font-mono">Created: ${dateStr} • Mode: ${b.mode}</div>
                    </div>
                    <div class="flex items-center space-x-2">
                        <button type="button" onclick="viewBulkBatch('${b.id}')" class="py-1 px-3 rounded-lg bg-indigo-600/10 hover:bg-indigo-600/20 border border-indigo-500/30 text-indigo-300 text-xs font-medium transition cursor-pointer">
                            Open
                        </button>
                        <button type="button" onclick="removeBulkBatch('${b.id}')" class="p-1.5 rounded-lg text-gray-500 hover:text-red-400 hover:bg-red-500/10 transition cursor-pointer" title="Delete Batch">
                            <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                        </button>
                    </div>
                </div>
            `;
        });
        listCont.innerHTML = html;
        if (window.lucide) lucide.createIcons();
    } catch (e) {
        listCont.innerHTML = `<div class="text-xs text-red-400 font-mono py-2">Error: ${e.message}</div>`;
    }
}

async function viewBulkBatch(batchId) {
    try {
        const res = await fetch(`/api/bulk/batches/${batchId}`);
        const data = await res.json();
        currentBulkBatch = { id: batchId };
        currentBulkBatchItems = data.items;

        const ws = document.getElementById('bulkBatchWorkspace');
        if (ws) ws.classList.remove('hidden');

        renderBulkBatchItems(data.items);
        renderBulkAccounts();

        // Scroll to workspace
        ws.scrollIntoView({ behavior: 'smooth' });
    } catch (e) {
        alert(`Error opening batch: ${e.message}`);
    }
}

async function removeBulkBatch(batchId) {
    if (!confirm('Delete this bulk batch and its staged items?')) return;
    try {
        const res = await fetch(`/api/bulk/batches/${batchId}`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Delete failed');
        loadBulkBatches();
        if (currentBulkBatch && currentBulkBatch.id === batchId) {
            const ws = document.getElementById('bulkBatchWorkspace');
            if (ws) ws.classList.add('hidden');
            currentBulkBatch = null;
            currentBulkBatchItems = [];
        }
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

// =============================================================================
// UTILITY: HTML ESCAPING
// =============================================================================
function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}
