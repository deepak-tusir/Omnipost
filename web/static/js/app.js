// OmniPost Modern Studio - Frontend Application Router & Controller (v3.0)
// Global fetch interceptor to handle 401 Unauthorized sessions
const originalFetch = window.fetch;
window.fetch = async function(...args) {
    const response = await originalFetch(...args);
    if (response.status === 401 && !window.location.pathname.startsWith('/login') && !window.location.pathname.startsWith('/signup')) {
        window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);
    }
    return response;
};

let currentView = 'dashboard';
let currentMetaTab = 'general';
let currentAccounts = { youtube: [], facebook: [], instagram: [] };
let selectedFile = null;
let isScheduledMode = false;
let pollInterval = null;
let allHistoryPosts = [];
let currentHistFilter = 'ALL';
let calCurrentDate = new Date();

function resolveMediaHref(url) {
    if (!url) return '';
    const raw = String(url).trim();
    if (raw.startsWith('http://') || raw.startsWith('https://') || raw.startsWith('/')) {
        return raw;
    }
    return '/' + raw;
}

async function safeParseJson(res) {
    const text = await res.text();
    if (!text) return {};
    try {
        return JSON.parse(text);
    } catch (_) {
        return { detail: `Server returned HTTP ${res.status}: ${text.slice(0, 140)}` };
    }
}

// =============================================================================
// INITIALIZATION & ROUTER
// =============================================================================
document.addEventListener('DOMContentLoaded', () => {
    const tEl = document.getElementById('viewTitle');
    const sEl = document.getElementById('viewSubtitle');
    window._dashGreetingTitle = tEl ? tEl.textContent : 'Hi 👋';
    window._dashGreetingSub = sEl ? sEl.textContent : 'Welcome back to OmniPost';

    const handledOAuth = checkOAuthRedirectParams();
    initViewRouter(handledOAuth ? 'accounts' : null);
    initDropZone();
    initBulkDropZone();
    initModeSwitcher();
    initMockupListeners();
    initSettingsListeners();
    loadMediaQuota();
    if (currentView !== 'accounts') {
        loadAccounts();
    }
    if (currentView !== 'dashboard') {
        loadDashboardStats();
    }
    pollNotificationsCount();
    setInterval(pollNotificationsCount, 15000);

    // Top quick search bar
    const globalSearch = document.getElementById('globalTopSearch');
    if (globalSearch) {
        globalSearch.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                const q = globalSearch.value.trim();
                const histSearch = document.getElementById('histSearchInput');
                switchView('history');
                if (histSearch) {
                    histSearch.value = q;
                    setTimeout(() => searchHistory(q), 200);
                }
            }
        });
    }

    // Set default schedule datetime picker to +30 mins
    setDefaultScheduleTime();

    // Listen to browser back/forward hash changes
    window.addEventListener('hashchange', () => {
        const hash = window.location.hash.replace('#', '').split('?')[0];
        if (hash && hash !== currentView) switchView(hash, false);
    });

    // Clean up stale OAuth toast if browser restores page from bfcache
    window.addEventListener('pageshow', (e) => {
        if (e.persisted) dismissOAuthToast();
    });

    // Close mobile sidebar on Escape
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') closeMobileSidebar();
    });
});

function openMobileSidebar() {
    const sidebar = document.getElementById('appSidebar');
    const backdrop = document.getElementById('sidebarBackdrop');
    if (sidebar) sidebar.classList.remove('-translate-x-full');
    if (backdrop) backdrop.classList.remove('hidden');
    document.body.classList.add('overflow-hidden', 'md:overflow-auto');
}

function closeMobileSidebar() {
    const sidebar = document.getElementById('appSidebar');
    const backdrop = document.getElementById('sidebarBackdrop');
    if (sidebar) sidebar.classList.add('-translate-x-full');
    if (backdrop) backdrop.classList.add('hidden');
    document.body.classList.remove('overflow-hidden', 'md:overflow-auto');
}

function toggleMobileSidebar() {
    const sidebar = document.getElementById('appSidebar');
    if (!sidebar) return;
    if (sidebar.classList.contains('-translate-x-full')) {
        openMobileSidebar();
    } else {
        closeMobileSidebar();
    }
}

function initViewRouter(overrideView = null) {
    const hash = window.location.hash.replace('#', '').split('?')[0];
    const validViews = ['dashboard', 'ai', 'bulk', 'analytics', 'media', 'create', 'calendar', 'queue', 'history', 'templates', 'accounts', 'settings'];
    const initialView = (overrideView && validViews.includes(overrideView))
        ? overrideView
        : (validViews.includes(hash) ? hash : 'dashboard');
    switchView(initialView, false);
}

function switchView(viewName, updateHash = true) {
    currentView = viewName;
    closeMobileSidebar();
    if (viewName !== 'accounts') {
        dismissOAuthToast();
    }
    if (updateHash) {
        window.location.hash = viewName;
    }

    // 1. Hide all views
    const views = [
        'viewDashboard', 'viewAi', 'viewBulk', 'viewAnalytics', 'viewMedia',
        'viewCreate', 'viewCalendar', 'viewQueue', 'viewHistory',
        'viewTemplates', 'viewAccounts', 'viewSettings'
    ];
    views.forEach(v => {
        const el = document.getElementById(v);
        if (el) el.classList.add('hidden');
    });

    // 2. Unhide target view
    const targetEl = document.getElementById(`view${capitalize(viewName)}`);
    if (targetEl) targetEl.classList.remove('hidden');

    // 3. Update active top-nav pill, tools dropdown item, and mobile drawer item
    document.querySelectorAll('.nav-item').forEach(item => {
        item.classList.remove('nav-active-pill', 'font-semibold');
        item.classList.add('text-light-on-surface-variant', 'hover:bg-light-surface-container-low', 'hover:text-light-on-surface');
    });
    const activeNav = document.getElementById(`nav-${viewName}`);
    if (activeNav) {
        activeNav.classList.remove('text-light-on-surface-variant', 'hover:bg-light-surface-container-low', 'hover:text-light-on-surface');
        activeNav.classList.add('nav-active-pill', 'font-semibold');
    }
    document.querySelectorAll('.mobile-nav-item').forEach(item => {
        if (item.dataset.view === viewName) {
            item.classList.add('nav-active-pill', 'font-semibold');
            item.classList.remove('text-light-on-surface-variant');
        } else {
            item.classList.remove('nav-active-pill', 'font-semibold');
            item.classList.add('text-light-on-surface-variant');
        }
    });
    const studioHeader = document.getElementById('studioPageHeader');
    if (studioHeader) {
        studioHeader.classList.toggle('hidden', viewName === 'dashboard');
    }
    if (typeof closeToolsMenu === 'function') closeToolsMenu();
    if (typeof closeUserMenu === 'function') closeUserMenu();

    // 4. Update Header Title & Subtitle
    const viewMeta = {
        dashboard: {
            title: window._dashGreetingTitle || 'Welcome 👋',
            sub: window._dashGreetingSub || 'Welcome back to OmniPost'
        },
        ai: { title: 'AI Social Assistant', sub: 'AI Content Engine & Viral Metadata Generator' },
        bulk: { title: 'Bulk Upload & Scheduling', sub: 'Multi-Video Staging, AI Title Assignment & Batch Scheduling' },
        analytics: { title: 'Multi-Channel Analytics', sub: 'Cross-Platform Views, Engagement & Performance Comparison' },
        media: { title: 'Media & Creative Library', sub: 'Asset Folders, 2GB Quota & 1-Click Post Creation' },
        create: { title: 'Create & Post a Video', sub: 'Add your video, write a title, and pick the channels where you want to share it.' },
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
    if (viewName === 'analytics') loadAnalytics();
    if (viewName === 'media') { loadMediaFolders(); loadMediaAssets(); loadMediaQuota(); }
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
                ? 'meta-tab-btn py-2 px-3 text-xs font-medium border-b-2 border-light-primary text-light-primary font-semibold transition flex items-center gap-1.5 cursor-pointer'
                : 'meta-tab-btn py-2 px-3 text-xs font-medium border-b-2 border-transparent text-light-on-surface-variant hover:text-light-on-surface transition flex items-center gap-1.5 cursor-pointer';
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
function showCreateVideoPreview(name, sizeBytes, srcUrl) {
    const dropPrompt = document.getElementById('dropPrompt');
    const previewContainer = document.getElementById('previewContainer');
    const videoPreview = document.getElementById('videoPreview');
    const metaFileName = document.getElementById('metaFileName');
    const metaFileSize = document.getElementById('metaFileSize');

    if (metaFileName) metaFileName.textContent = name || 'video.mp4';
    if (metaFileSize) {
        metaFileSize.textContent = sizeBytes > 0
            ? `${(sizeBytes / (1024 * 1024)).toFixed(2)} MB`
            : 'From Media Library';
    }
    if (videoPreview && srcUrl) {
        videoPreview.src = srcUrl;
    }
    if (dropPrompt) {
        dropPrompt.classList.add('hidden');
        dropPrompt.style.display = 'none';
    }
    if (previewContainer) {
        previewContainer.classList.remove('hidden');
        previewContainer.style.display = 'flex';
    }
    if (window.lucide) lucide.createIcons();
}

function resetCreateVideoDropZone() {
    selectedFile = null;
    const videoInput = document.getElementById('videoInput');
    const videoPreview = document.getElementById('videoPreview');
    const previewContainer = document.getElementById('previewContainer');
    const dropPrompt = document.getElementById('dropPrompt');
    if (videoInput) videoInput.value = '';
    if (videoPreview) {
        try {
            if (videoPreview.src && videoPreview.src.startsWith('blob:')) {
                URL.revokeObjectURL(videoPreview.src);
            }
        } catch (_) {}
        videoPreview.removeAttribute('src');
        videoPreview.load();
    }
    if (previewContainer) {
        previewContainer.classList.add('hidden');
        previewContainer.style.display = 'none';
    }
    if (dropPrompt) {
        dropPrompt.classList.remove('hidden');
        dropPrompt.style.display = 'flex';
    }
}

function initDropZone() {
    const dropZone = document.getElementById('dropZone');
    const videoInput = document.getElementById('videoInput');
    const removeVideoBtn = document.getElementById('removeVideoBtn');
    const titleInput = document.getElementById('title');
    const titleCounter = document.getElementById('titleCounter');

    if (!dropZone || !videoInput) return;

    dropZone.addEventListener('click', (e) => {
        if (!selectedFile && (!removeVideoBtn || !removeVideoBtn.contains(e.target))) {
            videoInput.click();
        }
    });

    ['dragenter', 'dragover'].forEach(name => {
        dropZone.addEventListener(name, (e) => {
            e.preventDefault();
            dropZone.classList.add('border-light-primary', 'bg-light-surface-container-low');
        });
    });

    ['dragleave', 'drop'].forEach(name => {
        dropZone.addEventListener(name, (e) => {
            e.preventDefault();
            dropZone.classList.remove('border-light-primary', 'bg-light-surface-container-low');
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
        showCreateVideoPreview(file.name, file.size, URL.createObjectURL(file));

        if (titleInput && !titleInput.value) {
            const rawName = file.name.replace(/\.[^/.]+$/, "").replace(/[_-]/g, " ");
            titleInput.value = rawName.substring(0, 80);
            if (titleCounter) titleCounter.textContent = `${titleInput.value.length} / 100`;
            updateMockups();
        }
    }

    if (removeVideoBtn) {
        removeVideoBtn.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            resetCreateVideoDropZone();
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
        modePostNow.className = 'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded bg-light-surface-container-lowest text-light-primary shadow-sm font-body text-label-lg cursor-pointer transition';
        modeSchedule.className = 'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded text-light-on-surface-variant hover:text-light-on-surface font-body text-label-lg cursor-pointer transition';
        scheduleTimeContainer.classList.add('hidden');
        if (publishBtnText) publishBtnText.textContent = '🚀 Publish Everywhere';
    });

    modeSchedule.addEventListener('click', () => {
        isScheduledMode = true;
        modeSchedule.className = 'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded bg-light-surface-container-lowest text-light-primary shadow-sm font-body text-label-lg cursor-pointer transition';
        modePostNow.className = 'inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded text-light-on-surface-variant hover:text-light-on-surface font-body text-label-lg cursor-pointer transition';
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
let isLoadingAccounts = false;
async function loadAccounts() {
    if (isLoadingAccounts) return;
    isLoadingAccounts = true;
    try {
        const res = await fetch('/api/accounts');
        if (!res.ok) return;
        currentAccounts = await res.json();
        renderAccountsChecklist();
        renderAccountsViewLists();

        const ytCount = (currentAccounts.youtube || []).length;
        const fbCount = (currentAccounts.facebook || []).length;
        const igCount = (currentAccounts.instagram || []).length;

        const totalConnected = ytCount + fbCount + igCount;
        const connEl = document.getElementById('dashConnectedCount');
        const hintEl = document.getElementById('dashConnectedHint');
        if (connEl) connEl.textContent = totalConnected;
        if (hintEl) {
            hintEl.textContent = totalConnected > 0 ? 'Ready' : 'Connect';
            hintEl.className = totalConnected > 0 ? 'text-[11px] text-success font-medium' : 'text-[11px] text-light-primary font-medium';
        }
    } catch (e) {
        console.error('Failed to load accounts:', e);
    } finally {
        isLoadingAccounts = false;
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
                <p class="text-xs text-light-on-surface-variant">No social accounts connected yet.</p>
                <button type="button" onclick="switchView('accounts')" class="text-xs text-light-primary underline font-mono">Connect Facebook or YouTube now →</button>
            </div>
        `;
        return;
    }

    let html = '';

    if (ytList.length > 0) {
        html += `
            <div>
                <div class="text-[11px] font-semibold uppercase tracking-wider text-red-600 mb-2 flex items-center">
                    <svg class="w-3.5 h-3.5 mr-1.5 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg> YouTube Channels (${ytList.length})
                </div>
                <div class="space-y-1.5">
                    ${ytList.map(a => `
                        <label class="flex items-center justify-between p-2.5 rounded-xl border border-light-outline-variant hover:border-light-outline-variant bg-light-surface cursor-pointer transition">
                            <div class="flex items-center space-x-2 text-xs">
                                <span class="w-2 h-2 rounded-full bg-red-500"></span>
                                <span class="font-medium text-light-on-surface">${escapeHtml(a.name)}</span>
                            </div>
                            <input type="checkbox" name="target_account" data-platform="youtube" data-id="${a.id}" data-name="${escapeHtml(a.name)}" checked class="account-checkbox w-4 h-4 rounded border-light-outline-variant text-light-primary focus:ring-amber-400 bg-light-surface-variant">
                        </label>
                    `).join('')}
                </div>
            </div>
        `;
    }

    if (fbList.length > 0) {
        html += `
            <div>
                <div class="text-[11px] font-semibold uppercase tracking-wider text-light-primary mb-2 flex items-center">
                    <svg class="w-3.5 h-3.5 mr-1.5 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M22.675 0h-21.35c-.732 0-1.325.593-1.325 1.325v21.351c0 .731.593 1.324 1.325 1.324h11.495v-9.294h-3.128v-3.622h3.128v-2.671c0-3.1 1.893-4.788 4.659-4.788 1.325 0 2.463.099 2.795.143v3.24l-1.918.001c-1.504 0-1.795.715-1.795 1.763v2.313h3.587l-.467 3.622h-3.12v9.293h6.116c.73 0 1.323-.593 1.323-1.325v-21.35c0-.732-.593-1.325-1.325-1.325z"/></svg> Facebook Pages (${fbList.length})
                </div>
                <div class="space-y-1.5">
                    ${fbList.map(a => `
                        <label class="flex items-center justify-between p-2.5 rounded-xl border border-light-outline-variant hover:border-light-outline-variant bg-light-surface cursor-pointer transition">
                            <div class="flex items-center space-x-2 text-xs">
                                <span class="w-2 h-2 rounded-full bg-blue-500"></span>
                                <span class="font-medium text-light-on-surface">${escapeHtml(a.name)}</span>
                            </div>
                            <input type="checkbox" name="target_account" data-platform="facebook" data-id="${a.id}" data-name="${escapeHtml(a.name)}" checked class="account-checkbox w-4 h-4 rounded border-light-outline-variant text-light-primary focus:ring-amber-400 bg-light-surface-variant">
                        </label>
                    `).join('')}
                </div>
            </div>
        `;
    }

    if (igList.length > 0) {
        html += `
            <div>
                <div class="text-[11px] font-semibold uppercase tracking-wider text-pink-600 mb-2 flex items-center">
                    <svg class="w-3.5 h-3.5 mr-1.5 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948 0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98-1.281-.059-1.69-.073-4.949-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.163 6.162 6.163 6.162-2.759 6.162-6.163c0-3.403-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.79-4-4 0-2.209 1.791-4 4-4s4 1.791 4 4c0 2.21-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44c.795 0 1.439-.645 1.439-1.44s-.644-1.44-1.439-1.44z"/></svg> Instagram Accounts (${igList.length})
                </div>
                <div class="space-y-1.5">
                    ${igList.map(a => `
                        <label class="flex items-center justify-between p-2.5 rounded-xl border border-light-outline-variant hover:border-light-outline-variant bg-light-surface cursor-pointer transition">
                            <div class="flex items-center space-x-2 text-xs">
                                <span class="w-2 h-2 rounded-full bg-pink-500"></span>
                                <span class="font-medium text-light-on-surface">${escapeHtml(a.name)}</span>
                            </div>
                            <input type="checkbox" name="target_account" data-platform="instagram" data-id="${a.id}" data-name="${escapeHtml(a.name)}" checked class="account-checkbox w-4 h-4 rounded border-light-outline-variant text-light-primary focus:ring-amber-400 bg-light-surface-variant">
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
            return `<div class="p-3 bg-light-surface rounded-xl border border-light-outline-variant text-light-outline text-xs font-mono">No ${platform} accounts connected.</div>`;
        }
        return items.map(a => `
            <div class="flex items-center justify-between p-3 rounded-xl bg-light-surface border border-light-outline-variant">
                <div class="flex items-center space-x-3">
                    <span class="w-2.5 h-2.5 rounded-full ${color}"></span>
                    <div>
                        <div class="font-medium text-light-on-surface text-xs">${escapeHtml(a.name)}</div>
                        <div class="text-[10px] text-light-outline font-mono">ID: ${a.id}</div>
                    </div>
                </div>
                <button type="button" onclick="deleteAccount('${platform}', '${a.id}')" class="text-xs text-red-600 hover:text-red-700 font-mono p-1 rounded hover:bg-red-950/30 transition cursor-pointer">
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
        const data = await safeParseJson(res);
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

let oauthToastTimer = null;

function dismissOAuthToast() {
    if (oauthToastTimer) {
        clearTimeout(oauthToastTimer);
        oauthToastTimer = null;
    }
    const toast = document.getElementById('oauthToast');
    if (toast) {
        toast.classList.add('hidden');
        toast.classList.remove('flex');
        toast.style.display = 'none';
        toast.innerHTML = '';
    }
}

function checkOAuthRedirectParams() {
    let searchStr = window.location.search;
    if (!searchStr && window.location.hash && window.location.hash.includes('?')) {
        searchStr = '?' + window.location.hash.split('?').slice(1).join('?');
    }
    if (!searchStr) {
        dismissOAuthToast();
        return false;
    }

    const urlParams = new URLSearchParams(searchStr);
    const successType = urlParams.get('oauth_success');
    const oauthError = urlParams.get('oauth_error');
    if (!successType && !oauthError) return false;

    // Clean the URL query parameters immediately to prevent any re-trigger loops
    try {
        window.history.replaceState({}, document.title, window.location.pathname + '#accounts');
    } catch (_) {}

    // Deduplicate within this browser tab session so Back/Forward/re-render never repeats the toast
    const toastSig = `${successType || ''}|${oauthError || ''}|${urlParams.get('channel') || ''}|${urlParams.get('pages') || ''}|${urlParams.get('igs') || ''}`;
    try {
        if (sessionStorage.getItem('omnipost_last_oauth_toast') === toastSig) {
            dismissOAuthToast();
            return true;
        }
        sessionStorage.setItem('omnipost_last_oauth_toast', toastSig);
    } catch (_) {}

    const toast = document.getElementById('oauthToast');
    if (!toast) return true;

    if (oauthToastTimer) {
        clearTimeout(oauthToastTimer);
        oauthToastTimer = null;
    }

    if (successType) {
        toast.className = 'text-xs p-4 rounded-2xl font-mono flex items-center justify-between shadow-lg bg-emerald-500/10 border border-emerald-500/30 text-success';
        let messageHtml = '<strong>Success!</strong> Account connected successfully.';
        if (successType === 'youtube') {
            const ch = urlParams.get('channel') || 'Channel';
            messageHtml = `<strong>Success!</strong> YouTube Channel '<strong>${escapeHtml(ch)}</strong>' connected successfully.`;
        } else if (successType === 'meta' || successType === 'facebook') {
            const pCount = urlParams.get('pages') || '0';
            messageHtml = `<strong>Success!</strong> Connected <strong>${escapeHtml(pCount)}</strong> Facebook Page(s) successfully.`;
        } else if (successType === 'instagram') {
            const igCount = urlParams.get('igs') || '0';
            messageHtml = `<strong>Success!</strong> Connected <strong>${escapeHtml(igCount)}</strong> Instagram profile(s) successfully.`;
        }
        toast.innerHTML = `
            <div class="flex items-center space-x-2">
                <i data-lucide="check-circle" class="w-4 h-4 text-success"></i>
                <span>${messageHtml}</span>
            </div>
            <button type="button" onclick="dismissOAuthToast()" aria-label="Dismiss notification" class="text-light-on-surface-variant hover:text-light-on-surface cursor-pointer p-1"><i data-lucide="x" class="w-4 h-4"></i></button>
        `;
        toast.style.display = 'flex';
        toast.classList.remove('hidden');
        if (window.lucide) lucide.createIcons();
        oauthToastTimer = setTimeout(dismissOAuthToast, 8000);
    } else if (oauthError) {
        toast.className = 'text-xs p-4 rounded-2xl font-mono flex items-center justify-between shadow-lg bg-red-500/10 border border-red-500/30 text-red-700';
        toast.innerHTML = `
            <div class="flex items-center space-x-2">
                <i data-lucide="alert-triangle" class="w-4 h-4 text-red-600"></i>
                <span><strong>Connection Error:</strong> ${escapeHtml(oauthError)}</span>
            </div>
            <button type="button" onclick="dismissOAuthToast()" aria-label="Dismiss notification" class="text-light-on-surface-variant hover:text-light-on-surface cursor-pointer p-1"><i data-lucide="x" class="w-4 h-4"></i></button>
        `;
        toast.style.display = 'flex';
        toast.classList.remove('hidden');
        if (window.lucide) lucide.createIcons();
        oauthToastTimer = setTimeout(dismissOAuthToast, 12000);
    }
    return true;
}

function start1ClickYouTubeAuth() {
    const btn = document.getElementById('btnConnectYt1Click');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i data-lucide="loader-2" class="w-4 h-4 animate-spin mr-2"></i><span>Connecting Google...</span>';
        if (window.lucide) lucide.createIcons();
    }
    window.location.href = '/api/auth/youtube/login';
}

function start1ClickFacebookAuth() {
    const btn = document.getElementById('btnConnectFb1Click');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin mr-1.5"></i><span>Connecting...</span>';
        if (window.lucide) lucide.createIcons();
    }
    window.location.href = '/api/auth/facebook/login';
}

function start1ClickInstagramAuth() {
    const btn = document.getElementById('btnConnectIg1Click');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin mr-1.5"></i><span>Connecting...</span>';
        if (window.lucide) lucide.createIcons();
    }
    window.location.href = '/api/auth/instagram/login';
}

function start1ClickMetaAuth() {
    start1ClickFacebookAuth();
}

async function connectYouTubeChannel() {
    start1ClickYouTubeAuth();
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
        const data = await safeParseJson(res);
        if (res.ok) {
            const addedPage = data.page || data.account || {};
            const igNote = data.instagram ? ` (+ linked Instagram ${data.instagram.name})` : '';
            alert(`✓ Successfully added Page: ${addedPage.name || pageId}${igNote}`);
            if (input) input.value = '';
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
        if (selectedFile instanceof File) {
            formData.append('video', selectedFile);
        } else if (selectedFile && selectedFile.path) {
            formData.append('existing_video_path', selectedFile.path);
            formData.append('existing_video_url', selectedFile.relativeUrl || '');
        } else {
            alert('Please select or drag a video file first.');
            return;
        }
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
        const jobTrackerCard = document.getElementById('jobTrackerCard');
        const jobStatusBadge = document.getElementById('jobStatusBadge');
        const progressBar = document.getElementById('progressBar');
        const progressPercent = document.getElementById('progressPercent');
        const progressMessage = document.getElementById('progressMessage');
        const logTerminal = document.getElementById('logTerminal');
        const resultsBox = document.getElementById('resultsBox');

        publishBtn.disabled = true;
        publishBtnText.textContent = isScheduledMode ? 'Uploading & Scheduling...' : 'Uploading Video...';

        if (!isScheduledMode && jobTrackerCard) {
            jobTrackerCard.classList.remove('hidden');
            if (resultsBox) resultsBox.classList.add('hidden');
            if (progressBar) progressBar.style.width = '2%';
            if (progressPercent) progressPercent.textContent = '0%';
            if (progressMessage) progressMessage.textContent = 'Transferring video to OmniPost server...';
            if (jobStatusBadge) {
                jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-blue-500/20 text-light-primary border border-blue-500/30';
                jobStatusBadge.textContent = 'Transferring';
            }
            if (logTerminal) {
                logTerminal.innerHTML = '<div class="text-light-primary">Uploading video file to OmniPost server before platform distribution...</div>';
            }
        }

        try {
            const data = await new Promise((resolve, reject) => {
                const xhr = new XMLHttpRequest();
                xhr.open('POST', '/api/publish', true);
                xhr.timeout = 0; // Let large video uploads finish without artificial client XHR cutoff

                xhr.upload.onprogress = (ev) => {
                    if (ev.lengthComputable && ev.total > 0) {
                        const pct = Math.min(99, Math.round((ev.loaded / ev.total) * 100));
                        const loadedMb = (ev.loaded / (1024 * 1024)).toFixed(1);
                        const totalMb = (ev.total / (1024 * 1024)).toFixed(1);
                        publishBtnText.textContent = isScheduledMode ? `Uploading (${pct}%)...` : `Uploading (${pct}%)...`;
                        if (!isScheduledMode) {
                            // Map local client->server transfer to 0-15% of tracker bar until background job kicks in
                            const barPct = Math.max(2, Math.round(pct * 0.15));
                            if (progressBar) progressBar.style.width = `${barPct}%`;
                            if (progressPercent) progressPercent.textContent = `${pct}%`;
                            if (progressMessage) progressMessage.textContent = `Uploading video to server (${loadedMb} MB / ${totalMb} MB)...`;
                        }
                    }
                };

                xhr.onload = () => {
                    if (xhr.status === 401) {
                        window.location.href = '/login';
                        reject(new Error('Session expired. Redirecting to login...'));
                        return;
                    }
                    let parsed = {};
                    try {
                        parsed = JSON.parse(xhr.responseText || '{}');
                    } catch (_) {
                        parsed = {};
                    }
                    if (xhr.status >= 200 && xhr.status < 300) {
                        resolve(parsed);
                    } else {
                        const detail = parsed.detail || parsed.message || `Server returned HTTP ${xhr.status}`;
                        reject(new Error(detail));
                    }
                };

                xhr.onerror = () => {
                    reject(new Error('Connection interrupted while uploading video (network drop or server restarted). Please retry.'));
                };
                xhr.onabort = () => {
                    reject(new Error('Video upload was cancelled.'));
                };

                xhr.send(formData);
            });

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
            if (progressMessage) progressMessage.textContent = `❌ ${err.message}`;
            if (jobStatusBadge) {
                jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-red-500/20 text-red-600 border border-red-500/30';
                jobStatusBadge.textContent = 'Upload Failed';
            }
            alert(`Upload / Publish Error: ${err.message}`);
            publishBtn.disabled = false;
            publishBtnText.textContent = isScheduledMode ? '⏰ Schedule Across Accounts' : '🚀 Publish Everywhere';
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
    if (logTerminal) logTerminal.innerHTML = '<div class="text-light-primary">Initializing multi-account upload stream...</div>';
    if (resultsBox) resultsBox.classList.add('hidden');
    if (resultsLinks) resultsLinks.innerHTML = '';

    if (pollInterval) clearInterval(pollInterval);

    let consecutivePollErrors = 0;
    let pollInFlight = false;

    const handlePollAbort = (msg) => {
        clearInterval(pollInterval);
        pollInterval = null;
        if (progressMessage) progressMessage.textContent = `❌ ${msg}`;
        if (jobStatusBadge) {
            jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-red-500/20 text-red-600 border border-red-500/30';
            jobStatusBadge.textContent = 'Connection Lost';
        }
        if (logTerminal) {
            logTerminal.innerHTML += `<div class="text-red-600 font-medium">${escapeHtml(msg)}</div>`;
            logTerminal.scrollTop = logTerminal.scrollHeight;
        }
        const publishBtn = document.getElementById('publishBtn');
        const publishBtnText = document.getElementById('publishBtnText');
        if (publishBtn) publishBtn.disabled = false;
        if (publishBtnText) publishBtnText.textContent = isScheduledMode ? '⏰ Schedule Across Accounts' : '🚀 Publish Everywhere';
    };

    pollInterval = setInterval(async () => {
        if (pollInFlight) return;
        pollInFlight = true;
        try {
            const res = await fetch(`/api/jobs/${jobId}`);
            if (res.status === 404) {
                handlePollAbort('Publishing job state was lost (server may have restarted). Check Drafts & History.');
                return;
            }
            if (!res.ok) {
                consecutivePollErrors += 1;
                if (consecutivePollErrors >= 6) {
                    handlePollAbort(`Unable to reach status endpoint (HTTP ${res.status}). Check Drafts & History.`);
                }
                return;
            }
            consecutivePollErrors = 0;
            const job = await res.json();

            if (progressBar) progressBar.style.width = `${job.progress}%`;
            if (progressPercent) progressPercent.textContent = `${job.progress}%`;

            if (job.status === 'QUEUED') {
                if (progressMessage) progressMessage.textContent = 'Job queued in background...';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-blue-500/20 text-light-primary border border-blue-500/30';
                    jobStatusBadge.textContent = 'Queued';
                }
            } else if (job.status === 'RUNNING') {
                if (progressMessage) progressMessage.textContent = 'Uploading to destinations...';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-amber-500/20 text-light-primary border border-light-outline-variant';
                    jobStatusBadge.textContent = 'Uploading';
                }
            } else if (job.status === 'SUCCESS') {
                if (progressMessage) progressMessage.textContent = '✓ All uploads completed successfully!';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-success border border-emerald-500/30';
                    jobStatusBadge.textContent = 'Success';
                }
                clearInterval(pollInterval);
                pollInterval = null;
                finishJob(job);
            } else if (job.status === 'PARTIAL' || job.status === 'PARTIAL_SUCCESS') {
                if (progressMessage) progressMessage.textContent = 'Finished with some platform warnings/errors.';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-amber-500/20 text-light-primary border border-light-outline-variant';
                    jobStatusBadge.textContent = 'Partial Success';
                }
                clearInterval(pollInterval);
                pollInterval = null;
                finishJob(job);
            } else if (job.status === 'FAILED') {
                if (progressMessage) progressMessage.textContent = '❌ Upload failed across all targets.';
                if (jobStatusBadge) {
                    jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-red-500/20 text-red-600 border border-red-500/30';
                    jobStatusBadge.textContent = 'Failed';
                }
                clearInterval(pollInterval);
                pollInterval = null;
                finishJob(job);
            }

            // Stream logs
            if (logTerminal && job.logs) {
                logTerminal.innerHTML = job.logs.map(l => {
                    let color = 'text-light-on-surface-variant';
                    if (l.includes('✅')) color = 'text-success font-medium';
                    else if (l.includes('❌')) color = 'text-red-600 font-medium';
                    else if (l.includes('⚠️')) color = 'text-yellow-400 font-medium';
                    else if (l.includes('▶')) color = 'text-light-primary';
                    return `<div class="${color}">${escapeHtml(l)}</div>`;
                }).join('');
                logTerminal.scrollTop = logTerminal.scrollHeight;
            }

        } catch (e) {
            console.error('Polling error:', e);
            consecutivePollErrors += 1;
            if (consecutivePollErrors >= 6) {
                handlePollAbort('Network disconnected while polling job status. Please check Drafts & History.');
            }
        } finally {
            pollInFlight = false;
        }
    }, 1200);
}

function extractResultDisplay(targetKey, val) {
    if (typeof val === 'string') {
        return { label: targetKey, url: val };
    }
    if (val && typeof val === 'object') {
        const label = val.account_name || val.platform || targetKey;
        const url = val.url || val.watch_url || '';
        return { label, url };
    }
    return { label: targetKey, url: '' };
}

function finishJob(job) {
    const publishBtn = document.getElementById('publishBtn');
    const publishBtnText = document.getElementById('publishBtnText');
    if (publishBtn) publishBtn.disabled = false;
    if (publishBtnText) publishBtnText.textContent = isScheduledMode ? '⏰ Schedule Across Accounts' : '🚀 Publish Everywhere';

    const resultsBox = document.getElementById('resultsBox');
    const resultsLinks = document.getElementById('resultsLinks');

    if (job.results && Object.keys(job.results).length > 0) {
        if (resultsBox) resultsBox.classList.remove('hidden');
        if (resultsLinks) {
            resultsLinks.innerHTML = Object.entries(job.results).map(([target, rawVal]) => {
                const { label, url } = extractResultDisplay(target, rawVal);
                return `
                <div class="flex items-center justify-between p-2 rounded-lg bg-light-surface-container-lowest border border-light-outline-variant">
                    <span class="text-light-on-surface font-medium">${escapeHtml(label)}</span>
                    ${url ? `
                    <a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="text-light-primary hover:underline underline flex items-center space-x-1">
                        <span>Open Video</span>
                        <i data-lucide="external-link" class="w-3 h-3"></i>
                    </a>` : `<span class="text-success text-xs">Published</span>`}
                </div>
            `;
            }).join('');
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

    if (selectedFile instanceof File) {
        formData.append('video', selectedFile);
    } else if (selectedFile && selectedFile.path) {
        formData.append('existing_video_path', selectedFile.path);
        formData.append('existing_video_url', selectedFile.relativeUrl || '');
    }

    try {
        const res = await fetch('/api/drafts', { method: 'POST', body: formData });
        const data = await safeParseJson(res);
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

        // Publishing Overview Donut Chart + Platform Legend
        const pb = stats.platform_breakdown || {};
        const ytCnt = Number(pb.youtube || 0);
        const fbCnt = Number(pb.facebook || 0);
        const igCnt = Number(pb.instagram || 0);
        const platTotal = ytCnt + fbCnt + igCnt;

        const ytStatEl = document.getElementById('overviewYtStat');
        const fbStatEl = document.getElementById('overviewFbStat');
        const igStatEl = document.getElementById('overviewIgStat');
        const ytBarEl = document.getElementById('overviewYtBar');
        const fbBarEl = document.getElementById('overviewFbBar');
        const igBarEl = document.getElementById('overviewIgBar');

        const pctOf = (c) => platTotal > 0 ? Math.round((c / platTotal) * 100) : 0;
        const fmtPlat = (c) => `${c} ${c === 1 ? 'post' : 'posts'} (${pctOf(c)}%)`;
        if (ytStatEl) ytStatEl.textContent = fmtPlat(ytCnt);
        if (fbStatEl) fbStatEl.textContent = fmtPlat(fbCnt);
        if (igStatEl) igStatEl.textContent = fmtPlat(igCnt);
        if (ytBarEl) ytBarEl.style.width = `${pctOf(ytCnt)}%`;
        if (fbBarEl) fbBarEl.style.width = `${pctOf(fbCnt)}%`;
        if (igBarEl) igBarEl.style.width = `${pctOf(igCnt)}%`;

        // Upcoming schedule list in Stitch light card style
        const dashUpcoming = document.getElementById('dashUpcomingList');
        if (dashUpcoming) {
            if (!stats.upcoming || stats.upcoming.length === 0) {
                dashUpcoming.innerHTML = `
                    <div class="flex-1 flex flex-col items-center justify-center text-center py-6 px-4 rounded-md bg-light-surface border border-light-outline-variant gap-2">
                        <span class="w-11 h-11 rounded-full bg-light-surface-container-low text-light-primary flex items-center justify-center">
                            <span class="material-symbols-outlined text-[22px]" aria-hidden="true">event_available</span>
                        </span>
                        <div class="flex flex-col gap-1 max-w-xs">
                            <span class="font-headline text-headline-sm text-light-on-surface">No videos scheduled yet</span>
                            <span class="font-body text-body-sm text-light-on-surface-variant">Pick a date and time to auto-post your next Short or Reel.</span>
                        </div>
                    </div>
                `;
            } else {
                dashUpcoming.innerHTML = stats.upcoming.slice(0, 3).map(u => {
                    const firstPlat = String((u.targets && u.targets[0] && u.targets[0].platform) || 'youtube').toLowerCase();
                    const platIcon = firstPlat === 'facebook' ? 'facebook' : (firstPlat === 'instagram' ? 'instagram' : 'youtube');
                    const platColor = firstPlat === 'facebook' ? 'text-blue-600' : (firstPlat === 'instagram' ? 'text-pink-600' : 'text-red-600');
                    const dateFormatted = new Date(u.scheduled_time).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
                    return `
                        <button type="button" onclick="switchView('queue')" class="w-full text-left p-3 rounded-md bg-light-surface hover:bg-light-surface-container-low border border-light-outline-variant flex items-center justify-between gap-3 transition cursor-pointer">
                            <div class="flex items-center space-x-3 min-w-0">
                                <div class="w-10 h-9 rounded bg-light-surface-container border border-light-outline-variant flex items-center justify-center shrink-0 relative text-light-primary">
                                    <i data-lucide="play" class="w-3.5 h-3.5"></i>
                                    <span class="absolute -bottom-1 -right-1 w-4 h-4 rounded-full bg-white border border-light-outline-variant flex items-center justify-center">
                                        ${renderPlatformBadgeIcon(firstPlat, "w-2.5 h-2.5 " + platColor)}
                                    </span>
                                </div>
                                <div class="min-w-0">
                                    <div class="text-xs font-semibold text-light-on-surface truncate">${escapeHtml(u.title)}</div>
                                    <div class="text-[11px] text-light-on-surface-variant flex items-center space-x-1 mt-0.5">
                                        <i data-lucide="calendar" class="w-2.5 h-2.5"></i>
                                        <span>${dateFormatted}</span>
                                    </div>
                                </div>
                            </div>
                            <span class="text-[11px] font-medium px-2.5 py-0.5 rounded-full bg-light-surface-container-low text-light-primary border border-light-outline-variant shrink-0">Scheduled</span>
                        </button>
                    `;
                }).join('');
                if (window.lucide) lucide.createIcons();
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
        html += `<div class="bg-light-surface border border-light-outline-variant rounded-xl p-2 min-h-[90px] opacity-30"></div>`;
    }

    // Days of current month
    for (let day = 1; day <= totalDays; day++) {
        const dateStr = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
        const isToday = today.getFullYear() === year && today.getMonth() === month && today.getDate() === day;

        // Match events for this date
        const dayEvents = events.filter(ev => ev.start && ev.start.startsWith(dateStr));

        html += `
            <div onclick="calendarDayClicked('${dateStr}')" class="bg-light-surface border ${isToday ? 'border-light-primary ring-1 ring-amber-500' : 'border-light-outline-variant'} hover:border-light-primary/60 rounded-xl p-2 min-h-[95px] flex flex-col justify-between transition cursor-pointer group">
                <div class="flex items-center justify-between">
                    <span class="text-xs font-mono font-semibold ${isToday ? 'text-light-primary font-bold' : 'text-light-on-surface-variant'}">${day}</span>
                    <span class="text-[9px] text-light-outline opacity-0 group-hover:opacity-100 transition font-mono">+ Add</span>
                </div>
                <div class="space-y-1 mt-1 overflow-y-auto max-h-16">
                    ${dayEvents.map(ev => {
                        let badgeColor = 'bg-blue-600/20 text-light-primary border-blue-500/30';
                        if (ev.status === 'PUBLISHED' || ev.status === 'SUCCESS') badgeColor = 'bg-emerald-600/20 text-success border-emerald-500/30';
                        else if (ev.status === 'FAILED') badgeColor = 'bg-red-600/20 text-red-700 border-red-500/30';
                        else if (ev.status === 'DRAFT') badgeColor = 'bg-amber-600/20 text-light-primary border-light-outline-variant';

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
    const bulkBar = document.getElementById('queueBulkActionBar');
    if (!container) return;

    try {
        const res = await fetch('/api/posts?status=SCHEDULED');
        const posts = await res.json();

        if (!posts || posts.length === 0) {
            if (bulkBar) bulkBar.classList.add('hidden');
            container.innerHTML = `<div class="text-xs text-light-outline font-mono py-8 text-center">No pending scheduled posts. Schedule one from Create Post!</div>`;
            return;
        }

        if (bulkBar) {
            bulkBar.classList.remove('hidden');
            bulkBar.classList.add('flex');
        }
        window._queuePostsById = {};
        container.innerHTML = posts.map(p => {
            window._queuePostsById[p.id] = p;
            const targetsStr = (p.targets || []).map(t => t.name || t.platform).join(', ');
            const dateFormatted = new Date(p.scheduled_time).toLocaleString();

            return `
                <div class="p-4 rounded-xl bg-light-surface border border-light-outline-variant flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                    <div class="flex items-start space-x-3 min-w-0">
                        <input type="checkbox" class="queue-post-checkbox mt-1 rounded border-light-outline-variant text-light-primary focus:ring-light-primary bg-light-surface cursor-pointer shrink-0" data-post-id="${escapeHtml(p.id)}" onchange="updateBulkSelectionUI('queue')">
                        <div class="space-y-1 min-w-0">
                            <div class="text-sm font-semibold text-light-on-surface break-words">${escapeHtml(p.title)}</div>
                            <div class="text-xs text-light-on-surface-variant font-mono">Scheduled: <span class="text-light-primary">${escapeHtml(dateFormatted)}</span> • Targets: ${escapeHtml(targetsStr)}</div>
                        </div>
                    </div>
                    <div class="flex items-center space-x-2 shrink-0">
                        <button type="button" onclick="openRescheduleModalById('${escapeHtml(p.id)}')" class="py-1.5 px-3 rounded-lg bg-light-surface-variant hover:bg-light-surface-container text-light-on-surface-variant text-xs font-mono transition cursor-pointer">
                            Reschedule
                        </button>
                        <button type="button" onclick="deletePost('${escapeHtml(p.id)}')" class="py-1.5 px-3 rounded-lg bg-red-950/40 hover:bg-red-900/60 text-red-600 text-xs font-mono transition cursor-pointer">
                            Cancel
                        </button>
                    </div>
                </div>
            `;
        }).join('');

        updateBulkSelectionUI('queue');
        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Failed to load queue items:', e);
    }
}

function getSelectedPostIds(source) {
    const cls = source === 'history' ? '.history-post-checkbox' : '.queue-post-checkbox';
    return Array.from(document.querySelectorAll(`${cls}:checked`))
        .map(cb => cb.getAttribute('data-post-id'))
        .filter(Boolean);
}

function updateBulkSelectionUI(source) {
    const prefix = source === 'history' ? 'history' : 'queue';
    const cls = source === 'history' ? '.history-post-checkbox' : '.queue-post-checkbox';
    const allBoxes = Array.from(document.querySelectorAll(cls));
    const checkedCount = allBoxes.filter(cb => cb.checked).length;

    const selectAll = document.getElementById(`${prefix}SelectAllCheckbox`);
    if (selectAll) {
        selectAll.checked = allBoxes.length > 0 && checkedCount === allBoxes.length;
        selectAll.indeterminate = checkedCount > 0 && checkedCount < allBoxes.length;
    }
    const badge = document.getElementById(`${prefix}SelectedCountBadge`);
    if (badge) badge.textContent = `${checkedCount} selected`;

    const resBtn = document.getElementById(`${prefix}BulkRescheduleBtn`);
    const delBtn = document.getElementById(`${prefix}BulkDeleteBtn`);
    if (resBtn) resBtn.disabled = checkedCount === 0;
    if (delBtn) delBtn.disabled = checkedCount === 0;
}

function toggleSelectAllPosts(source, isChecked) {
    const cls = source === 'history' ? '.history-post-checkbox' : '.queue-post-checkbox';
    document.querySelectorAll(cls).forEach(cb => {
        cb.checked = !!isChecked;
    });
    updateBulkSelectionUI(source);
}

function toggleBulkRescheduleInterval() {
    const mode = document.getElementById('bulkRescheduleMode')?.value || 'interval';
    const row = document.getElementById('bulkRescheduleIntervalRow');
    if (row) row.classList.toggle('hidden', mode !== 'interval');
}

function openBulkRescheduleModal(source) {
    const ids = getSelectedPostIds(source);
    if (ids.length === 0) {
        alert('Please select at least one post first.');
        return;
    }
    const modal = document.getElementById('bulkRescheduleModal');
    if (!modal) return;

    const srcInput = document.getElementById('bulkRescheduleSource');
    const countLabel = document.getElementById('bulkRescheduleCountLabel');
    const startInput = document.getElementById('bulkRescheduleStartInput');
    if (srcInput) srcInput.value = source;
    if (countLabel) countLabel.textContent = String(ids.length);
    if (startInput) {
        const d = new Date(Date.now() + 20 * 60000);
        const pad = n => String(n).padStart(2, '0');
        startInput.value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }
    toggleBulkRescheduleInterval();
    modal.classList.remove('hidden');
}

function closeBulkRescheduleModal() {
    const modal = document.getElementById('bulkRescheduleModal');
    if (modal) modal.classList.add('hidden');
}

async function confirmBulkReschedule() {
    const source = document.getElementById('bulkRescheduleSource')?.value || 'queue';
    const ids = getSelectedPostIds(source);
    const mode = document.getElementById('bulkRescheduleMode')?.value || 'interval';
    const rawStart = document.getElementById('bulkRescheduleStartInput')?.value;
    const intervalHours = parseFloat(document.getElementById('bulkRescheduleIntervalInput')?.value || '1');
    const btn = document.getElementById('bulkRescheduleConfirmBtn');

    if (ids.length === 0 || !rawStart) {
        alert('Please select posts and a valid start date/time.');
        return;
    }
    const startDt = new Date(rawStart);
    if (isNaN(startDt.getTime())) {
        alert('Invalid date/time selected.');
        return;
    }

    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/posts/bulk-reschedule', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                post_ids: ids,
                mode,
                start_time: startDt.toISOString(),
                interval_hours: isNaN(intervalHours) ? 1.0 : intervalHours
            })
        });
        const data = await safeParseJson(res);
        if (!res.ok) {
            throw new Error(data.detail || `Failed (HTTP ${res.status})`);
        }
        closeBulkRescheduleModal();
        await Promise.all([loadQueueItems(), loadHistoryPosts(), loadDashboardStats()]);
        if (typeof renderCalendar === 'function' && currentView === 'calendar') renderCalendar();
        alert(`✓ Rescheduled ${data.rescheduled_count} post(s) successfully!`);
    } catch (e) {
        alert(`Bulk Reschedule Failed: ${e.message}`);
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function bulkDeleteSelectedPosts(source) {
    const ids = getSelectedPostIds(source);
    if (ids.length === 0) {
        alert('Please select at least one post to delete.');
        return;
    }
    if (!confirm(`Delete ${ids.length} selected post(s)? Any active schedules for these posts will also be cancelled.`)) {
        return;
    }
    try {
        const res = await fetch('/api/posts/bulk-delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ post_ids: ids })
        });
        const data = await safeParseJson(res);
        if (!res.ok) {
            throw new Error(data.detail || `Failed (HTTP ${res.status})`);
        }
        await Promise.all([loadQueueItems(), loadHistoryPosts(), loadDashboardStats()]);
        if (typeof renderCalendar === 'function' && currentView === 'calendar') renderCalendar();
        alert(`✓ Deleted ${data.deleted_count} post(s) successfully!`);
    } catch (e) {
        alert(`Bulk Delete Failed: ${e.message}`);
    }
}

function openRescheduleModalById(postId) {
    const p = (window._queuePostsById || {})[postId];
    openRescheduleModal(postId, p ? p.scheduled_time : '');
}

function openRescheduleModal(postId, currentIso) {
    const modal = document.getElementById('rescheduleModal');
    const idInput = document.getElementById('reschedulePostId');
    const timeInput = document.getElementById('rescheduleTimeInput');
    if (!modal) return;

    if (idInput) idInput.value = postId;
    if (timeInput) {
        let date = currentIso ? new Date(currentIso) : new Date(Date.now() + 15 * 60000);
        if (isNaN(date.getTime()) || date.getTime() <= Date.now()) {
            date = new Date(Date.now() + 15 * 60000);
        }
        const pad = n => String(n).padStart(2, '0');
        timeInput.value = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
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
    if (!postId || !timeInput) {
        alert('Please select a new date and time.');
        return;
    }
    const targetDt = new Date(timeInput);
    if (isNaN(targetDt.getTime())) {
        alert('Invalid date/time selected.');
        return;
    }

    try {
        const res = await fetch('/api/calendar/reschedule', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                post_id: postId,
                new_time: targetDt.toISOString()
            })
        });
        const data = await safeParseJson(res);
        if (res.ok) {
            closeRescheduleModal();
            loadQueueItems();
            loadDashboardStats();
            if (typeof renderCalendar === 'function' && currentView === 'calendar') renderCalendar();
            alert('✓ Post rescheduled successfully!');
        } else {
            alert(`Failed to reschedule post: ${data.detail || 'Unknown error'}`);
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
        const data = await safeParseJson(res);
        if (!res.ok || !Array.isArray(data)) {
            throw new Error((data && data.detail) || `Failed to load posts (HTTP ${res.status})`);
        }
        allHistoryPosts = data;
        renderFilteredHistory();
    } catch (e) {
        console.error('Failed to load history:', e);
        container.innerHTML = `<div class="text-xs text-red-600 font-mono py-8 text-center">Error loading posts: ${escapeHtml(e.message)}</div>`;
    }
}

function filterHistory(filterStatus) {
    currentHistFilter = filterStatus;
    document.querySelectorAll('.hist-filter-btn').forEach(b => {
        b.className = 'hist-filter-btn py-1.5 px-3 rounded-lg text-xs font-medium text-light-on-surface-variant hover:text-light-on-surface cursor-pointer';
    });
    const activeBtn = document.getElementById(`filterHist-${filterStatus}`);
    if (activeBtn) {
        activeBtn.className = 'hist-filter-btn py-1.5 px-3 rounded-lg text-xs font-semibold bg-light-primary text-light-on-primary font-semibold shadow-sm cursor-pointer';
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
        filtered = filtered.filter(p => {
            const st = (p.status || '').toUpperCase();
            if (currentHistFilter === 'FAILED') {
                return st === 'FAILED' || st === 'PARTIAL' || st === 'PARTIAL_SUCCESS';
            }
            return st === currentHistFilter;
        });
    }
    if (search) {
        filtered = filtered.filter(p => 
            (p.title || '').toLowerCase().includes(search) || 
            (p.tags || '').toLowerCase().includes(search)
        );
    }

    const bulkBar = document.getElementById('historyBulkActionBar');
    if (filtered.length === 0) {
        if (bulkBar) bulkBar.classList.add('hidden');
        container.innerHTML = `<div class="text-xs text-light-outline font-mono py-8 text-center">No posts found matching filter.</div>`;
        return;
    }

    if (bulkBar) {
        bulkBar.classList.remove('hidden');
        bulkBar.classList.add('flex');
    }
    container.innerHTML = filtered.map(p => {
        const st = (p.status || '').toUpperCase();
        let badgeColor = 'bg-blue-600/20 text-light-primary border-blue-500/30';
        if (st === 'PUBLISHED' || st === 'SUCCESS') badgeColor = 'bg-emerald-600/20 text-success border-emerald-500/30';
        else if (st === 'FAILED') badgeColor = 'bg-red-600/20 text-red-600 border-red-500/30';
        else if (st === 'DRAFT' || st === 'PARTIAL' || st === 'PARTIAL_SUCCESS') badgeColor = 'bg-amber-600/20 text-light-primary border-light-outline-variant';

        const targetsList = (p.targets || []).map(t => t.name || t.platform).join(', ');
        const dateFormatted = new Date(p.created_at || Date.now()).toLocaleDateString();

        const hasErrors = p.errors && Object.keys(p.errors).length > 0;
        const canRetry = st === 'FAILED' || st === 'PARTIAL' || st === 'PARTIAL_SUCCESS' || hasErrors;
        const isDraft = st === 'DRAFT';

        return `
            <div class="p-4 rounded-xl bg-light-surface border border-light-outline-variant flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                <div class="flex items-start space-x-3 min-w-0 w-full">
                    <input type="checkbox" class="history-post-checkbox mt-2.5 rounded border-light-outline-variant text-light-primary focus:ring-light-primary bg-light-surface cursor-pointer shrink-0" data-post-id="${escapeHtml(p.id)}" onchange="updateBulkSelectionUI('history')">
                    <div class="w-10 h-10 rounded-lg bg-light-surface-container-low border border-light-outline-variant flex items-center justify-center shrink-0 text-light-primary">
                        <i data-lucide="video" class="w-5 h-5"></i>
                    </div>
                    <div class="space-y-1 min-w-0 flex-1">
                        <div class="flex flex-wrap items-center gap-2">
                            <span class="text-sm font-semibold text-light-on-surface break-words">${escapeHtml(p.title || 'Untitled')}</span>
                            <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border ${badgeColor}">${escapeHtml(p.status || 'UNKNOWN')}</span>
                        </div>
                        <p class="text-xs text-light-on-surface-variant line-clamp-1">${escapeHtml(p.caption || '')}</p>
                        <div class="text-[10px] text-light-outline font-mono break-words">${dateFormatted} • Destinations: ${escapeHtml(targetsList || 'None')}</div>
                    </div>
                </div>

                <div class="flex flex-wrap items-center gap-2 shrink-0 w-full md:w-auto">
                    ${isDraft ? `
                        <button type="button" onclick="loadDraftIntoCreate('${p.id}')" class="py-1.5 px-3 rounded-lg bg-light-surface-container-low hover:bg-light-surface-container border border-light-outline-variant text-light-primary text-xs font-semibold flex items-center space-x-1 cursor-pointer">
                            <i data-lucide="edit-3" class="w-3.5 h-3.5"></i>
                            <span>Edit / Publish</span>
                        </button>
                    ` : ''}
                    ${canRetry ? `
                        <button type="button" onclick="retryPostTargets('${p.id}')" class="py-1.5 px-3 rounded-lg bg-red-600/20 hover:bg-red-600/30 border border-red-500/30 text-red-700 text-xs font-semibold flex items-center space-x-1 cursor-pointer">
                            <i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i>
                            <span>Retry Failed</span>
                        </button>
                    ` : ''}
                    <button type="button" onclick="openPostDetailModal('${p.id}')" class="py-1.5 px-3 rounded-lg bg-light-surface-variant hover:bg-light-surface-container text-light-on-surface-variant text-xs font-mono cursor-pointer">
                        Details & Logs
                    </button>
                    <button type="button" onclick="deletePost('${p.id}')" class="py-1.5 px-2.5 rounded-lg text-red-600 hover:bg-red-950/30 font-mono text-xs cursor-pointer">
                        <i data-lucide="trash-2" class="w-4 h-4"></i>
                    </button>
                </div>
            </div>
        `;
    }).join('');

    updateBulkSelectionUI('history');
    if (window.lucide) lucide.createIcons();
}

async function loadDraftIntoCreate(postId) {
    try {
        const res = await fetch(`/api/posts/${postId}`);
        if (!res.ok) throw new Error('Draft not found');
        const p = await res.json();

        switchView('create');

        const titleInput = document.getElementById('title');
        const titleCounter = document.getElementById('titleCounter');
        const captionInput = document.getElementById('caption');
        const tagsInput = document.getElementById('tags');
        const privacyInput = document.getElementById('privacy');

        if (titleInput) titleInput.value = p.title || '';
        if (titleCounter && titleInput) titleCounter.textContent = `${titleInput.value.length} / 100`;
        if (captionInput) captionInput.value = p.caption || '';
        if (tagsInput) tagsInput.value = Array.isArray(p.tags) ? p.tags.join(', ') : (p.tags || '');
        if (privacyInput && p.privacy) privacyInput.value = p.privacy;

        if (p.video_path) {
            selectedFile = {
                name: (p.video_path.split('/').pop() || 'draft_video.mp4').replace(/^[a-f0-9]+_/, ''),
                size: 0,
                path: p.video_path,
                relativeUrl: p.relative_video_url || '',
                fromDraft: true
            };
            showCreateVideoPreview(selectedFile.name, 0, resolveMediaHref(p.relative_video_url || ''));
        } else {
            resetCreateVideoDropZone();
        }
        updateMockups();
    } catch (e) {
        alert(`Error loading draft: ${e.message}`);
    }
}

async function retryPostTargets(postId) {
    if (!confirm('Re-trigger upload for failed targets on this post?')) return;
    try {
        const res = await fetch(`/api/posts/${postId}/retry`, { method: 'POST' });
        const data = await safeParseJson(res);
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
                    <div class="p-3 rounded-xl bg-light-surface border border-light-outline-variant space-y-1">
                        <div><strong class="text-light-primary">Status:</strong> ${p.status}</div>
                        <div><strong class="text-light-primary">Created:</strong> ${p.created_at || 'N/A'}</div>
                        <div><strong class="text-light-primary">Scheduled:</strong> ${p.scheduled_time || 'None'}</div>
                        <div><strong class="text-light-primary">Published:</strong> ${p.published_time || 'None'}</div>
                    </div>

                    ${p.relative_video_url ? `
                        <div>
                            <strong class="text-light-on-surface-variant block mb-1">Attached Media:</strong>
                            <a href="${escapeHtml(resolveMediaHref(p.relative_video_url))}" target="_blank" class="text-light-primary underline">${escapeHtml(p.relative_video_url)}</a>
                        </div>
                    ` : ''}

                    <div>
                        <strong class="text-light-on-surface-variant block mb-1">Description / Caption:</strong>
                        <div class="p-2.5 rounded-lg bg-light-surface border border-light-outline-variant text-light-on-surface-variant whitespace-pre-wrap">${escapeHtml(p.caption || 'No caption')}</div>
                    </div>

                    ${p.results && Object.keys(p.results).length > 0 ? `
                        <div>
                            <strong class="text-success block mb-1">Published URLs:</strong>
                            <div class="p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 space-y-1">
                                ${Object.entries(p.results).map(([target, rawVal]) => {
                                    const { label, url } = extractResultDisplay(target, rawVal);
                                    return url
                                        ? `<div>${escapeHtml(label)}: <a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="text-light-primary underline">${escapeHtml(url)}</a></div>`
                                        : `<div>${escapeHtml(label)}: <span class="text-success">Published</span></div>`;
                                }).join('')}
                            </div>
                        </div>
                    ` : ''}

                    ${p.errors && Object.keys(p.errors).length > 0 ? `
                        <div>
                            <strong class="text-red-600 block mb-1">Platform Errors:</strong>
                            <div class="p-2.5 rounded-lg bg-red-50 border border-red-200 text-red-700 space-y-1">
                                ${Object.entries(p.errors).map(([target, err]) => `
                                    <div><strong>${escapeHtml(target)}:</strong> ${escapeHtml(String(err))}</div>
                                `).join('')}
                            </div>
                        </div>
                    ` : ''}

                    ${p.logs && p.logs.length > 0 ? `
                        <div>
                            <strong class="text-light-on-surface-variant block mb-1">Execution Logs:</strong>
                            <div class="p-2.5 rounded-lg bg-slate-900 text-slate-200 border border-light-outline-variant max-h-48 overflow-y-auto space-y-1 text-[11px]">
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
        const templates = await safeParseJson(res);
        if (!res.ok || !Array.isArray(templates)) {
            throw new Error((templates && templates.detail) || `Failed to load templates (HTTP ${res.status})`);
        }

        if (!templates || templates.length === 0) {
            container.innerHTML = `<div class="text-xs text-light-outline font-mono py-8 text-center col-span-3">No templates created yet. Click "+ New Template" to create one!</div>`;
            return;
        }

        window._templatesById = {};
        container.innerHTML = templates.map(t => {
            window._templatesById[t.id] = t;
            return `
            <div class="p-4 rounded-xl bg-light-surface border border-light-outline-variant space-y-3 flex flex-col justify-between">
                <div class="space-y-2">
                    <div class="flex items-center justify-between">
                        <span class="text-xs font-semibold text-light-on-surface">${escapeHtml(t.name)}</span>
                        <span class="text-[10px] font-mono px-2 py-0.5 rounded-full bg-light-surface-container-low text-light-primary border border-light-outline-variant">${escapeHtml(t.platform || 'all')}</span>
                    </div>
                    ${t.title ? `<div class="text-xs text-light-on-surface-variant font-medium">${escapeHtml(t.title)}</div>` : ''}
                    <p class="text-xs text-light-on-surface-variant line-clamp-3">${escapeHtml(t.caption || '')}</p>
                    ${t.tags ? `<div class="text-[10px] text-light-primary font-mono truncate">#${escapeHtml(t.tags)}</div>` : ''}
                </div>
                <div class="flex items-center justify-between pt-2 border-t border-light-outline-variant">
                    <button type="button" onclick="applyTemplateById('${escapeHtml(t.id)}')" class="text-xs text-light-primary hover:underline font-medium cursor-pointer">
                        Apply to Post →
                    </button>
                    <button type="button" onclick="deleteTemplate('${escapeHtml(t.id)}')" class="text-xs text-red-600 hover:text-red-700 font-mono cursor-pointer">
                        <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                    </button>
                </div>
            </div>
        `;
        }).join('');

        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Failed to load templates:', e);
        container.innerHTML = `<div class="text-xs text-red-600 font-mono py-8 text-center col-span-3">Error loading templates: ${escapeHtml(e.message)}</div>`;
    }
}

function applyTemplateById(tplId) {
    const t = (window._templatesById || {})[tplId];
    if (!t) return;
    applyTemplate(t.title || '', t.caption || '', t.tags || '');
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
        const data = await safeParseJson(res);
        if (res.ok) {
            if (document.getElementById('tplNameInput')) document.getElementById('tplNameInput').value = '';
            if (document.getElementById('tplTitleInput')) document.getElementById('tplTitleInput').value = '';
            if (document.getElementById('tplCaptionInput')) document.getElementById('tplCaptionInput').value = '';
            if (document.getElementById('tplTagsInput')) document.getElementById('tplTagsInput').value = '';
            closeNewTemplateModal();
            loadTemplates();
        } else {
            alert(`Failed to save template: ${data.detail || `HTTP ${res.status}`}`);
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
    if (!document.getElementById('viewSettings')) return;
    try {
        const res = await fetch('/api/settings');
        if (!res.ok) return;
        const s = await res.json();

        const appId = document.getElementById('mainMetaAppIdInput');
        const hint = document.getElementById('mainMetaTokenHint');
        const handle = document.getElementById('mainPrefCreatorHandle');
        const baseUrl = document.getElementById('mainPrefPublicBaseUrl');

        if (appId) appId.value = s.meta_app_id || '';
        if (hint) hint.textContent = s.has_meta_token ? `Current: ${s.meta_token_masked || 'Configured'}` : 'No token set';
        if (handle) handle.value = s.creator_handle || '';
        if (baseUrl) baseUrl.value = s.public_base_url || '';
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
        const data = await safeParseJson(res);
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
        const data = await safeParseJson(res);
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
        const json = await safeParseJson(res);
        if (!res.ok) throw new Error(json.detail || `Failed to generate content (HTTP ${res.status})`);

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
    if (engineLabel) {
        engineLabel.textContent = genResult.warning
            ? `${genResult.model || 'smart-viral-engine'} (${genResult.warning})`
            : (genResult.model || 'Gemini / OpenAI');
        engineLabel.className = genResult.warning ? 'text-light-primary font-mono text-[11px]' : '';
    }

    // 1. Render Title Variations
    const titlesList = document.getElementById('aiTitlesList');
    if (titlesList && lastAiData.titles) {
        titlesList.innerHTML = lastAiData.titles.map((t, idx) => `
            <label class="flex items-center space-x-3 p-3 rounded-xl bg-light-surface border border-light-outline-variant hover:border-light-primary/60 transition cursor-pointer group">
                <input type="radio" name="selected_ai_title" value="${escapeHtml(t)}" ${idx === 0 ? 'checked' : ''} class="w-4 h-4 text-amber-500 focus:ring-amber-400 bg-light-surface-variant border-light-outline-variant">
                <input type="text" id="aiTitleOption_${idx}" value="${escapeHtml(t)}" class="flex-1 bg-transparent text-xs text-light-on-surface focus:outline-none focus:border-b focus:border-light-primary py-0.5">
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
            <span class="inline-block px-2 py-0.5 m-0.5 rounded bg-red-50 text-red-700 border border-red-200 text-[10px]">${escapeHtml(kw)}</span>
        `).join('');
    }

    if (metaCont && (lastAiData.tags?.facebook || lastAiData.tags?.instagram)) {
        const metaTags = lastAiData.tags.facebook || lastAiData.tags.instagram || [];
        metaCont.innerHTML = metaTags.map(tg => `
            <span class="inline-block px-2 py-0.5 m-0.5 rounded bg-light-surface-container-low text-light-primary border border-light-outline-variant text-[10px]">${escapeHtml(tg)}</span>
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
                ? 'ai-desc-tab text-[11px] font-mono px-2 py-0.5 rounded border border-light-primary text-light-primary cursor-pointer'
                : 'ai-desc-tab text-[11px] font-mono px-2 py-0.5 rounded border border-transparent text-light-on-surface-variant hover:text-light-on-surface cursor-pointer';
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
            container.innerHTML = `<div class="text-xs text-light-outline font-mono py-6 text-center">No past AI generations yet.</div>`;
            return;
        }

        container.innerHTML = list.map(item => {
            const dateFormatted = new Date(item.created_at).toLocaleString();
            const titlesCount = (item.results?.titles || []).length;

            return `
                <div class="p-3.5 rounded-xl bg-light-surface border border-light-outline-variant flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                    <div class="space-y-1">
                        <div class="text-xs font-semibold text-light-on-surface truncate max-w-[360px]">${escapeHtml(item.topic)}</div>
                        <div class="text-[10px] text-light-on-surface-variant font-mono">${dateFormatted} • Tone: ${item.tone} • Language: ${item.language} • ${titlesCount} Titles</div>
                    </div>
                    <div class="flex items-center space-x-2">
                        <button type="button" onclick="reuseAiHistory('${item.id}')" class="py-1 px-2.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-light-primary text-xs font-mono transition cursor-pointer">
                            Load
                        </button>
                        <button type="button" onclick="deleteAiHistory('${item.id}')" class="py-1 px-2 rounded-lg text-red-600 hover:bg-red-950/40 font-mono text-xs cursor-pointer">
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
    if (!document.getElementById('viewSettings')) return;
    await originalLoadSettings();
    try {
        const res = await fetch('/api/settings');
        if (!res.ok) return;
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
            dropZone.classList.add('border-light-primary', 'bg-light-surface-container-low');
        }, false);
    });

    ['dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.remove('border-light-primary', 'bg-light-surface-container-low');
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

function ensureDefaultBulkStart() {
    const startInput = document.getElementById('bulkIntervalStart');
    if (startInput && !startInput.value) {
        const dt = new Date(Date.now() + 30 * 60000);
        const pad = n => String(n).padStart(2, '0');
        startInput.value = `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
    }
}

function setBulkMode(mode) {
    currentBulkMode = mode;
    ['queue', 'interval', 'custom'].forEach(m => {
        const btn = document.getElementById(`bulkModeBtn-${m}`);
        if (!btn) return;
        if (m === mode) {
            btn.className = 'bulk-mode-btn py-1.5 px-3 rounded-lg text-xs font-semibold bg-light-primary text-light-on-primary font-semibold shadow-sm cursor-pointer';
        } else {
            btn.className = 'bulk-mode-btn py-1.5 px-3 rounded-lg text-xs font-medium text-light-on-surface-variant hover:text-light-on-surface cursor-pointer';
        }
    });

    const intervalCont = document.getElementById('bulkIntervalSettings');
    if (intervalCont) {
        if (mode === 'interval') {
            intervalCont.classList.remove('hidden');
            ensureDefaultBulkStart();
        } else {
            intervalCont.classList.add('hidden');
        }
    }
    if (mode !== 'custom') {
        recalculateActiveBulkBatch();
    }
}

async function recalculateActiveBulkBatch() {
    if (!currentBulkBatch || !currentBulkBatch.id) return;
    if (!currentBulkBatchItems || currentBulkBatchItems.length === 0) return;
    const rawHours = parseFloat(document.getElementById('bulkIntervalHours')?.value || '1');
    const intervalHours = (!isNaN(rawHours) && rawHours >= 0.25) ? rawHours : 1.0;
    const startVal = document.getElementById('bulkIntervalStart')?.value || '';
    let startIso = null;
    if (currentBulkMode === 'interval' && startVal) {
        const parsedStart = new Date(startVal);
        if (!isNaN(parsedStart.getTime())) {
            startIso = parsedStart.toISOString();
        }
    }
    try {
        const res = await fetch(`/api/bulk/batches/${currentBulkBatch.id}/recalculate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode: currentBulkMode, interval_hours: intervalHours, start_time: startIso })
        });
        const json = await safeParseJson(res);
        if (!res.ok) return;
        if (Array.isArray(json.items)) {
            currentBulkBatchItems = json.items;
            renderBulkBatchItems(currentBulkBatchItems);
        }
    } catch (e) {
        console.error('Bulk time recalculation error:', e);
    }
}

function renderBulkAccounts() {
    const cont = document.getElementById('bulkAccountsContainer');
    if (!cont) return;

    let html = '';
    // YouTube
    (currentAccounts.youtube || []).forEach(acc => {
        html += `
            <label class="flex items-center space-x-1.5 bg-light-surface border border-light-outline-variant rounded-lg px-2.5 py-1.5 cursor-pointer hover:border-red-500/40">
                <input type="checkbox" class="bulk-acc-checkbox rounded bg-light-surface-variant border-light-outline-variant text-red-500 focus:ring-0" data-platform="youtube" data-id="${escapeHtml(acc.id)}" data-name="${escapeHtml(acc.name)}" checked>
                <svg class="w-3.5 h-3.5 text-red-600 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>
                <span class="text-xs text-light-on-surface">${escapeHtml(acc.name)}</span>
            </label>
        `;
    });
    // Facebook
    (currentAccounts.facebook || []).forEach(acc => {
        html += `
            <label class="flex items-center space-x-1.5 bg-light-surface border border-light-outline-variant rounded-lg px-2.5 py-1.5 cursor-pointer hover:border-blue-500/40">
                <input type="checkbox" class="bulk-acc-checkbox rounded bg-light-surface-variant border-light-outline-variant text-blue-500 focus:ring-0" data-platform="facebook" data-id="${escapeHtml(acc.id)}" data-name="${escapeHtml(acc.name)}" checked>
                <svg class="w-3.5 h-3.5 text-light-primary shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M22.675 0h-21.35c-.732 0-1.325.593-1.325 1.325v21.351c0 .731.593 1.324 1.325 1.324h11.495v-9.294h-3.128v-3.622h3.128v-2.671c0-3.1 1.893-4.788 4.659-4.788 1.325 0 2.463.099 2.795.143v3.24l-1.918.001c-1.504 0-1.795.715-1.795 1.763v2.313h3.587l-.467 3.622h-3.12v9.293h6.116c.73 0 1.323-.593 1.323-1.325v-21.35c0-.732-.593-1.325-1.325-1.325z"/></svg>
                <span class="text-xs text-light-on-surface">${escapeHtml(acc.name)}</span>
            </label>
        `;
    });
    // Instagram
    (currentAccounts.instagram || []).forEach(acc => {
        html += `
            <label class="flex items-center space-x-1.5 bg-light-surface border border-light-outline-variant rounded-lg px-2.5 py-1.5 cursor-pointer hover:border-pink-500/40">
                <input type="checkbox" class="bulk-acc-checkbox rounded bg-light-surface-variant border-light-outline-variant text-pink-500 focus:ring-0" data-platform="instagram" data-id="${escapeHtml(acc.id)}" data-name="${escapeHtml(acc.name)}" checked>
                <svg class="w-3.5 h-3.5 text-pink-600 shrink-0" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948 0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98-1.281-.059-1.69-.073-4.949-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.163 6.162 6.163 6.162-2.759 6.162-6.163c0-3.403-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.79-4-4 0-2.209 1.791-4 4-4s4 1.791 4 4c0 2.21-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44c.795 0 1.439-.645 1.439-1.44s-.644-1.44-1.439-1.44z"/></svg>
                <span class="text-xs text-light-on-surface">${escapeHtml(acc.name)}</span>
            </label>
        `;
    });

    if (!html) {
        cont.innerHTML = '<span class="text-xs text-light-outline font-mono">No accounts connected. Go to Accounts view to connect.</span>';
    } else {
        cont.innerHTML = html;
    }
    if (window.lucide) lucide.createIcons();
}

function handleBulkFiles(files) {
    if (!files || files.length === 0) return;

    const promptCont = document.getElementById('bulkDropPrompt');
    const progCont = document.getElementById('bulkUploadProgressCont');
    const bar = document.getElementById('bulkProgressBar');
    const pct = document.getElementById('bulkProgressPercent');
    const label = document.getElementById('bulkProgressLabel');
    const bulkInput = document.getElementById('bulkVideoInput');

    if (promptCont) promptCont.classList.add('hidden');
    if (progCont) progCont.classList.remove('hidden');

    const formData = new FormData();
    for (let i = 0; i < files.length; i++) {
        formData.append('files', files[i]);
    }
    formData.append('mode', currentBulkMode);
    const intervalHours = parseFloat(document.getElementById('bulkIntervalHours')?.value || '1');
    formData.append('interval_hours', (!isNaN(intervalHours) && intervalHours >= 0.25) ? intervalHours : 1);
    const bulkStartVal = document.getElementById('bulkIntervalStart')?.value || '';
    if (currentBulkMode === 'interval' && bulkStartVal) {
        const parsedStart = new Date(bulkStartVal);
        if (!isNaN(parsedStart.getTime())) {
            formData.append('start_time', parsedStart.toISOString());
        }
    }

    if (label) label.textContent = `Uploading ${files.length} video(s)...`;
    if (bar) bar.style.width = '0%';
    if (pct) pct.textContent = '0%';

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/bulk/upload', true);

    xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
            const p = Math.min(99, Math.round((e.loaded / e.total) * 100));
            if (bar) bar.style.width = `${p}%`;
            if (pct) pct.textContent = `${p}%`;
            if (p >= 99 && label) {
                label.textContent = `Processing ${files.length} video(s) in Cloud Storage...`;
            }
        }
    };

    const resetBulkUi = () => {
        setTimeout(() => {
            if (promptCont) promptCont.classList.remove('hidden');
            if (progCont) progCont.classList.add('hidden');
            if (bar) bar.style.width = '0%';
            if (pct) pct.textContent = '0%';
            if (bulkInput) bulkInput.value = '';
        }, 700);
    };

    xhr.onload = () => {
        let json = {};
        try { json = JSON.parse(xhr.responseText || '{}'); } catch (_) {}

        if (xhr.status >= 200 && xhr.status < 300) {
            if (bar) bar.style.width = '100%';
            if (pct) pct.textContent = '100%';
            currentBulkBatch = json.batch;
            currentBulkBatchItems = json.items;

            const ws = document.getElementById('bulkBatchWorkspace');
            if (ws) ws.classList.remove('hidden');

            renderBulkBatchItems(json.items);
            renderBulkAccounts();
            loadBulkBatches();
        } else if (xhr.status === 401) {
            window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);
            return;
        } else {
            const errDetail = json.detail || (xhr.responseText ? xhr.responseText.slice(0, 140) : '') || `Upload failed (HTTP ${xhr.status})`;
            alert(`Bulk Upload Error: ${errDetail}`);
        }
        resetBulkUi();
    };

    xhr.onerror = () => {
        alert('Bulk Upload Error: Network connection interrupted.');
        resetBulkUi();
    };

    xhr.send(formData);
}

function renderBulkBatchItems(items) {
    const tbody = document.getElementById('bulkTableBody');
    const badge = document.getElementById('bulkItemsCountBadge');
    if (badge) badge.textContent = `${items.length} Videos`;

    if (!tbody) return;
    if (!items || items.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="text-center py-6 text-light-outline font-mono">No items in this batch.</td></tr>';
        return;
    }

    let rowsHtml = '';
    items.forEach((item, idx) => {
        const sizeMb = (item.file_size / (1024 * 1024)).toFixed(1);
        let isoTime = '';
        if (item.scheduled_time) {
            const parsedDt = new Date(item.scheduled_time);
            if (!isNaN(parsedDt.getTime())) {
                const pad = n => String(n).padStart(2, '0');
                isoTime = `${parsedDt.getFullYear()}-${pad(parsedDt.getMonth() + 1)}-${pad(parsedDt.getDate())}T${pad(parsedDt.getHours())}:${pad(parsedDt.getMinutes())}`;
            } else {
                isoTime = String(item.scheduled_time).slice(0, 16);
            }
        }
        const statusClass = item.status === 'SCHEDULED' 
            ? 'bg-emerald-500/10 text-success border-emerald-500/20'
            : (item.status === 'FAILED' ? 'bg-red-500/10 text-red-700 border-red-500/20' : 'bg-light-surface-variant text-light-on-surface-variant border-light-outline-variant');

        rowsHtml += `
            <tr id="bulkRow-${item.id}" class="hover:bg-light-surface-variant/30 transition">
                <td class="py-3 px-3 text-light-on-surface-variant font-mono text-[11px]">${idx + 1}</td>
                <td class="py-3 px-3">
                    <div class="flex items-center space-x-2">
                        <i data-lucide="video" class="w-4 h-4 text-light-primary shrink-0"></i>
                        <div class="truncate max-w-[150px]">
                            <div class="font-medium text-light-on-surface truncate text-xs" title="${escapeHtml(item.file_name)}">${escapeHtml(item.file_name)}</div>
                            <div class="text-[10px] text-light-outline font-mono">${sizeMb} MB</div>
                        </div>
                    </div>
                </td>
                <td class="py-3 px-3">
                    <input type="text" value="${escapeHtml(item.title || '')}" 
                        onchange="updateBulkItemField('${item.id}', 'title', this.value)"
                        class="w-full bg-light-surface border border-light-outline-variant focus:border-light-primary rounded-lg px-2.5 py-1 text-xs text-light-on-surface" 
                        placeholder="Video Title...">
                </td>
                <td class="py-3 px-3">
                    <input type="datetime-local" value="${isoTime}" 
                        onchange="updateBulkItemField('${item.id}', 'scheduled_time', this.value)"
                        class="bg-light-surface border border-light-outline-variant focus:border-light-primary rounded-lg px-2 py-1 text-xs text-light-primary font-mono">
                </td>
                <td class="py-3 px-3">
                    <span class="px-2 py-0.5 rounded-full text-[10px] font-mono border ${statusClass}">${item.status || 'STAGED'}</span>
                </td>
                <td class="py-3 px-3 text-right">
                    <button type="button" onclick="deleteBulkBatchItem('${item.id}')" class="p-1 rounded hover:bg-red-500/10 text-light-outline hover:text-red-600 transition cursor-pointer" title="Delete">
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
    let payloadVal = value;
    if (field === 'scheduled_time' && value) {
        const dt = new Date(value);
        if (!isNaN(dt.getTime())) {
            payloadVal = dt.toISOString();
        }
    }
    try {
        const res = await fetch(`/api/bulk/items/${itemId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ [field]: payloadVal })
        });
        if (!res.ok) throw new Error('Failed to update item');
        const target = (currentBulkBatchItems || []).find(i => i.id === itemId);
        if (target) target[field] = payloadVal;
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
        const json = await safeParseJson(res);
        if (!res.ok) throw new Error(json.detail || 'AI title generation failed');

        // Fetch refreshed batch items
        const bRes = await fetch(`/api/bulk/batches/${currentBulkBatch.id}`);
        const bJson = await safeParseJson(bRes);
        if (!bRes.ok) throw new Error(bJson.detail || 'Failed to reload batch items');
        currentBulkBatchItems = Array.isArray(bJson.items) ? bJson.items : currentBulkBatchItems;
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
            account_id: box.dataset.id,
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
        const json = await safeParseJson(res);
        if (!res.ok) throw new Error(json.detail || 'Scheduling failed');

        const resultObj = json.result || {};
        const scheduled = Number(resultObj.scheduled_count || 0);
        const schedErrors = Array.isArray(resultObj.errors) ? resultObj.errors : [];
        if (scheduled === 0 && schedErrors.length > 0) {
            throw new Error(schedErrors[0]);
        }
        if (schedErrors.length > 0) {
            alert(`Scheduled ${scheduled} video(s), with ${schedErrors.length} error(s):\n- ${schedErrors.slice(0, 3).join('\n- ')}`);
        } else {
            alert(`Success! Scheduled ${scheduled} videos into the publishing queue.`);
        }
        
        // Refresh batch items & past batches
        const bRes = await fetch(`/api/bulk/batches/${currentBulkBatch.id}`);
        const bJson = await safeParseJson(bRes);
        if (bRes.ok && Array.isArray(bJson.items)) {
            currentBulkBatchItems = bJson.items;
            renderBulkBatchItems(currentBulkBatchItems);
        }
        loadBulkBatches();

        // Switch to Queue or Calendar
        if (scheduled > 0) switchView('queue');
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
        const batches = await safeParseJson(res);
        if (!res.ok || !Array.isArray(batches)) {
            throw new Error((batches && batches.detail) || 'Failed to load bulk batches');
        }

        if (!batches || batches.length === 0) {
            listCont.innerHTML = '<div class="text-xs text-light-outline font-mono py-4 text-center">No previous batches found.</div>';
            return;
        }

        let html = '';
        batches.forEach(b => {
            const dateStr = b.created_at ? new Date(b.created_at).toLocaleString() : 'N/A';
            const statusBadge = b.status === 'SCHEDULED'
                ? '<span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-success border border-emerald-500/20">SCHEDULED</span>'
                : '<span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/10 text-light-primary border border-light-primary/20">STAGED</span>';

            html += `
                <div class="flex items-center justify-between p-3.5 bg-light-surface border border-light-outline-variant rounded-xl hover:border-light-outline-variant transition">
                    <div class="space-y-1">
                        <div class="flex items-center space-x-2">
                            <span class="text-xs font-semibold text-light-on-surface">${escapeHtml(b.batch_name || 'Batch ' + b.id.slice(0, 8))}</span>
                            ${statusBadge}
                            <span class="text-[10px] font-mono text-light-on-surface-variant bg-light-surface-variant px-1.5 py-0.5 rounded">${b.total_items} items</span>
                        </div>
                        <div class="text-[10px] text-light-outline font-mono">Created: ${dateStr} • Mode: ${b.mode}</div>
                    </div>
                    <div class="flex items-center space-x-2">
                        <button type="button" onclick="viewBulkBatch('${b.id}')" class="py-1 px-3 rounded-lg bg-light-surface-container-low hover:bg-light-surface-container border border-light-outline-variant text-light-primary text-xs font-medium transition cursor-pointer">
                            Open
                        </button>
                        <button type="button" onclick="removeBulkBatch('${b.id}')" class="p-1.5 rounded-lg text-light-outline hover:text-red-600 hover:bg-red-500/10 transition cursor-pointer" title="Delete Batch">
                            <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                        </button>
                    </div>
                </div>
            `;
        });
        listCont.innerHTML = html;
        if (window.lucide) lucide.createIcons();
    } catch (e) {
        listCont.innerHTML = `<div class="text-xs text-red-600 font-mono py-2">Error: ${escapeHtml(e.message)}</div>`;
    }
}

async function viewBulkBatch(batchId) {
    try {
        const res = await fetch(`/api/bulk/batches/${batchId}`);
        const data = await safeParseJson(res);
        if (!res.ok) throw new Error(data.detail || 'Failed to load batch');
        currentBulkBatch = { id: batchId };
        currentBulkBatchItems = Array.isArray(data.items) ? data.items : [];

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
// MODULE 03: ANALYTICS CONTROLLER
// =============================================================================
let currentAnalyticsDays = 30;

let hasAutoSyncedAnalytics = false;
async function loadAnalytics(days = currentAnalyticsDays) {
    try {
        const res = await fetch(`/api/analytics/summary?days=${days}`);
        const data = await safeParseJson(res);
        if (!res.ok) throw new Error(data.detail || 'Failed to load analytics');

        const ovCheck = data.overview || {};
        const totalConns = (currentAccounts.youtube?.length || 0) + (currentAccounts.facebook?.length || 0) + (currentAccounts.instagram?.length || 0);
        if (!hasAutoSyncedAnalytics && totalConns > 0 && (ovCheck.analyzed_posts || 0) === 0 && (ovCheck.total_views || 0) === 0) {
            hasAutoSyncedAnalytics = true;
            try {
                const syncRes = await fetch('/api/analytics/sync', { method: 'POST' });
                if (syncRes.ok) {
                    return loadAnalytics(days);
                }
            } catch (_) {}
        }

        // Overview KPIs
        const ov = data.overview || {};
        const vEl = document.getElementById('anTotalViews');
        const lEl = document.getElementById('anTotalLikes');
        const cEl = document.getElementById('anTotalComments');
        const aEl = document.getElementById('anTotalAudience');

        if (vEl) vEl.textContent = Number(ov.total_views || 0).toLocaleString();
        if (lEl) lEl.textContent = Number(ov.total_likes || 0).toLocaleString();
        if (cEl) cEl.textContent = Number(ov.total_comments || 0).toLocaleString();
        if (aEl) aEl.textContent = Number(ov.total_audience || 0).toLocaleString();

        // Platform cards breakdown
        const pl = ov.platforms || {};
        // YouTube
        const ytP = pl.youtube || {};
        const ytViews = document.getElementById('anYtViews');
        const ytLikes = document.getElementById('anYtLikes');
        const ytComments = document.getElementById('anYtComments');
        if (ytViews) ytViews.textContent = Number(ytP.views || 0).toLocaleString();
        if (ytLikes) ytLikes.textContent = Number(ytP.likes || 0).toLocaleString();
        if (ytComments) ytComments.textContent = Number(ytP.comments || 0).toLocaleString();

        // Facebook
        const fbP = pl.facebook || {};
        const fbViews = document.getElementById('anFbViews');
        const fbLikes = document.getElementById('anFbLikes');
        const fbComments = document.getElementById('anFbComments');
        if (fbViews) fbViews.textContent = Number(fbP.views || 0).toLocaleString();
        if (fbLikes) fbLikes.textContent = Number(fbP.likes || 0).toLocaleString();
        if (fbComments) fbComments.textContent = Number(fbP.comments || 0).toLocaleString();

        // Instagram
        const igP = pl.instagram || {};
        const igViews = document.getElementById('anIgViews');
        const igLikes = document.getElementById('anIgLikes');
        const igComments = document.getElementById('anIgComments');
        if (igViews) igViews.textContent = Number(igP.views || 0).toLocaleString();
        if (igLikes) igLikes.textContent = Number(igP.likes || 0).toLocaleString();
        if (igComments) igComments.textContent = Number(igP.comments || 0).toLocaleString();

        // Render Top Performing Posts
        const topCont = document.getElementById('anTopPostsCont');
        if (topCont) {
            const topPosts = data.top_posts || [];
            if (topPosts.length === 0) {
                topCont.innerHTML = '<div class="text-xs text-light-outline font-mono py-4 text-center">No post analytics data yet. Click \'Sync Now\'.</div>';
            } else {
                topCont.innerHTML = topPosts.map((p, idx) => `
                    <div class="flex items-center justify-between p-3 bg-light-surface border border-light-outline-variant rounded-xl hover:border-light-outline-variant transition">
                        <div class="flex items-center space-x-3">
                            <span class="w-6 h-6 rounded-lg bg-emerald-500/10 text-success font-mono text-xs flex items-center justify-center font-bold">#${idx + 1}</span>
                            <div class="truncate max-w-[200px]">
                                <div class="text-xs font-semibold text-light-on-surface truncate" title="${escapeHtml(p.title || 'Untitled')}">${escapeHtml(p.title || 'Untitled')}</div>
                                <div class="text-[10px] text-light-outline font-mono">${(p.platform || '').toUpperCase()}</div>
                            </div>
                        </div>
                        <div class="flex items-center space-x-3 text-right">
                            <div>
                                <div class="text-xs font-bold font-mono text-light-on-surface">${Number(p.views || 0).toLocaleString()}</div>
                                <div class="text-[10px] text-success font-mono">views</div>
                            </div>
                            <div>
                                <div class="text-xs font-bold font-mono text-pink-600">${Number(p.likes || 0).toLocaleString()}</div>
                                <div class="text-[10px] text-light-outline font-mono">likes</div>
                            </div>
                        </div>
                    </div>
                `).join('');
            }
        }

        // Render Lowest Performing Posts
        const lowCont = document.getElementById('anLowestPostsCont');
        if (lowCont) {
            const lowPosts = data.lowest_posts || [];
            if (lowPosts.length === 0) {
                lowCont.innerHTML = '<div class="text-xs text-light-outline font-mono py-4 text-center">No underperforming posts detected.</div>';
            } else {
                lowCont.innerHTML = lowPosts.map(p => `
                    <div class="flex items-center justify-between p-3 bg-light-surface border border-light-outline-variant rounded-xl hover:border-light-outline-variant transition">
                        <div class="truncate max-w-[220px]">
                            <div class="text-xs font-semibold text-light-on-surface truncate" title="${escapeHtml(p.title || 'Untitled')}">${escapeHtml(p.title || 'Untitled')}</div>
                            <div class="text-[10px] text-light-outline font-mono">${(p.platform || '').toUpperCase()}</div>
                        </div>
                        <div class="flex items-center space-x-3 text-right">
                            <div>
                                <div class="text-xs font-bold font-mono text-light-on-surface-variant">${Number(p.views || 0).toLocaleString()}</div>
                                <div class="text-[10px] text-light-outline font-mono">views</div>
                            </div>
                        </div>
                    </div>
                `).join('');
            }
        }

        // Render Cross-Platform Comparison Table
        const cpBody = document.getElementById('anCrossPlatformBody');
        if (cpBody) {
            const cpList = data.cross_platform || [];
            if (cpList.length === 0) {
                cpBody.innerHTML = '<tr><td colspan="5" class="py-6 text-center text-light-outline font-mono">No multi-platform posts recorded yet.</td></tr>';
            } else {
                cpBody.innerHTML = cpList.map(item => {
                    const plMap = item.platforms || {};
                    const yt = plMap.youtube || { views: 0, likes: 0 };
                    const fb = plMap.facebook || { views: 0, likes: 0 };
                    const ig = plMap.instagram || { views: 0, likes: 0 };

                    let topPlatform = 'YouTube';
                    let maxViews = yt.views;
                    if (fb.views > maxViews) { topPlatform = 'Facebook'; maxViews = fb.views; }
                    if (ig.views > maxViews) { topPlatform = 'Instagram'; maxViews = ig.views; }

                    return `
                        <tr class="hover:bg-light-surface-variant/30 transition">
                            <td class="py-3 px-3 font-medium text-light-on-surface">${escapeHtml(item.title)}</td>
                            <td class="py-3 px-3 font-mono text-red-700">${Number(yt.views).toLocaleString()}</td>
                            <td class="py-3 px-3 font-mono text-light-primary">${Number(fb.views).toLocaleString()}</td>
                            <td class="py-3 px-3 font-mono text-pink-700">${Number(ig.views).toLocaleString()}</td>
                            <td class="py-3 px-3 text-right">
                                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-success border border-emerald-500/20">${topPlatform} Winner</span>
                            </td>
                        </tr>
                    `;
                }).join('');
            }
        }

        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Analytics error:', e);
    }
}

function filterAnalyticsTimeframe(days) {
    currentAnalyticsDays = days;
    [7, 30, 90, 365].forEach(d => {
        const btn = document.getElementById(`anTimeBtn-${d}`);
        if (!btn) return;
        if (d === days) {
            btn.className = 'an-time-btn py-1 px-2.5 rounded-lg bg-light-primary text-light-on-primary font-semibold cursor-pointer font-mono';
        } else {
            btn.className = 'an-time-btn py-1 px-2.5 rounded-lg text-light-on-surface-variant hover:text-light-on-surface cursor-pointer font-mono';
        }
    });
    loadAnalytics(days);
}

async function syncAnalytics() {
    const btn = document.getElementById('analyticsSyncBtn');
    const icon = document.getElementById('syncIcon');
    const txt = document.getElementById('syncBtnText');

    if (btn) btn.disabled = true;
    if (icon) icon.classList.add('animate-spin');
    if (txt) txt.textContent = 'Syncing...';

    try {
        const res = await fetch('/api/analytics/sync', { method: 'POST' });
        const json = await safeParseJson(res);
        if (!res.ok) throw new Error(json.detail || 'Sync failed');

        await loadAnalytics(currentAnalyticsDays);
        alert(`Analytics synced successfully! Refreshed ${json.result.accounts_synced} account(s).`);
    } catch (e) {
        alert(`Sync Error: ${e.message}`);
    } finally {
        if (btn) btn.disabled = false;
        if (icon) icon.classList.remove('animate-spin');
        if (txt) txt.textContent = 'Sync Now';
    }
}

function exportAnalyticsCsv() {
    window.open('/api/analytics/export?format=csv', '_blank');
}


// =============================================================================
// MODULE 04: MEDIA LIBRARY CONTROLLER
// =============================================================================
let currentMediaFolderId = null;
let currentMediaTypeFilter = 'all';

async function loadMediaFolders() {
    const listCont = document.getElementById('mediaFoldersList');
    if (!listCont) return;

    try {
        const res = await fetch('/api/media/folders');
        const folders = await safeParseJson(res);
        if (!res.ok || !Array.isArray(folders)) {
            throw new Error((folders && folders.detail) || 'Failed to load media folders');
        }

        let html = `
            <button type="button" onclick="selectMediaFolder(null)" id="mediaFolderBtn-all" class="media-folder-pill py-1.5 px-3 rounded-xl text-xs font-semibold ${currentMediaFolderId === null ? 'bg-light-primary text-light-on-primary font-semibold shadow-sm' : 'bg-light-surface border border-light-outline-variant text-light-on-surface-variant hover:text-light-on-surface'} cursor-pointer">
                📁 All Assets
            </button>
        `;

        folders.forEach(f => {
            const isActive = currentMediaFolderId === f.id;
            html += `
                <div class="flex items-center space-x-1 py-1 px-2 rounded-xl text-xs font-medium ${isActive ? 'bg-light-primary text-light-on-primary font-semibold shadow-sm' : 'bg-light-surface border border-light-outline-variant text-light-on-surface-variant hover:text-light-on-surface'} transition">
                    <button type="button" onclick="selectMediaFolder('${f.id}')" class="cursor-pointer">
                        📂 ${escapeHtml(f.name)}
                    </button>
                    <button type="button" onclick="deleteMediaFolder('${f.id}')" class="p-0.5 hover:text-red-600 cursor-pointer" title="Delete Folder">
                        <i data-lucide="x" class="w-3 h-3"></i>
                    </button>
                </div>
            `;
        });

        listCont.innerHTML = html;
        if (window.lucide) lucide.createIcons();
    } catch (e) {
        console.error('Error loading media folders:', e);
    }
}

function selectMediaFolder(folderId) {
    currentMediaFolderId = folderId;
    loadMediaFolders();
    loadMediaAssets();
}

function openNewFolderModal() {
    const modal = document.getElementById('newFolderModal');
    if (modal) modal.classList.remove('hidden');
    const input = document.getElementById('newFolderNameInput');
    if (input) { input.value = ''; input.focus(); }
}

function closeNewFolderModal() {
    const modal = document.getElementById('newFolderModal');
    if (modal) modal.classList.add('hidden');
}

async function submitCreateFolder() {
    const input = document.getElementById('newFolderNameInput');
    const name = (input ? input.value : '').trim();
    if (!name) {
        alert('Please enter a folder name.');
        return;
    }

    try {
        const res = await fetch('/api/media/folders', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: name })
        });
        const json = await safeParseJson(res);
        if (!res.ok) throw new Error(json.detail || 'Folder creation failed');

        closeNewFolderModal();
        loadMediaFolders();
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function deleteMediaFolder(folderId) {
    if (!confirm('Delete this folder? Assets will be kept in All Assets.')) return;
    try {
        const res = await fetch(`/api/media/folders/${folderId}`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Delete failed');
        if (currentMediaFolderId === folderId) currentMediaFolderId = null;
        loadMediaFolders();
        loadMediaAssets();
    } catch (e) {
        alert(`Error: ${e.message}`);
    }
}

async function loadMediaAssets() {
    const grid = document.getElementById('mediaAssetsGrid');
    if (!grid) return;

    try {
        const searchInput = document.getElementById('mediaSearchInput');
        const search = searchInput ? searchInput.value.trim() : '';
        let url = `/api/media/assets?limit=100`;
        if (currentMediaFolderId) url += `&folder_id=${encodeURIComponent(currentMediaFolderId)}`;
        if (currentMediaTypeFilter !== 'all') url += `&file_type=${encodeURIComponent(currentMediaTypeFilter)}`;
        if (search) url += `&search=${encodeURIComponent(search)}`;

        const res = await fetch(url);
        const assets = await safeParseJson(res);
        if (!res.ok || !Array.isArray(assets)) {
            throw new Error((assets && assets.detail) || 'Failed to load media assets');
        }

        if (!assets || assets.length === 0) {
            grid.innerHTML = '<div class="col-span-full py-12 text-center text-light-outline font-mono text-xs">No media assets in this folder. Click \'Upload Media\' to add.</div>';
            return;
        }

        window._mediaAssetsById = {};
        let html = '';
        assets.forEach(a => {
            window._mediaAssetsById[a.id] = a;
            const sizeMb = (a.file_size / (1024 * 1024)).toFixed(1);
            const isVideo = a.file_type === 'video';
            const durationBadge = isVideo && a.duration > 0
                ? `<span class="absolute top-2 right-2 text-[10px] font-mono bg-slate-900/85 text-white px-1.5 py-0.5 rounded backdrop-blur-xs">${Math.floor(a.duration)}s</span>`
                : '';

            html += `
                <div class="bg-light-surface-container-lowest border border-light-outline-variant rounded-2xl overflow-hidden shadow-lg group hover:border-light-primary transition flex flex-col justify-between">
                    <div class="relative bg-light-surface-container-low aspect-video flex items-center justify-center overflow-hidden">
                        ${isVideo 
                            ? `<video src="${escapeHtml(resolveMediaHref(a.relative_url))}" class="w-full h-full object-cover" muted onmouseover="this.play()" onmouseout="this.pause()"></video>
                               <div class="absolute inset-0 flex items-center justify-center pointer-events-none group-hover:opacity-0 transition">
                                   <div class="w-10 h-10 rounded-full bg-slate-900/75 flex items-center justify-center text-white">
                                       <i data-lucide="play" class="w-5 h-5 ml-0.5"></i>
                                   </div>
                               </div>`
                            : `<img src="${escapeHtml(resolveMediaHref(a.relative_url))}" class="w-full h-full object-cover">`
                        }
                        ${durationBadge}
                    </div>

                    <div class="p-3.5 space-y-3">
                        <div>
                            <div class="text-xs font-semibold text-light-on-surface truncate" title="${escapeHtml(a.file_name)}">${escapeHtml(a.file_name)}</div>
                            <div class="text-[10px] text-light-outline font-mono mt-0.5">${sizeMb} MB • ${(a.file_type || 'asset').toUpperCase()}</div>
                        </div>

                        <div class="flex items-center space-x-2 pt-1 border-t border-light-outline-variant">
                            ${isVideo ? `
                                <button type="button" onclick="reuseMediaInCreatePost('${escapeHtml(a.id)}')" class="flex-1 py-1.5 px-2.5 rounded-xl bg-light-surface-container-low hover:bg-light-surface-container border border-light-outline-variant text-light-primary text-xs font-semibold flex items-center justify-center space-x-1 transition cursor-pointer">
                                    <i data-lucide="send" class="w-3.5 h-3.5"></i>
                                    <span>Use in Post</span>
                                </button>
                            ` : `
                                <a href="${escapeHtml(resolveMediaHref(a.relative_url))}" target="_blank" rel="noopener noreferrer" class="flex-1 py-1.5 px-2.5 rounded-xl bg-light-surface-variant hover:bg-light-surface-container border border-light-outline-variant text-light-on-surface-variant text-xs font-semibold flex items-center justify-center space-x-1 transition">
                                    <i data-lucide="external-link" class="w-3.5 h-3.5"></i>
                                    <span>View Image</span>
                                </a>
                            `}
                            <button type="button" onclick="deleteMediaAsset('${a.id}')" class="p-1.5 rounded-xl text-light-outline hover:text-red-600 hover:bg-red-500/10 transition cursor-pointer" title="Delete Asset">
                                <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                            </button>
                        </div>
                    </div>
                </div>
            `;
        });

        grid.innerHTML = html;
        if (window.lucide) lucide.createIcons();
    } catch (e) {
        grid.innerHTML = `<div class="col-span-full py-8 text-center text-red-600 font-mono text-xs">Error: ${escapeHtml(e.message)}</div>`;
    }
}

function filterMediaAssets() {
    loadMediaAssets();
}

function setMediaTypeFilter(type) {
    currentMediaTypeFilter = type;
    ['all', 'video', 'image'].forEach(t => {
        const btn = document.getElementById(`mediaTypeBtn-${t}`);
        if (!btn) return;
        if (t === type) {
            btn.className = 'media-type-btn py-1 px-3 rounded-lg bg-light-surface-variant text-light-on-surface font-medium cursor-pointer';
        } else {
            btn.className = 'media-type-btn py-1 px-3 rounded-lg text-light-on-surface-variant hover:text-light-on-surface cursor-pointer';
        }
    });
    loadMediaAssets();
}

let activeMediaUploadXhr = null;

function cancelMediaUpload() {
    if (activeMediaUploadXhr) {
        activeMediaUploadXhr.abort();
        activeMediaUploadXhr = null;
    }
    const progCard = document.getElementById('mediaUploadProgressCard');
    const inputEl = document.getElementById('mediaUploadInput');
    if (progCard) progCard.classList.add('hidden');
    if (inputEl) inputEl.value = '';
}

function uploadMediaFile(inputEl) {
    if (!inputEl || !inputEl.files || inputEl.files.length === 0) return;
    const file = inputEl.files[0];

    if (activeMediaUploadXhr) {
        activeMediaUploadXhr.abort();
        activeMediaUploadXhr = null;
    }

    const formData = new FormData();
    formData.append('file', file);
    if (currentMediaFolderId) formData.append('folder_id', currentMediaFolderId);

    const progCard = document.getElementById('mediaUploadProgressCard');
    const nameEl = document.getElementById('mediaUploadFileName');
    const pctEl = document.getElementById('mediaUploadPercentText');
    const barEl = document.getElementById('mediaUploadProgressBar');

    if (progCard) progCard.classList.remove('hidden');
    if (nameEl) nameEl.textContent = `Uploading: ${file.name}`;
    if (pctEl) pctEl.textContent = '0%';
    if (barEl) barEl.style.width = '0%';

    const xhr = new XMLHttpRequest();
    activeMediaUploadXhr = xhr;
    xhr.open('POST', '/api/media/upload', true);

    xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
            const pct = Math.min(99, Math.round((e.loaded / e.total) * 100));
            if (pctEl) pctEl.textContent = `${pct}%`;
            if (barEl) barEl.style.width = `${pct}%`;
            if (pct >= 99 && nameEl) {
                nameEl.textContent = `Saving to Cloud Storage: ${file.name}`;
            }
        }
    };

    xhr.onload = () => {
        activeMediaUploadXhr = null;
        let json = {};
        try { json = JSON.parse(xhr.responseText || '{}'); } catch (_) {}

        if (xhr.status >= 200 && xhr.status < 300) {
            if (pctEl) pctEl.textContent = '100%';
            if (barEl) barEl.style.width = '100%';
            setTimeout(() => {
                if (progCard) progCard.classList.add('hidden');
            }, 600);
            inputEl.value = '';
            loadMediaAssets();
            loadMediaQuota();
        } else {
            if (progCard) progCard.classList.add('hidden');
            inputEl.value = '';
            if (xhr.status === 401) {
                window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);
                return;
            }
            const mediaErr = json.detail || (xhr.responseText ? xhr.responseText.slice(0, 140) : '') || `Upload failed (HTTP ${xhr.status})`;
            alert(`Media Upload Error: ${mediaErr}`);
        }
    };

    xhr.onerror = () => {
        activeMediaUploadXhr = null;
        if (progCard) progCard.classList.add('hidden');
        inputEl.value = '';
        alert('Media Upload Error: Network connection interrupted.');
    };

    xhr.onabort = () => {
        activeMediaUploadXhr = null;
        if (progCard) progCard.classList.add('hidden');
        inputEl.value = '';
    };

    xhr.send(formData);
}

async function deleteMediaAsset(assetId) {
    if (!confirm('Delete this media asset?')) return;
    try {
        const res = await fetch(`/api/media/assets/${assetId}`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Delete failed');
        loadMediaAssets();
        loadMediaQuota();
    } catch (e) {
        alert(`Delete failed: ${e.message}`);
    }
}

async function loadMediaQuota() {
    try {
        const res = await fetch('/api/media/quota');
        const q = await safeParseJson(res);
        if (!res.ok) return;

        const qText = document.getElementById('mediaQuotaText');
        const qBar = document.getElementById('mediaQuotaBar');
        const fCount = document.getElementById('mediaTotalFilesCount');
        const vCount = document.getElementById('mediaVideoCount');

        const backendTag = q.storage_backend === 'cloudflare_r2' ? ' • Cloud Storage' : '';
        if (qText) qText.textContent = `${q.used_mb} MB / ${q.quota_gb} GB${backendTag}`;
        if (qBar) qBar.style.width = `${Math.min(100, q.used_percent)}%`;
        if (fCount) fCount.textContent = `${q.total_files} assets`;
        if (vCount) vCount.textContent = `${q.video_count} videos`;

        const sbText = document.getElementById('sidebarQuotaText');
        const sbBar = document.getElementById('sidebarQuotaBar');
        if (sbText) sbText.textContent = `${q.used_mb} MB / ${q.quota_gb} GB`;
        if (sbBar) sbBar.style.width = `${Math.max(4, Math.min(100, q.used_percent))}%`;
    } catch (e) {
        console.error('Error loading media quota:', e);
    }
}

function reuseMediaInCreatePost(assetId) {
    const asset = (window._mediaAssetsById && window._mediaAssetsById[assetId]) || null;
    if (!asset) {
        alert('Media asset could not be loaded. Please refresh Media Library.');
        return;
    }
    if (asset.file_type && asset.file_type !== 'video') {
        alert('Only video files can be used in Create Post (Shorts & Reels).');
        return;
    }

    // 1. Switch view to Create Post
    switchView('create');

    // 2. Populate selectedFile + real preview elements
    selectedFile = {
        name: asset.file_name,
        size: Number(asset.file_size || 0),
        path: asset.file_path,
        relativeUrl: asset.relative_url,
        fromMediaLibrary: true
    };

    const previewUrl = resolveMediaHref(asset.relative_url);
    showCreateVideoPreview(asset.file_name, selectedFile.size, previewUrl);

    // 3. Auto-populate title if empty
    const titleInput = document.getElementById('title');
    const titleCounter = document.getElementById('titleCounter');
    if (titleInput && (!titleInput.value || titleInput.value.trim() === '')) {
        const cleanTitle = (asset.file_name || 'Video').replace(/\.[^/.]+$/, '').replace(/[_-]+/g, ' ').trim();
        titleInput.value = cleanTitle.substring(0, 80);
        if (titleCounter) titleCounter.textContent = `${titleInput.value.length} / 100`;
    }
    updateMockups();
}


// =============================================================================
// MODULE 05: NOTIFICATION SYSTEM CONTROLLER
// =============================================================================
async function pollNotificationsCount() {
    try {
        const res = await fetch('/api/notifications/unread-count');
        const data = await res.json();
        const unread = data.unread || 0;

        const badge = document.getElementById('notifBadge');
        const dCount = document.getElementById('drawerNotifCount');

        if (badge) {
            if (unread > 0) {
                badge.textContent = unread > 99 ? '99+' : unread;
                badge.classList.remove('hidden');
            } else {
                badge.classList.add('hidden');
            }
        }
        if (dCount) dCount.textContent = `${unread} new`;
    } catch (e) {
        // silently catch poll errors
    }
}

function toggleNotificationDrawer() {
    const drawer = document.getElementById('notifDrawer');
    const backdrop = document.getElementById('notifBackdrop');
    if (!drawer || !backdrop) return;

    if (drawer.classList.contains('translate-x-full')) {
        drawer.classList.remove('translate-x-full');
        backdrop.classList.remove('hidden');
        loadNotifications();
        loadNotificationPreferences();
    } else {
        closeNotificationDrawer();
    }
}

function closeNotificationDrawer() {
    const drawer = document.getElementById('notifDrawer');
    const backdrop = document.getElementById('notifBackdrop');
    if (drawer) drawer.classList.add('translate-x-full');
    if (backdrop) backdrop.classList.add('hidden');
}

async function loadNotifications() {
    const cont = document.getElementById('notifItemsContainer');
    if (!cont) return;

    try {
        const res = await fetch('/api/notifications?limit=30');
        const notifs = await res.json();

        if (!notifs || notifs.length === 0) {
            cont.innerHTML = '<div class="text-xs text-light-outline font-mono py-8 text-center">No notifications yet.</div>';
            return;
        }

        let html = '';
        notifs.forEach(n => {
            const isRead = n.is_read === 1;
            const timeStr = n.created_at ? new Date(n.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
            
            let iconHtml = '<i data-lucide="info" class="w-4 h-4 text-light-primary"></i>';
            let borderClass = 'border-light-outline-variant';
            if (n.type === 'SUCCESS') {
                iconHtml = '<i data-lucide="check-circle" class="w-4 h-4 text-success"></i>';
                borderClass = 'border-emerald-500/20';
            } else if (n.type === 'ERROR') {
                iconHtml = '<i data-lucide="alert-triangle" class="w-4 h-4 text-red-600"></i>';
                borderClass = 'border-red-500/20';
            }

            const retryBtn = n.type === 'ERROR' && n.metadata && n.metadata.retryable
                ? `<button type="button" onclick="closeNotificationDrawer(); switchView('history');" class="mt-2 py-1 px-2.5 rounded-lg bg-red-600/10 hover:bg-red-600/20 border border-red-500/30 text-red-700 text-[11px] font-semibold cursor-pointer">
                       Retry in History
                   </button>`
                : '';

            html += `
                <div class="p-3 bg-light-surface border ${borderClass} rounded-xl space-y-1.5 transition ${isRead ? 'opacity-70' : 'bg-light-surface shadow-md'}">
                    <div class="flex items-start justify-between">
                        <div class="flex items-center space-x-2">
                            ${iconHtml}
                            <span class="text-xs font-bold text-light-on-surface">${escapeHtml(n.title)}</span>
                        </div>
                        <div class="flex items-center space-x-1.5">
                            <span class="text-[10px] text-light-outline font-mono">${timeStr}</span>
                            <button type="button" onclick="deleteNotif('${n.id}')" class="text-light-outline hover:text-red-600 cursor-pointer">
                                <i data-lucide="trash-2" class="w-3 h-3"></i>
                            </button>
                        </div>
                    </div>
                    <p class="text-xs text-light-on-surface-variant pl-6">${escapeHtml(n.message || '')}</p>
                    <div class="pl-6">${retryBtn}</div>
                </div>
            `;
        });

        cont.innerHTML = html;
        if (window.lucide) lucide.createIcons();
    } catch (e) {
        cont.innerHTML = `<div class="text-xs text-red-600 font-mono py-2">Error: ${e.message}</div>`;
    }
}

async function markAllNotificationsAsRead() {
    try {
        await fetch('/api/notifications/mark-all-read', { method: 'POST' });
        loadNotifications();
        pollNotificationsCount();
    } catch (e) {
        console.error('Mark read error:', e);
    }
}

async function deleteNotif(notifId) {
    try {
        await fetch(`/api/notifications/${notifId}`, { method: 'DELETE' });
        loadNotifications();
        pollNotificationsCount();
    } catch (e) {
        console.error('Delete notif error:', e);
    }
}

async function loadNotificationPreferences() {
    try {
        const res = await fetch('/api/notifications/preferences');
        const p = await res.json();
        const inApp = document.getElementById('notifPrefInApp');
        const email = document.getElementById('notifPrefEmail');
        if (inApp) inApp.checked = p.in_app === 1;
        if (email) email.checked = p.email_enabled === 1;
    } catch (e) {
        console.error('Load prefs error:', e);
    }
}

async function saveNotificationPreferences() {
    const inApp = document.getElementById('notifPrefInApp')?.checked || true;
    const email = document.getElementById('notifPrefEmail')?.checked || false;
    try {
        await fetch('/api/notifications/preferences', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ in_app: inApp, email_enabled: email })
        });
    } catch (e) {
        console.error('Save prefs error:', e);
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


// =============================================================================
// STITCH TOP NAV DROPDOWN HELPERS (Tools & User Profile)
// =============================================================================
function toggleToolsMenu() {
    const dd = document.getElementById('toolsMenuDropdown');
    if (dd) dd.classList.toggle('hidden');
    closeUserMenu();
}

function closeToolsMenu() {
    const dd = document.getElementById('toolsMenuDropdown');
    if (dd) dd.classList.add('hidden');
}

function toggleUserMenu() {
    const dd = document.getElementById('userMenuDropdown');
    if (dd) dd.classList.toggle('hidden');
    closeToolsMenu();
}

function closeUserMenu() {
    const dd = document.getElementById('userMenuDropdown');
    if (dd) dd.classList.add('hidden');
}

document.addEventListener('click', (e) => {
    const toolsWrap = document.getElementById('toolsMenuWrapper');
    if (toolsWrap && !toolsWrap.contains(e.target)) closeToolsMenu();
    const userWrap = document.getElementById('userMenuWrapper');
    if (userWrap && !userWrap.contains(e.target)) closeUserMenu();
});


function renderPlatformBadgeIcon(plat, cls = 'w-3.5 h-3.5') {
    const p = String(plat || '').toLowerCase();
    if (p === 'facebook') return `<svg class="${cls}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M22.675 0h-21.35c-.732 0-1.325.593-1.325 1.325v21.351c0 .731.593 1.324 1.325 1.324h11.495v-9.294h-3.128v-3.622h3.128v-2.671c0-3.1 1.893-4.788 4.659-4.788 1.325 0 2.463.099 2.795.143v3.24l-1.918.001c-1.504 0-1.795.715-1.795 1.763v2.313h3.587l-.467 3.622h-3.12v9.293h6.116c.73 0 1.323-.593 1.323-1.325v-21.35c0-.732-.593-1.325-1.325-1.325z"/></svg>`;
    if (p === 'instagram') return `<svg class="${cls}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948 0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98-1.281-.059-1.69-.073-4.949-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.163 6.162 6.163 6.162-2.759 6.162-6.163c0-3.403-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.79-4-4 0-2.209 1.791-4 4-4s4 1.791 4 4c0 2.21-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44c.795 0 1.439-.645 1.439-1.44s-.644-1.44-1.439-1.44z"/></svg>`;
    return `<svg class="${cls}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>`;
}
