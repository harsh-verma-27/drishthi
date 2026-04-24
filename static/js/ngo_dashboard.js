// Maintain Google Maps objects outside Alpine reactive state.
const _maps = { map: null, heatmap: null, hexMarker: null, hexCircle: null, builderMap: null, builderPin: null, builderCircle: null };

document.addEventListener('alpine:init', () => {
    Alpine.data('commandCenter', () => ({

        // === Tab State ===
        currentTab: 'view',
        surveys: [],
        activeSurvey: null,
        activeSurveySchema: [],

        // === Analytics State ===
        isLoading: false,
        reportText: '',
        cachedAt: null,

        // === Map State (reactive flags only — actual objects are in _maps) ===
        heatmapActive: false,
        selectedHex: null,

        // === Urgent Needs State ===
        urgentPanelOpen: true,
        allAnomalies: [],
        showCompleted: false,
        filterHex: '',
        filterTag: '',
        sortOrder: 'newest',
        expandedHex: {},

        // === Dispatch Modal State ===
        dispatchModal: {
            open: false,
            hexId: null,
            radius: 1000,
            loading: false,
            pendingTags: [],    // Pending GridAnomaly rows.
            selectedTags: [],   // Tags selected for dispatch.
            message: ''         // Optional dispatch instructions.
        },

        // === Finish Survey State ===
        isFinishing: false,
        finishResult: null,

        // === Profile ===
        ngoName: '',


        // === Toast Notification ===
        toast: { show: false, message: '', type: 'success' },
        _toastTimer: null,

        // === Builder State ===
        builder: { title: '', objective: '', schema: [], target_lat: null, target_lng: null, allowed_radius_meters: 2000 },
        isPublishing: false,
        publishResult: null,
        publishCooldown: 0,       // Cooldown period for publish requests.
        _publishCooldownTimer: null,
        isDeploying: false,
        deployResult: null,
        builderIsEditing: false,
        builderIsAdding: false,
        builderEditingIndex: null,
        builderInsertPosition: null,
        builderActiveQ: {},
        builderShowConditionPrompt: false,
        builderShowTriggerPrompt: false,
        builderPossibleParent: null,
        builderTriggerOptions: [],


        async init() {
            await Promise.all([this.fetchSurveys(), this.fetchAnomalies(), this.fetchProfile()]);
            this.initMapWhenReady();
            this.$watch('currentTab', (val) => {
                if (val === 'create') this.$nextTick(() => this.initBuilderMap());
            });
        },

        initMapWhenReady() {
            if (typeof google !== 'undefined' && google.maps) {
                this.initMap();
            } else {
                setTimeout(() => this.initMapWhenReady(), 300);
            }
        },

        initMap() {
            _maps.map = new google.maps.Map(document.getElementById('map'), {
                center: new google.maps.LatLng(20.5937, 78.9629),
                zoom: 5,
                mapTypeId: 'roadmap',
                disableDefaultUI: true,
                zoomControl: true,
                styles: [
                    { elementType: 'geometry', stylers: [{ color: '#242f3e' }] },
                    { elementType: 'labels.text.stroke', stylers: [{ color: '#242f3e' }] },
                    { elementType: 'labels.text.fill', stylers: [{ color: '#746855' }] },
                    { featureType: 'administrative.locality', elementType: 'labels.text.fill', stylers: [{ color: '#d59563' }] },
                    { featureType: 'road', elementType: 'geometry', stylers: [{ color: '#38414e' }] },
                    { featureType: 'road', elementType: 'geometry.stroke', stylers: [{ color: '#212a37' }] },
                    { featureType: 'road.highway', elementType: 'geometry', stylers: [{ color: '#746855' }] },
                    { featureType: 'water', elementType: 'geometry', stylers: [{ color: '#17263c' }] },
                    { featureType: 'water', elementType: 'labels.text.fill', stylers: [{ color: '#515c6d' }] },
                ]
            });
        },


        async fetchProfile() {
            try {
                const res = await fetch('/api/me');
                if (res.ok) { const d = await res.json(); this.ngoName = d.name || ''; }
            } catch (e) { console.error('fetchProfile', e); }
        },

        async fetchSurveys() {
            try {
                const res = await fetch('/api/surveys');
                this.surveys = await res.json();
            } catch (e) { console.error('Failed to fetch surveys', e); }
        },

        async selectSurvey(s) {
            // Deselect active survey on secondary click.
            if (this.activeSurvey && this.activeSurvey.id === s.id) {
                this.activeSurvey = null;
                this.activeSurveySchema = [];
                this.reportText = '';
                this.cachedAt = null;
                this.selectedHex = null;
                if (_maps.hexMarker) { _maps.hexMarker.setMap(null); _maps.hexMarker = null; }
                if (_maps.hexCircle) { _maps.hexCircle.setMap(null); _maps.hexCircle = null; }
                if (_maps.heatmap)   { _maps.heatmap.setMap(null);   _maps.heatmap = null; this.heatmapActive = false; }
                return;
            }

            this.reportText = '';
            this.cachedAt = null;
            this.activeSurvey = s;
            this.activeSurveySchema = [];

            // Reset spatial overlays.
            this.selectedHex = null;
            if (_maps.hexMarker) { _maps.hexMarker.setMap(null); _maps.hexMarker = null; }
            if (_maps.hexCircle) { _maps.hexCircle.setMap(null); _maps.hexCircle = null; }
            if (_maps.heatmap)   { _maps.heatmap.setMap(null);   _maps.heatmap = null; this.heatmapActive = false; }

            if (s.status === 'pending') {
                try {
                    const res = await fetch(`/api/surveys/${s.id}`);
                    const full = await res.json();
                    this.activeSurveySchema = full.schema || [];
                } catch (e) { console.error(e); }
            } else if (s.status === 'finished') {
                // Display spatial analysis if completed.
                if (s.last_analysis_text) {
                    this.reportText = s.last_analysis_text;
                    this.loadHeatmap(s.id);
                }
            }
            // Suppress spatial metrics during active collection.
        },


        async generateReport() {
            if (this.isLoading || !this.activeSurvey) return;
            this.isLoading = true;
            this.reportText = '';
            try {
                const res = await fetch(`/api/surveys/${this.activeSurvey.id}/analyze`, { method: 'POST' });
                const data = await res.json();

                if (res.status === 503) {
                    // Surface AI error safely while preserving spatial data.
                    this.reportText = '### Gemini Unavailable\nThe AI model is temporarily overloaded. Spatial analysis has been saved.\n\n**Click Analyze to retry the report generation.**';
                    this.cachedAt = null;
                    // Execute localized refresh routine.
                    await this.fetchAnomalies();
                    return;
                }

                if (!res.ok) {
                    this.reportText = `### Error\n${data.error || 'Analysis failed.'}`;
                    this.cachedAt = null;
                    return;
                }

                this.cachedAt = (data.message && data.message.includes('Cached'))
                    ? new Date().toLocaleTimeString()
                    : null;
                this.reportText = data.ai_sitrep || data.message || 'No report available.';
                // Refresh anomalies + load heatmap now that analysis is complete
                await Promise.all([this.fetchAnomalies(), this.loadHeatmap(this.activeSurvey.id)]);
            } catch (e) {
                this.reportText = '### Error\nFailed to connect to analysis engine.';
                this.cachedAt = null;
                console.error(e);
            } finally {
                this.isLoading = false;
            }
        },

        renderMarkdown(text) {
            return marked.parse(text);
        },

        // ─────────────────────────────────────────
        // Map / Heatmap
        // ─────────────────────────────────────────
        async loadHeatmap(surveyId) {
            try {
                if (!_maps.map) return;
                const res = await fetch(`/api/surveys/${surveyId}/map-data`);
                if (!res.ok) return;
                const points = await res.json();
                const heatMapData = points.map(p => new google.maps.LatLng(p.lat, p.lng));

                if (_maps.heatmap) _maps.heatmap.setMap(null);

                _maps.heatmap = new google.maps.visualization.HeatmapLayer({
                    data: heatMapData,
                    map: _maps.map,
                    radius: 30,
                    opacity: 0.9
                });
                _maps.heatmap.set('gradient', [
                    'rgba(0, 255, 255, 0)', 'rgba(0, 255, 255, 1)', 'rgba(0, 191, 255, 1)',
                    'rgba(0, 127, 255, 1)', 'rgba(0, 63, 255, 1)', 'rgba(0, 0, 255, 1)',
                    'rgba(0, 0, 223, 1)', 'rgba(0, 0, 191, 1)', 'rgba(0, 0, 159, 1)',
                    'rgba(0, 0, 127, 1)', 'rgba(63, 0, 91, 1)', 'rgba(127, 0, 63, 1)',
                    'rgba(191, 0, 31, 1)', 'rgba(255, 0, 0, 1)'
                ]);
                this.heatmapActive = true;

                if (points.length > 0) {
                    const bounds = new google.maps.LatLngBounds();
                    points.forEach(p => bounds.extend(new google.maps.LatLng(p.lat, p.lng)));
                    _maps.map.fitBounds(bounds);
                }
            } catch (err) { console.error('Heatmap failed', err); }
        },

        toggleHex(hexId, lat, lng) {
            if (this.selectedHex === hexId) {
                // Same hex clicked again — unselect and remove markers
                this.selectedHex = null;
                if (_maps.hexMarker) { _maps.hexMarker.setMap(null); _maps.hexMarker = null; }
                if (_maps.hexCircle) { _maps.hexCircle.setMap(null); _maps.hexCircle = null; }
            } else {
                this.focusHex(hexId, lat, lng);
            }
        },

        focusHex(hexId, lat, lng) {
            if (!_maps.map) return;

            // Clear any existing marker before placing a new one
            if (_maps.hexMarker) { _maps.hexMarker.setMap(null); _maps.hexMarker = null; }
            if (_maps.hexCircle) { _maps.hexCircle.setMap(null); _maps.hexCircle = null; }

            const pos = new google.maps.LatLng(lat, lng);
            _maps.map.panTo(pos);
            _maps.map.setZoom(14);

            _maps.hexMarker = new google.maps.Marker({
                position: pos,
                map: _maps.map,
                title: hexId,
                icon: {
                    path: google.maps.SymbolPath.CIRCLE,
                    scale: 10,
                    fillColor: '#ef4444',
                    fillOpacity: 0.95,
                    strokeColor: '#ffffff',
                    strokeWeight: 2.5
                }
            });

            // Approximate hex boundary (H3 res 8 edge ~460m)
            _maps.hexCircle = new google.maps.Circle({
                map: _maps.map,
                center: pos,
                radius: 400,
                fillColor: '#ef4444',
                fillOpacity: 0.08,
                strokeColor: '#ef4444',
                strokeWeight: 1.5,
                strokeOpacity: 0.6
            });

            this.selectedHex = hexId;
        },

        // ─────────────────────────────────────────
        // Urgent Needs
        // ─────────────────────────────────────────
        async fetchAnomalies() {
            try {
                const res = await fetch('/api/anomalies');
                this.allAnomalies = await res.json();
            } catch (e) { console.error('Failed to fetch anomalies', e); }
        },

        getAnomaliesByHex() {
            let source = this.showCompleted
                ? this.allAnomalies
                : this.allAnomalies.filter(a => a.status !== 'resolved');

            // Filter by tag before grouping so hex groups only appear when tag matches
            if (this.filterTag) {
                source = source.filter(a => a.system_tag === this.filterTag);
            }

            const groups = {};
            for (const a of source) {
                if (!groups[a.hex_id]) {
                    groups[a.hex_id] = {
                        hex_id: a.hex_id,
                        hex_center: a.hex_center,
                        anomalies: [],
                        status: 'resolved',
                        latest_at: null,
                        volunteer_resolved_by: null,
                        volunteer_resolved_at: null,
                        volunteer_resolved_name: null
                    };
                }
                groups[a.hex_id].anomalies.push(a);
                // Surface any volunteer completion info to the group level
                if (a.volunteer_resolved_by && !groups[a.hex_id].volunteer_resolved_by) {
                    groups[a.hex_id].volunteer_resolved_by   = a.volunteer_resolved_by;
                    groups[a.hex_id].volunteer_resolved_at   = a.volunteer_resolved_at;
                    groups[a.hex_id].volunteer_resolved_name = a.volunteer_resolved_name;
                }
                // Track the newest created_at for sort
                if (a.created_at && (!groups[a.hex_id].latest_at || a.created_at > groups[a.hex_id].latest_at)) {
                    groups[a.hex_id].latest_at = a.created_at;
                }
            }

            // Group status = worst individual status (pending > in_progress > resolved)
            const priority = { pending: 0, in_progress: 1, resolved: 2 };
            for (const g of Object.values(groups)) {
                g.status = g.anomalies.reduce(
                    (worst, a) => priority[a.status] < priority[worst] ? a.status : worst,
                    'resolved'
                );
            }

            let result = Object.values(groups);

            // Filter by hex ID substring
            if (this.filterHex.trim()) {
                const q = this.filterHex.trim().toLowerCase();
                result = result.filter(g => g.hex_id.toLowerCase().includes(q));
            }

            // Sort: status priority first, then by date within same status tier
            result.sort((a, b) => {
                const statusDiff = priority[a.status] - priority[b.status];
                if (statusDiff !== 0) return statusDiff;
                if (!a.latest_at && !b.latest_at) return 0;
                if (!a.latest_at) return 1;
                if (!b.latest_at) return -1;
                return this.sortOrder === 'oldest'
                    ? a.latest_at.localeCompare(b.latest_at)
                    : b.latest_at.localeCompare(a.latest_at);
            });

            return result;
        },

        getAvailableTags() {
            const source = this.showCompleted
                ? this.allAnomalies
                : this.allAnomalies.filter(a => a.status !== 'resolved');
            return [...new Set(source.map(a => a.system_tag))].sort();
        },

        toggleHexExpand(hexId) {
            this.expandedHex[hexId] = !this.expandedHex[hexId];
        },

        getUrgentCount() {
            return this.allAnomalies.filter(a => a.status !== 'resolved').length;
        },

        updateHexStatus(hexId, status, groupAnomalies) {
            // Dispatching (pending → in_progress) requires the radius modal
            if (status === 'in_progress') {
                const pending = (groupAnomalies || []).filter(a => a.status === 'pending');
                this.dispatchModal.hexId        = hexId;
                this.dispatchModal.radius       = 3000;
                this.dispatchModal.loading      = false;
                this.dispatchModal.message      = '';
                this.dispatchModal.pendingTags  = pending;
                this.dispatchModal.selectedTags = pending.map(a => a.system_tag);
                this.dispatchModal.open         = true;
                return;
            }
            this._patchHexStatus(hexId, status, null, null, null);
        },

        toggleDispatchTag(tag) {
            const idx = this.dispatchModal.selectedTags.indexOf(tag);
            if (idx === -1) this.dispatchModal.selectedTags.push(tag);
            else this.dispatchModal.selectedTags.splice(idx, 1);
        },

        async confirmDispatch() {
            const { hexId, radius, selectedTags, message } = this.dispatchModal;
            if (selectedTags.length === 0) return;
            this.dispatchModal.loading = true;
            await this._patchHexStatus(hexId, 'in_progress', radius, selectedTags, message.trim() || null);
            this.dispatchModal.open    = false;
            this.dispatchModal.loading = false;
        },

        async _patchHexStatus(hexId, status, broadcastRadius, tags, dispatchMessage) {
            try {
                const body = { status };
                if (broadcastRadius !== null) body.broadcast_radius_meters = broadcastRadius;
                if (tags && tags.length > 0) body.tags = tags;
                if (dispatchMessage) body.dispatch_message = dispatchMessage;
                const res = await fetch(`/api/anomalies/hex/${encodeURIComponent(hexId)}/status`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body)
                });
                if (res.ok) {
                    const dispatched = new Set(tags || []);
                    this.allAnomalies.forEach(a => {
                        if (a.hex_id === hexId) {
                            // Only update the rows that were targeted
                            if (!tags || tags.length === 0 || dispatched.has(a.system_tag)) {
                                a.status = status;
                                if (dispatchMessage) a.dispatch_message = dispatchMessage;
                            }
                        }
                    });
                } else {
                    console.error('Failed to update hex status', await res.json());
                }
            } catch (e) { console.error('Failed to update hex status', e); }
        },

        statusBadgeClass(status) {
            if (status === 'pending')     return 'bg-yellow-500/20 text-yellow-400';
            if (status === 'in_progress') return 'bg-blue-500/20 text-blue-400';
            return 'bg-emerald-500/20 text-emerald-400';
        },

        tagColor(tag) {
            return window.TAG_COLORS[tag] || 'bg-slate-600/50 text-slate-300';
        },

        // ─────────────────────────────────────────
        // Publish Survey
        // ─────────────────────────────────────────
        async publishSurvey() {
            if (this.isPublishing || this.publishCooldown > 0) return;
            if (!this.builder.title.trim()) { this.publishResult = { success: false, message: 'Please enter a survey title.' }; return; }
            if (this.builder.schema.length === 0) { this.publishResult = { success: false, message: 'Add at least one question.' }; return; }

            this.isPublishing = true;
            this.publishResult = null;
            let cooldownSeconds = 60;  // matches server rate limit (1 per minute)

            try {
                const res = await fetch('/api/surveys/publish', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        title: this.builder.title,
                        objective: this.builder.objective || 'No objective provided',
                        schema: this.builder.schema,
                        target_lat: this.builder.target_lat,
                        target_lng: this.builder.target_lng,
                        allowed_radius_meters: this.builder.allowed_radius_meters
                    })
                });

                if (res.status === 429) {
                    cooldownSeconds = parseInt(res.headers.get('Retry-After') || '60', 10);
                    this.publishResult = { success: false, message: `Rate limit reached. Please wait ${cooldownSeconds}s before publishing again.` };
                    return;
                }

                const data = await res.json();

                if (res.ok) {
                    this.publishResult = { success: true, message: `Survey "${this.builder.title}" approved & published! (ID: ${data.survey_id})` };
                    this.builder = { title: '', objective: '', schema: [], target_lat: null, target_lng: null, allowed_radius_meters: 2000 };
                    this.builderResetState();
                    if (_maps.builderPin)   { _maps.builderPin.setMap(null);   _maps.builderPin = null; }
                    if (_maps.builderCircle){ _maps.builderCircle.setMap(null); _maps.builderCircle = null; }
                    await this.fetchSurveys();
                    setTimeout(() => { this.currentTab = 'view'; this.publishResult = null; }, 2000);
                } else {
                    this.publishResult = { success: false, message: data.reasoning || data.error || 'Publication failed.' };
                }
            } catch (e) {
                this.publishResult = { success: false, message: 'Network error: ' + e.message };
                console.error(e);
            } finally {
                this.isPublishing = false;
                // Always start cooldown the moment a publish attempt resolves —
                // the server enforces 1/min regardless of success or error.
                this.startPublishCooldown(cooldownSeconds);
            }
        },

        startPublishCooldown(seconds) {
            this.publishCooldown = seconds;
            if (this._publishCooldownTimer) clearInterval(this._publishCooldownTimer);
            this._publishCooldownTimer = setInterval(() => {
                this.publishCooldown = Math.max(0, this.publishCooldown - 1);
                if (this.publishCooldown === 0) clearInterval(this._publishCooldownTimer);
            }, 1000);
        },

        async finishSurvey(surveyId) {
            if (this.isFinishing) return;
            if (!confirm('Finish this survey? Volunteers will no longer be able to submit responses. Analysis will run automatically.')) return;
            this.isFinishing = true;
            this.finishResult = null;
            try {
                const res = await fetch(`/api/surveys/${surveyId}/finish`, { method: 'PATCH' });
                const data = await res.json();
                if (res.ok) {
                    this.finishResult = { success: true, message: 'Survey finished. Click Analyze to generate the report.' };
                    // Refresh survey list (status now 'finished') — no analysis ran yet
                    await Promise.all([this.fetchSurveys(), this.fetchAnomalies()]);
                    const updated = this.surveys.find(s => s.id === surveyId);
                    if (updated) this.activeSurvey = updated;
                    setTimeout(() => { this.finishResult = null; }, 5000);
                } else {
                    this.finishResult = { success: false, message: data.error || 'Finish failed.' };
                }
            } catch (e) {
                this.finishResult = { success: false, message: 'Network error: ' + e.message };
            } finally {
                this.isFinishing = false;
            }
        },

        // ─────────────────────────────────────────
        // Toast helper
        // ─────────────────────────────────────────
        showToast(message, type = 'success', duration = 3500) {
            if (this._toastTimer) clearTimeout(this._toastTimer);
            this.toast = { show: true, message, type };
            this._toastTimer = setTimeout(() => { this.toast.show = false; }, duration);
        },

        async deploySurvey(surveyId) {
            if (this.isDeploying) return;
            this.isDeploying = true;
            this.deployResult = null;
            try {
                const res = await fetch(`/api/surveys/${surveyId}/deploy`, { method: 'PATCH' });
                const data = await res.json();
                if (res.ok) {
                    this.deployResult = { success: true, message: 'Survey deployed! It is now live.' };
                    await this.fetchSurveys();
                    // Re-select the now-completed survey to show the analysis panel
                    const updated = this.surveys.find(s => s.id === surveyId);
                    if (updated) await this.selectSurvey(updated);
                    setTimeout(() => { this.deployResult = null; }, 3000);
                } else {
                    this.deployResult = { success: false, message: data.error || 'Deployment failed.' };
                }
            } catch (e) {
                this.deployResult = { success: false, message: 'Network error: ' + e.message };
            } finally {
                this.isDeploying = false;
            }
        },

        // ─────────────────────────────────────────
        // Builder Map Picker
        // ─────────────────────────────────────────
        initBuilderMap() {
            if (_maps.builderMap) return;
            const el = document.getElementById('builder-map');
            if (!el || typeof google === 'undefined') return;
            _maps.builderMap = new google.maps.Map(el, {
                center: { lat: 20.5937, lng: 78.9629 },
                zoom: 5,
                disableDefaultUI: true,
                zoomControl: true,
                styles: [
                    { elementType: 'geometry', stylers: [{ color: '#242f3e' }] },
                    { elementType: 'labels.text.stroke', stylers: [{ color: '#242f3e' }] },
                    { elementType: 'labels.text.fill', stylers: [{ color: '#746855' }] },
                    { featureType: 'administrative.locality', elementType: 'labels.text.fill', stylers: [{ color: '#d59563' }] },
                    { featureType: 'road', elementType: 'geometry', stylers: [{ color: '#38414e' }] },
                    { featureType: 'water', elementType: 'geometry', stylers: [{ color: '#17263c' }] },
                ]
            });
            _maps.builderMap.addListener('click', (e) => {
                this.setBuilderLocation(e.latLng.lat(), e.latLng.lng());
            });
            // If location was already set (e.g. tab revisited), restore pin
            if (this.builder.target_lat) this._renderBuilderOverlays();
        },

        setBuilderLocation(lat, lng) {
            this.builder.target_lat = Math.round(lat * 1000000) / 1000000;
            this.builder.target_lng = Math.round(lng * 1000000) / 1000000;
            this._renderBuilderOverlays();
        },

        updateBuilderRadius() {
            if (_maps.builderCircle) {
                _maps.builderCircle.setRadius(Number(this.builder.allowed_radius_meters));
            }
        },

        clearBuilderLocation() {
            this.builder.target_lat = null;
            this.builder.target_lng = null;
            if (_maps.builderPin)   { _maps.builderPin.setMap(null);   _maps.builderPin = null; }
            if (_maps.builderCircle){ _maps.builderCircle.setMap(null); _maps.builderCircle = null; }
        },

        _renderBuilderOverlays() {
            if (!_maps.builderMap || !this.builder.target_lat) return;
            const pos = { lat: this.builder.target_lat, lng: this.builder.target_lng };
            if (_maps.builderPin) {
                _maps.builderPin.setPosition(pos);
            } else {
                _maps.builderPin = new google.maps.Marker({
                    position: pos, map: _maps.builderMap,
                    icon: {
                        path: google.maps.SymbolPath.CIRCLE,
                        scale: 9, fillColor: '#3b82f6', fillOpacity: 1,
                        strokeColor: '#ffffff', strokeWeight: 2
                    }
                });
            }
            if (_maps.builderCircle) {
                _maps.builderCircle.setCenter(pos);
                _maps.builderCircle.setRadius(Number(this.builder.allowed_radius_meters));
            } else {
                _maps.builderCircle = new google.maps.Circle({
                    map: _maps.builderMap, center: pos,
                    radius: Number(this.builder.allowed_radius_meters),
                    fillColor: '#3b82f6', fillOpacity: 0.08,
                    strokeColor: '#3b82f6', strokeWeight: 1.5, strokeOpacity: 0.6
                });
            }
            _maps.builderMap.panTo(pos);
            _maps.builderMap.setZoom(10);
        },

        // ─────────────────────────────────────────
        // Builder
        // ─────────────────────────────────────────
        builderGenerateId() {
            return 'q_' + Math.random().toString(36).slice(2, 11);
        },

        builderStartAdd(position) {
            this.builderIsEditing = true;
            this.builderInsertPosition = position;
            this.builderShowConditionPrompt = false;
            this.builderShowTriggerPrompt = false;

            this.builderActiveQ = { id: this.builderGenerateId(), type: 'boolean', question: '', options: [] };

            // Find the gateway parent to offer as a sub-question target.
            // If the question directly above is itself a sub-question, walk up to
            // its own parent — all sub-questions in a group share the same gateway.
            let parentQ = null;
            if (typeof position === 'number') {
                const qAbove = this.builder.schema[position];
                if (qAbove) {
                    if (qAbove.show_if && qAbove.show_if.parent_id) {
                        // qAbove is a sub-question — use its gateway parent
                        parentQ = this.builder.schema.find(q => q.id === qAbove.show_if.parent_id) || null;
                    } else {
                        parentQ = qAbove;
                    }
                }
            }

            if (parentQ && (parentQ.type === 'boolean' || parentQ.type === 'select')) {
                this.builderPossibleParent = parentQ;
                this.builderShowConditionPrompt = true;
            } else {
                this.builderCommitAdd(null);
            }
        },

        builderStartAddAbove(index) {
            this.builderStartAdd(index === 0 ? 'top' : index - 1);
        },

        builderChooseCondition(wantsSubQuestion) {
            this.builderShowConditionPrompt = false;
            if (!wantsSubQuestion) {
                this.builderCommitAdd(null);
                return;
            }
            const parent = this.builderPossibleParent;
            if (parent.type === 'boolean') {
                this.builderTriggerOptions = [
                    { label: 'Yes', value: true },
                    { label: 'No', value: false },
                ];
            } else if (parent.type === 'select') {
                this.builderTriggerOptions = (parent.options || []).map(opt => ({ label: opt, value: opt }));
            }
            this.builderShowTriggerPrompt = true;
        },

        builderChooseTrigger(triggerValue) {
            this.builderShowTriggerPrompt = false;
            const showIfData = { parent_id: this.builderPossibleParent.id, value: triggerValue };
            this.builderCommitAdd(showIfData);
        },

        builderCommitAdd(showIfData) {
            this.builderIsAdding = true;
            this.builderShowConditionPrompt = false;
            this.builderShowTriggerPrompt = false;
            if (showIfData) {
                this.builderActiveQ.show_if = showIfData;
            }
            if (this.builderInsertPosition === 'top') {
                this.builder.schema.unshift(this.builderActiveQ);
                this.builderEditingIndex = 0;
            } else {
                this.builder.schema.splice(this.builderInsertPosition + 1, 0, this.builderActiveQ);
                this.builderEditingIndex = this.builderInsertPosition + 1;
            }
        },

        builderStartEdit(index) {
            this.builderIsEditing = true;
            this.builderIsAdding = false;
            this.builderEditingIndex = index;
            this.builderActiveQ = JSON.parse(JSON.stringify(this.builder.schema[index]));
            if (!this.builderActiveQ.options) this.builderActiveQ.options = [];
        },

        builderSaveQuestion() {
            if (!this.builderActiveQ.question.trim()) { alert('Please enter a question.'); return; }
            if (this.builderActiveQ.type === 'select' && this.builderActiveQ.options.length === 0) { alert('Multiple choice requires options.'); return; }
            if (this.builderActiveQ.type !== 'select') delete this.builderActiveQ.options;
            if (this.builderActiveQ.show_if) {
                let val = this.builderActiveQ.show_if.value;
                if (val === 'true') this.builderActiveQ.show_if.value = true;
                else if (val === 'false') this.builderActiveQ.show_if.value = false;
            }
            this.builder.schema[this.builderEditingIndex] = JSON.parse(JSON.stringify(this.builderActiveQ));
            this.builderResetState();
        },

        builderCancelEdit() {
            if (this.builderIsAdding) this.builder.schema.splice(this.builderEditingIndex, 1);
            this.builderResetState();
        },

        builderDeleteQuestion(index) {
            if (confirm('Delete this question?')) {
                this.builder.schema.splice(index, 1);
            }
        },

        builderResetState() {
            this.builderIsEditing = false;
            this.builderIsAdding = false;
            this.builderShowConditionPrompt = false;
            this.builderShowTriggerPrompt = false;
            this.builderEditingIndex = null;
            this.builderActiveQ = {};
            this.builderPossibleParent = null;
            this.builderTriggerOptions = [];
        },
    }));
});
