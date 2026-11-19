document.addEventListener('DOMContentLoaded', () => {
    // DOM Elements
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
    const uploadForm = document.getElementById('uploadForm');
    const publishBtn = document.getElementById('publishBtn');
    const publishBtnText = document.getElementById('publishBtnText');

    // Mode Switcher Elements
    const modePostNow = document.getElementById('modePostNow');
    const modeSchedule = document.getElementById('modeSchedule');
    const scheduleTimeContainer = document.getElementById('scheduleTimeContainer');
    const scheduleTimeInput = document.getElementById('scheduleTime');

    // Multi-Account Destination Container
    const accountTargetsContainer = document.getElementById('accountTargetsContainer');
    const selectAllAccountsBtn = document.getElementById('selectAllAccountsBtn');
    const deselectAllAccountsBtn = document.getElementById('deselectAllAccountsBtn');

    // Modals
    const openAccountsBtn = document.getElementById('openAccountsBtn');
    const closeAccountsBtn = document.getElementById('closeAccountsBtn');
    const accountsModal = document.getElementById('accountsModal');
    const syncMetaBtn = document.getElementById('syncMetaBtn');
    const addYoutubeBtn = document.getElementById('addYoutubeBtn');
    const syncFeedback = document.getElementById('syncFeedback');
    const modalYtList = document.getElementById('modalYtList');
    const modalIgList = document.getElementById('modalIgList');
    const modalFbList = document.getElementById('modalFbList');

    const openSchedulesBtn = document.getElementById('openSchedulesBtn');
    const closeSchedulesBtn = document.getElementById('closeSchedulesBtn');
    const schedulesModal = document.getElementById('schedulesModal');
    const schedulesListContainer = document.getElementById('schedulesListContainer');
    const schedCountBadge = document.getElementById('schedCountBadge');

    // Settings Modal Elements
    const openSettingsBtn = document.getElementById('openSettingsBtn');
    const closeSettingsBtn = document.getElementById('closeSettingsBtn');
    const settingsModal = document.getElementById('settingsModal');
    const settingsToast = document.getElementById('settingsToast');
    const metaUserTokenInput = document.getElementById('metaUserTokenInput');
    const metaTokenHint = document.getElementById('metaTokenHint');
    const metaAppIdInput = document.getElementById('metaAppIdInput');
    const metaAppSecretInput = document.getElementById('metaAppSecretInput');
    const metaTokenBadge = document.getElementById('metaTokenBadge');
    const saveMetaSettingsBtn = document.getElementById('saveMetaSettingsBtn');
    const ytSecretsBadge = document.getElementById('ytSecretsBadge');
    const secretsDropZone = document.getElementById('secretsDropZone');
    const secretsFileInput = document.getElementById('secretsFileInput');
    const prefCreatorHandle = document.getElementById('prefCreatorHandle');
    const prefPublicBaseUrl = document.getElementById('prefPublicBaseUrl');
    const savePreferencesBtn = document.getElementById('savePreferencesBtn');

    // Job Tracker
    const jobTrackerCard = document.getElementById('jobTrackerCard');
    const jobStatusBadge = document.getElementById('jobStatusBadge');
    const progressBar = document.getElementById('progressBar');
    const progressPercent = document.getElementById('progressPercent');
    const progressMessage = document.getElementById('progressMessage');
    const logTerminal = document.getElementById('logTerminal');
    const resultsBox = document.getElementById('resultsBox');
    const resultsLinks = document.getElementById('resultsLinks');

    let selectedFile = null;
    let pollInterval = null;
    let isScheduledMode = false;
    let currentAccounts = { youtube: [], facebook: [], instagram: [] };

    // Set default schedule time to 30 mins in future
    function setDefaultScheduleTime() {
        const now = new Date();
        now.setMinutes(now.getMinutes() + 30);
        const localIso = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        scheduleTimeInput.value = localIso;
        scheduleTimeInput.min = new Date(Date.now() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    }
    setDefaultScheduleTime();

    // Mode Switcher Listeners
    modePostNow.addEventListener('click', () => {
        isScheduledMode = false;
        modePostNow.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 bg-purple-600 text-white shadow';
        modeSchedule.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 text-gray-400 hover:text-white';
        scheduleTimeContainer.classList.add('hidden');
        publishBtnText.textContent = '🚀 Publish Everywhere';
    });

    modeSchedule.addEventListener('click', () => {
        isScheduledMode = true;
        modeSchedule.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 bg-purple-600 text-white shadow';
        modePostNow.className = 'flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition flex items-center justify-center space-x-1.5 text-gray-400 hover:text-white';
        scheduleTimeContainer.classList.remove('hidden');
        publishBtnText.textContent = '⏰ Schedule Across Accounts';
    });

    // Title counter
    titleInput.addEventListener('input', () => {
        titleCounter.textContent = `${titleInput.value.length} / 100`;
    });

    // -------------------------------------------------------------------------
    // FILE DRAG & DROP
    // -------------------------------------------------------------------------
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

        if (!titleInput.value) {
            const rawName = file.name.replace(/\.[^/.]+$/, "").replace(/[_-]/g, " ");
            titleInput.value = rawName.substring(0, 80);
            titleCounter.textContent = `${titleInput.value.length} / 100`;
        }
    }

    removeVideoBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        selectedFile = null;
        videoInput.value = '';
        videoPreview.src = '';
        previewContainer.classList.add('hidden');
        dropPrompt.classList.remove('hidden');
    });

    // -------------------------------------------------------------------------
    // ACCOUNTS LOADING & RENDERING
    // -------------------------------------------------------------------------
    async function loadAccounts() {
        try {
            const res = await fetch('/api/accounts');
            currentAccounts = await res.json();
            renderAccountsChecklist();
            renderAccountsModalLists();
        } catch (e) {
            console.error('Failed to load accounts:', e);
        }
    }

    function renderAccountsChecklist() {
        const ytList = currentAccounts.youtube || [];
        const igList = currentAccounts.instagram || [];
        const fbList = currentAccounts.facebook || [];

        let html = '';

        // YouTube Channels
        if (ytList.length > 0) {
            html += `
                <div>
                    <div class="text-[11px] font-semibold uppercase tracking-wider text-red-400 mb-2 flex items-center">
                        <i data-lucide="youtube" class="w-3 h-3 mr-1"></i> YouTube Channels (${ytList.length})
                    </div>
                    <div class="space-y-1.5">
                        ${ytList.map(a => `
                            <label class="flex items-center justify-between p-2.5 rounded-xl border border-gray-800 hover:border-gray-700 bg-gray-900/60 cursor-pointer transition">
                                <div class="flex items-center space-x-2 text-xs">
                                    <span class="w-2 h-2 rounded-full bg-red-500"></span>
                                    <span class="font-medium text-white">${a.name}</span>
                                </div>
                                <input type="checkbox" name="target_account" data-platform="youtube" data-id="${a.id}" data-name="${a.name}" checked class="account-checkbox w-4 h-4 rounded border-gray-700 text-purple-600 focus:ring-purple-500 bg-gray-800">
                            </label>
                        `).join('')}
                    </div>
                </div>
            `;
        }

        // Instagram Accounts
        if (igList.length > 0) {
            html += `
                <div>
                    <div class="text-[11px] font-semibold uppercase tracking-wider text-pink-400 mb-2 flex items-center">
                        <i data-lucide="instagram" class="w-3 h-3 mr-1"></i> Instagram Accounts (${igList.length})
                    </div>
                    <div class="space-y-1.5">
                        ${igList.map(a => `
                            <label class="flex items-center justify-between p-2.5 rounded-xl border border-gray-800 hover:border-gray-700 bg-gray-900/60 cursor-pointer transition">
                                <div class="flex items-center space-x-2 text-xs">
                                    <span class="w-2 h-2 rounded-full bg-pink-500"></span>
                                    <span class="font-medium text-white">${a.name}</span>
                                </div>
                                <input type="checkbox" name="target_account" data-platform="instagram" data-id="${a.id}" data-name="${a.name}" checked class="account-checkbox w-4 h-4 rounded border-gray-700 text-purple-600 focus:ring-purple-500 bg-gray-800">
                            </label>
                        `).join('')}
                    </div>
                </div>
            `;
        }

        // Facebook Pages
        if (fbList.length > 0) {
            html += `
                <div>
                    <div class="text-[11px] font-semibold uppercase tracking-wider text-blue-400 mb-2 flex items-center">
                        <i data-lucide="facebook" class="w-3 h-3 mr-1"></i> Facebook Pages (${fbList.length})
                    </div>
                    <div class="space-y-1.5">
                        ${fbList.map(a => `
                            <label class="flex items-center justify-between p-2.5 rounded-xl border border-gray-800 hover:border-gray-700 bg-gray-900/60 cursor-pointer transition">
                                <div class="flex items-center space-x-2 text-xs">
                                    <span class="w-2 h-2 rounded-full bg-blue-500"></span>
                                    <span class="font-medium text-white">${a.name}</span>
                                </div>
                                <input type="checkbox" name="target_account" data-platform="facebook" data-id="${a.id}" data-name="${a.name}" checked class="account-checkbox w-4 h-4 rounded border-gray-700 text-purple-600 focus:ring-purple-500 bg-gray-800">
                            </label>
                        `).join('')}
                    </div>
                </div>
            `;
        }

        if (!html) {
            html = `<div class="text-xs text-gray-400 p-4 border border-dashed border-gray-800 rounded-xl text-center">No accounts added yet. Click <strong>Manage Accounts</strong> above to sync!</div>`;
        }

        accountTargetsContainer.innerHTML = html;
        if (window.lucide) lucide.createIcons();
    }

    selectAllAccountsBtn.addEventListener('click', () => {
        document.querySelectorAll('.account-checkbox').forEach(cb => cb.checked = true);
    });

    deselectAllAccountsBtn.addEventListener('click', () => {
        document.querySelectorAll('.account-checkbox').forEach(cb => cb.checked = false);
    });

    // -------------------------------------------------------------------------
    // ACCOUNTS MODAL MANAGEMENT
    // -------------------------------------------------------------------------
    openAccountsBtn.addEventListener('click', () => {
        accountsModal.classList.remove('hidden');
        renderAccountsModalLists();
    });

    closeAccountsBtn.addEventListener('click', () => {
        accountsModal.classList.add('hidden');
    });

    function renderAccountsModalLists() {
        const renderList = (list, platform) => {
            if (!list || list.length === 0) return '<div class="text-gray-500 text-xs italic">No accounts connected</div>';
            return list.map(a => `
                <div class="flex items-center justify-between p-2.5 bg-gray-900 border border-gray-800 rounded-lg">
                    <div>
                        <div class="font-medium text-white">${a.name}</div>
                        <div class="text-[10px] text-gray-500 font-mono">ID: ${a.id}</div>
                    </div>
                    <button type="button" onclick="deleteAccount('${platform}', '${a.id}')" class="text-gray-500 hover:text-red-400 text-xs p-1">
                        <i data-lucide="trash" class="w-3.5 h-3.5"></i>
                    </button>
                </div>
            `).join('');
        };

        modalYtList.innerHTML = renderList(currentAccounts.youtube, 'youtube');
        modalIgList.innerHTML = renderList(currentAccounts.instagram, 'instagram');
        modalFbList.innerHTML = renderList(currentAccounts.facebook, 'facebook');
        if (window.lucide) lucide.createIcons();
    }

    window.deleteAccount = async (platform, accountId) => {
        if (!confirm(`Delete this account from OmniPost?`)) return;
        try {
            await fetch(`/api/accounts/${platform}/${accountId}`, { method: 'DELETE' });
            await loadAccounts();
        } catch (e) {
            alert('Failed to delete account');
        }
    };

    syncMetaBtn.addEventListener('click', async () => {
        syncMetaBtn.disabled = true;
        syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-blue-900/30 text-blue-300 border border-blue-800';
        syncFeedback.textContent = 'Syncing Facebook Pages and linked Instagram accounts...';
        syncFeedback.classList.remove('hidden');

        try {
            const res = await fetch('/api/accounts/sync-meta', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}) });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Sync failed');

            syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-emerald-900/30 text-emerald-300 border border-emerald-800';
            syncFeedback.textContent = `✓ Success! Synced ${data.synced_facebook_pages} Facebook Pages and ${data.synced_instagram_accounts} Instagram accounts.`;
            await loadAccounts();
        } catch (e) {
            syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-red-900/30 text-red-300 border border-red-800';
            syncFeedback.textContent = `❌ Error: ${e.message}`;
        } finally {
            syncMetaBtn.disabled = false;
        }
    });

    const manualPageIdInput = document.getElementById('manualPageIdInput');
    const manualPageIdBtn = document.getElementById('manualPageIdBtn');

    if (manualPageIdBtn) {
        manualPageIdBtn.addEventListener('click', async () => {
            const pageId = manualPageIdInput.value.trim();
            if (!pageId) {
                alert('Please enter a Facebook Page ID');
                return;
            }

            manualPageIdBtn.disabled = true;
            manualPageIdBtn.innerHTML = 'Adding...';
            syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-blue-900/30 text-blue-300 border border-blue-800';
            syncFeedback.textContent = `Connecting Facebook Page ID: ${pageId}...`;
            syncFeedback.classList.remove('hidden');

            try {
                const res = await fetch('/api/accounts/add-facebook-page', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ page_id: pageId })
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || 'Failed to add page');

                syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-emerald-900/30 text-emerald-300 border border-emerald-800';
                syncFeedback.textContent = `✓ Successfully added Facebook Page: "${data.page.name}"!`;
                manualPageIdInput.value = '';
                await loadAccounts();
            } catch (e) {
                syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-red-900/30 text-red-300 border border-red-800';
                syncFeedback.textContent = `❌ Error: ${e.message}`;
            } finally {
                manualPageIdBtn.disabled = false;
                manualPageIdBtn.innerHTML = '<i data-lucide="plus" class="w-3.5 h-3.5 mr-1"></i><span>Add Page</span>';
                if (window.lucide) lucide.createIcons();
            }
        });
    }

    addYoutubeBtn.addEventListener('click', async () => {
        const label = prompt('Enter a label for this YouTube Channel (e.g. "@dot.deepax" or "Gaming Clips"):');
        if (!label) return;

        addYoutubeBtn.disabled = true;
        syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-red-900/30 text-red-300 border border-red-800';
        syncFeedback.textContent = 'Please check your browser popup window to authorize your YouTube channel...';
        syncFeedback.classList.remove('hidden');

        try {
            const res = await fetch('/api/accounts/auth-youtube', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ label })
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Authorization failed');

            syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-emerald-900/30 text-emerald-300 border border-emerald-800';
            syncFeedback.textContent = `✓ YouTube Channel Authorized: ${data.account.name}`;
            await loadAccounts();
        } catch (e) {
            syncFeedback.className = 'text-xs p-3 rounded-lg font-mono bg-red-900/30 text-red-300 border border-red-800';
            syncFeedback.textContent = `❌ ${e.message}`;
        } finally {
            addYoutubeBtn.disabled = false;
        }
    });

    // -------------------------------------------------------------------------
    // SCHEDULES MODAL MANAGEMENT
    // -------------------------------------------------------------------------
    openSchedulesBtn.addEventListener('click', async () => {
        schedulesModal.classList.remove('hidden');
        await loadSchedules();
    });

    closeSchedulesBtn.addEventListener('click', () => {
        schedulesModal.classList.add('hidden');
    });

    async function loadSchedules() {
        try {
            const res = await fetch('/api/schedules');
            const jobs = await res.json();
            schedCountBadge.textContent = jobs.filter(j => j.status === 'PENDING').length;

            if (jobs.length === 0) {
                schedulesListContainer.innerHTML = '<div class="text-xs text-gray-500 py-6 text-center font-mono">No scheduled posts currently in queue.</div>';
                return;
            }

            schedulesListContainer.innerHTML = jobs.map(j => {
                const targetBadges = (j.targets || []).map(t => `
                    <span class="inline-block bg-gray-800 text-gray-300 text-[10px] px-2 py-0.5 rounded border border-gray-700">${t.name || t.platform}</span>
                `).join(' ');

                const isPending = j.status === 'PENDING';
                const statusColor = isPending ? 'text-amber-400 bg-amber-500/20' : (j.status === 'COMPLETED' ? 'text-emerald-400 bg-emerald-500/20' : 'text-red-400 bg-red-500/20');

                return `
                    <div class="p-3.5 rounded-xl bg-gray-900 border border-gray-800 flex items-center justify-between space-x-4">
                        <div class="space-y-1 max-w-[480px]">
                            <div class="text-xs font-semibold text-white truncate">${j.title}</div>
                            <div class="text-[11px] text-gray-400 font-mono flex items-center space-x-2">
                                <span>⏰ ${new Date(j.scheduled_time).toLocaleString()}</span>
                                <span class="px-2 py-0.5 rounded text-[10px] ${statusColor}">${j.status}</span>
                            </div>
                            <div class="flex flex-wrap gap-1 mt-1">${targetBadges}</div>
                        </div>
                        ${isPending ? `
                            <button type="button" onclick="cancelSchedule('${j.id}')" class="text-xs text-red-400 hover:text-red-300 border border-red-500/30 px-3 py-1.5 rounded-lg transition">
                                Cancel
                            </button>
                        ` : ''}
                    </div>
                `;
            }).join('');
        } catch (e) {
            console.error('Failed to load schedules:', e);
        }
    }

    window.cancelSchedule = async (scheduleId) => {
        if (!confirm('Cancel this scheduled post?')) return;
        try {
            await fetch(`/api/schedules/${scheduleId}`, { method: 'DELETE' });
            await loadSchedules();
        } catch (e) {
            alert('Failed to cancel schedule');
        }
    };

    // -------------------------------------------------------------------------
    // FORM SUBMISSION (PUBLISH NOW vs SCHEDULE)
    // -------------------------------------------------------------------------
    uploadForm.addEventListener('submit', async (e) => {
        e.preventDefault();

        if (!selectedFile) {
            alert('Please select or drop a video file first.');
            return;
        }

        // Collect checked targets
        const selectedTargets = [];
        document.querySelectorAll('.account-checkbox:checked').forEach(cb => {
            selectedTargets.push({
                platform: cb.dataset.platform,
                account_id: cb.dataset.id,
                name: cb.dataset.name
            });
        });

        if (selectedTargets.length === 0) {
            alert('Please select at least one destination account.');
            return;
        }

        const formData = new FormData();
        formData.append('video', selectedFile);
        formData.append('title', titleInput.value.trim());
        formData.append('caption', document.getElementById('caption').value.trim());
        formData.append('tags', document.getElementById('tags').value.trim());
        formData.append('privacy', document.getElementById('privacy').value);
        formData.append('targets', JSON.stringify(selectedTargets));
        formData.append('is_scheduled', isScheduledMode ? 'true' : 'false');

        if (isScheduledMode) {
            const timeVal = scheduleTimeInput.value;
            if (!timeVal) {
                alert('Please select a scheduled date and time.');
                return;
            }
            formData.append('schedule_time', new Date(timeVal).toISOString());
        }

        // Disable button & animate
        publishBtn.disabled = true;
        publishBtn.classList.add('opacity-50', 'cursor-not-allowed');

        if (isScheduledMode) {
            publishBtnText.textContent = 'Scheduling Post...';
            try {
                const res = await fetch('/api/publish', { method: 'POST', body: formData });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || 'Scheduling failed');

                alert(`🎉 ${data.message}`);
                await loadSchedules();
                uploadForm.reset();
                removeVideoBtn.click();
            } catch (err) {
                alert(`Error scheduling post: ${err.message}`);
            } finally {
                publishBtn.disabled = false;
                publishBtn.classList.remove('opacity-50', 'cursor-not-allowed');
                publishBtnText.textContent = '⏰ Schedule Across Accounts';
            }
            return;
        }

        // Immediate Publish UI
        publishBtnText.textContent = 'Publishing to All Accounts...';
        jobTrackerCard.classList.remove('hidden');
        progressBar.style.width = '5%';
        progressBar.classList.add('shimmer-active');
        progressPercent.textContent = '5%';
        progressMessage.textContent = 'Uploading media to local server...';
        logTerminal.innerHTML = `<div class="text-purple-400">> Dispatching to ${selectedTargets.length} target accounts...</div>`;
        resultsBox.classList.add('hidden');
        resultsLinks.innerHTML = '';
        jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-blue-500/20 text-blue-400 border border-blue-500/30';
        jobStatusBadge.textContent = 'Running';

        jobTrackerCard.scrollIntoView({ behavior: 'smooth' });

        try {
            const response = await fetch('/api/publish', { method: 'POST', body: formData });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'Upload failed');

            startJobPolling(data.job_id);
        } catch (error) {
            publishBtn.disabled = false;
            publishBtn.classList.remove('opacity-50', 'cursor-not-allowed');
            publishBtnText.textContent = '🚀 Publish Everywhere';
            progressBar.classList.remove('shimmer-active');
            jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-red-500/20 text-red-400 border border-red-500/30';
            jobStatusBadge.textContent = 'Error';
            logTerminal.innerHTML += `<div class="text-red-400">> Failed: ${error.message}</div>`;
        }
    });

    function escapeHtml(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function startJobPolling(jobId) {
        if (pollInterval) clearInterval(pollInterval);

        pollInterval = setInterval(async () => {
            try {
                const res = await fetch(`/api/jobs/${jobId}`);
                if (!res.ok) return;

                const job = await res.json();
                const progress = Math.max(5, Math.min(100, job.progress || 0));
                progressBar.style.width = `${progress}%`;
                progressPercent.textContent = `${Math.round(progress)}%`;

                if (job.logs && job.logs.length > 0) {
                    logTerminal.innerHTML = job.logs.map(line => {
                        const safeLine = escapeHtml(line);
                        if (line.includes('❌') || line.includes('Failed') || line.includes('Error')) {
                            return `<div class="text-red-400">${safeLine}</div>`;
                        } else if (line.includes('✅') || line.includes('Complete') || line.includes('Success')) {
                            return `<div class="text-emerald-400 font-semibold">${safeLine}</div>`;
                        } else if (line.includes('⚠️')) {
                            return `<div class="text-amber-400">${safeLine}</div>`;
                        }
                        return `<div>${safeLine}</div>`;
                    }).join('');
                    logTerminal.scrollTop = logTerminal.scrollHeight;
                }

                if (['SUCCESS', 'PARTIAL_SUCCESS', 'FAILED'].includes(job.status)) {
                    clearInterval(pollInterval);
                    progressBar.classList.remove('shimmer-active');

                    publishBtn.disabled = false;
                    publishBtn.classList.remove('opacity-50', 'cursor-not-allowed');
                    publishBtnText.textContent = '🚀 Publish Everywhere';

                    if (job.status === 'SUCCESS') {
                        jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
                        jobStatusBadge.textContent = 'Completed';
                        progressMessage.textContent = 'Finished! Published to all target accounts.';
                    } else if (job.status === 'PARTIAL_SUCCESS') {
                        jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-400 border border-amber-500/30';
                        jobStatusBadge.textContent = 'Partial Success';
                        progressMessage.textContent = 'Finished with some platform warnings.';
                    } else {
                        jobStatusBadge.className = 'text-xs font-mono px-2.5 py-0.5 rounded-full bg-red-500/20 text-red-400 border border-red-500/30';
                        jobStatusBadge.textContent = 'Failed';
                        progressMessage.textContent = 'Pipeline execution failed.';
                    }

                    if (job.results && Object.keys(job.results).length > 0) {
                        resultsBox.classList.remove('hidden');
                        resultsLinks.innerHTML = Object.entries(job.results).map(([key, data]) => {
                            const accName = data.account_name || key;
                            const url = data.url;
                            return `
                                <div class="flex items-center justify-between p-2 rounded bg-black/40 border border-gray-800">
                                    <span class="text-purple-400 font-semibold">${accName}:</span>
                                    <a href="${url}" target="_blank" rel="noopener noreferrer" class="text-indigo-400 underline hover:text-indigo-300 truncate max-w-[320px]">
                                        ${url}
                                    </a>
                                </div>
                            `;
                        }).join('');
                    }
                }
            } catch (err) {
                console.error('Polling error:', err);
            }
        }, 1200);
    }

    // -------------------------------------------------------------------------
    // SETTINGS MODAL MANAGEMENT
    // -------------------------------------------------------------------------
    async function loadSettings() {
        try {
            const res = await fetch('/api/settings');
            const data = await res.json();
            metaAppIdInput.value = data.meta_app_id || '';
            if (metaAppSecretInput) metaAppSecretInput.value = data.meta_app_secret || '';
            prefCreatorHandle.value = data.creator_handle || '';
            prefPublicBaseUrl.value = data.public_base_url || '';

            if (data.has_meta_token) {
                metaTokenBadge.className = 'text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
                metaTokenBadge.textContent = 'Active';
                metaTokenHint.textContent = `Current: ${data.meta_token_masked}`;
            } else {
                metaTokenBadge.className = 'text-[10px] font-mono px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-400 border border-amber-500/30';
                metaTokenBadge.textContent = 'Missing Token';
                metaTokenHint.textContent = 'No token set yet. Paste your token above.';
            }

            if (data.has_youtube_secrets) {
                ytSecretsBadge.className = 'text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
                ytSecretsBadge.textContent = 'Configured';
            } else {
                ytSecretsBadge.className = 'text-[10px] font-mono px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-400 border border-amber-500/30';
                ytSecretsBadge.textContent = 'Missing client_secrets.json';
            }
        } catch (e) {
            console.error('Failed to load settings:', e);
        }
    }

    window.openSettingsModal = function() {
        const modal = document.getElementById('settingsModal');
        if (modal) {
            modal.classList.remove('hidden');
            loadSettings();
            if (window.lucide) lucide.createIcons();
        }
    };

    window.closeSettingsModal = function() {
        const modal = document.getElementById('settingsModal');
        if (modal) modal.classList.add('hidden');
    };

    window.openAccountsModal = function() {
        const modal = document.getElementById('accountsModal');
        if (modal) {
            modal.classList.remove('hidden');
            renderAccountsModalLists();
            if (window.lucide) lucide.createIcons();
        }
    };

    window.closeAccountsModal = function() {
        const modal = document.getElementById('accountsModal');
        if (modal) modal.classList.add('hidden');
    };

    window.openSchedulesModal = function() {
        const modal = document.getElementById('schedulesModal');
        if (modal) {
            modal.classList.remove('hidden');
            loadSchedules();
            if (window.lucide) lucide.createIcons();
        }
    };

    window.closeSchedulesModal = function() {
        const modal = document.getElementById('schedulesModal');
        if (modal) modal.classList.add('hidden');
    };

    if (openSettingsBtn) openSettingsBtn.addEventListener('click', window.openSettingsModal);
    if (closeSettingsBtn) closeSettingsBtn.addEventListener('click', window.closeSettingsModal);
    if (openAccountsBtn) openAccountsBtn.addEventListener('click', window.openAccountsModal);
    if (closeAccountsBtn) closeAccountsBtn.addEventListener('click', window.closeAccountsModal);
    if (openSchedulesBtn) openSchedulesBtn.addEventListener('click', window.openSchedulesModal);
    if (closeSchedulesBtn) closeSchedulesBtn.addEventListener('click', window.closeSchedulesModal);

    function showSettingsToast(msg, isError = false) {
        settingsToast.classList.remove('hidden');
        settingsToast.className = `text-xs p-3 rounded-xl font-mono ${isError ? 'bg-red-900/40 text-red-300 border border-red-800' : 'bg-emerald-900/40 text-emerald-300 border border-emerald-800'}`;
        settingsToast.textContent = msg;
        setTimeout(() => settingsToast.classList.add('hidden'), 5000);
    }

    saveMetaSettingsBtn.addEventListener('click', async () => {
        const tokenVal = metaUserTokenInput.value.trim();
        const appIdVal = metaAppIdInput.value.trim();
        const appSecretVal = metaAppSecretInput ? metaAppSecretInput.value.trim() : '';

        const payload = { META_APP_ID: appIdVal };
        if (appSecretVal) {
            payload.META_APP_SECRET = appSecretVal;
        }
        if (tokenVal) {
            payload.META_USER_ACCESS_TOKEN = tokenVal;
        }

        saveMetaSettingsBtn.disabled = true;
        saveMetaSettingsBtn.innerHTML = 'Saving...';

        try {
            const res = await fetch('/api/settings', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Failed to save settings');

            let msg = '✓ Meta settings saved successfully!';
            if (data.sync_result && data.sync_result.success) {
                msg += ` Synced ${data.sync_result.synced_facebook_pages} Facebook Pages!`;
                await loadAccounts();
            } else if (data.sync_result && data.sync_result.error) {
                msg += ` (Sync warning: ${data.sync_result.error})`;
            }

            showSettingsToast(msg);
            metaUserTokenInput.value = '';
            await loadSettings();
        } catch (err) {
            showSettingsToast(`❌ Error: ${err.message}`, true);
        } finally {
            saveMetaSettingsBtn.disabled = false;
            saveMetaSettingsBtn.innerHTML = '<i data-lucide="save" class="w-3.5 h-3.5 mr-1.5"></i><span>Save & Sync Pages</span>';
            if (window.lucide) lucide.createIcons();
        }
    });

    // Upload client_secrets.json directly from UI
    secretsDropZone.addEventListener('click', () => secretsFileInput.click());

    ['dragenter', 'dragover'].forEach(name => {
        secretsDropZone.addEventListener(name, (e) => {
            e.preventDefault();
            secretsDropZone.classList.add('border-red-500', 'bg-red-950/20');
        });
    });

    ['dragleave', 'drop'].forEach(name => {
        secretsDropZone.addEventListener(name, (e) => {
            e.preventDefault();
            secretsDropZone.classList.remove('border-red-500', 'bg-red-950/20');
        });
    });

    secretsDropZone.addEventListener('drop', (e) => {
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
            uploadClientSecretsFile(e.dataTransfer.files[0]);
        }
    });

    secretsFileInput.addEventListener('change', () => {
        if (secretsFileInput.files && secretsFileInput.files.length > 0) {
            uploadClientSecretsFile(secretsFileInput.files[0]);
        }
    });

    async function uploadClientSecretsFile(file) {
        if (!file.name.endsWith('.json')) {
            showSettingsToast('❌ Please upload a valid .json file.', true);
            return;
        }

        const formData = new FormData();
        formData.append('file', file);

        try {
            const res = await fetch('/api/settings/upload-client-secrets', {
                method: 'POST',
                body: formData
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Upload failed');

            showSettingsToast('✓ client_secrets.json uploaded and configured successfully!');
            await loadSettings();
        } catch (err) {
            showSettingsToast(`❌ Upload failed: ${err.message}`, true);
        }
    }

    savePreferencesBtn.addEventListener('click', async () => {
        const payload = {
            CREATOR_HANDLE: prefCreatorHandle.value.trim(),
            PUBLIC_BASE_URL: prefPublicBaseUrl.value.trim()
        };

        try {
            const res = await fetch('/api/settings', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            if (!res.ok) throw new Error('Failed to save preferences');
            showSettingsToast('✓ Preferences saved!');
            await loadSettings();
        } catch (err) {
            showSettingsToast(`❌ Error: ${err.message}`, true);
        }
    });

    // Initial Load
    loadAccounts();
});
