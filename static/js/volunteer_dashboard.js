// Explicitly scope maps outside Alpine proxy context.
const _vmaps = { map: null, hexMarker: null, hexCircle: null };

document.addEventListener('alpine:init', () => {
    Alpine.data('fieldApp', () => ({

        // === User State ===
        user: null,

        // === List State ===
        tasks: [],      // grouped by hex_id
        surveys: [],
        items: [],      // combined grouped tasks + surveys
        selectedItem: null,
        isLoadingItems: false,

        // === Status Update State ===
        updatingHex: null,


        // === Profile Panel State ===
        profileOpen: false,
        profileSaving: false,
        ALL_SKILLS: window.SYSTEM_TAGS_FALLBACK.slice(), // populated from /api/skills on init


        async init() {
            await Promise.all([this.fetchUser(), this.fetchItems(), this.fetchSkills()]);
            this.initMapWhenReady();
        },

        initMapWhenReady() {
            if (typeof google !== 'undefined' && google.maps) {
                this.initMap();
            } else {
                setTimeout(() => this.initMapWhenReady(), 300);
            }
        },

        initMap() {
            _vmaps.map = new google.maps.Map(document.getElementById('vol-map'), {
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


        async fetchUser() {
            try {
                const res = await fetch('/api/me');
                if (res.ok) this.user = await res.json();
            } catch (e) { console.error('Failed to fetch user', e); }
        },

        async fetchSkills() {
            try {
                const res = await fetch('/api/skills');
                if (res.ok) {
                    const skills = await res.json();
                    if (skills.length) this.ALL_SKILLS = skills.map(s => s.name);
                }
            } catch (e) { console.error('Failed to fetch skills', e); }
        },

        async fetchItems() {
            this.isLoadingItems = true;
            try {
                const [taskRes, surveyRes] = await Promise.all([
                    fetch('/api/volunteer/tasks'),
                    fetch('/api/surveys')
                ]);

                let rawTasks = [];
                let loadedSurveys = [];

                if (taskRes.ok) rawTasks = await taskRes.json();
                if (surveyRes.ok) loadedSurveys = await surveyRes.json();

                // Group discrete anomaly rows into actionable spatial cards.
                this.tasks = this._groupTasksByHex(rawTasks);

                const activeSurveys = loadedSurveys.filter(s => s.status === 'active');
                this.surveys = activeSurveys.map(s => ({
                    ...s,
                    _type: 'survey',
                    _id: `survey_${s.id}`
                }));

                this.items = [...this.tasks, ...this.surveys];

            } catch (e) { console.error('Failed to fetch items', e); }
            finally { this.isLoadingItems = false; }
        },

        // Group discrete anomaly rows into actionable spatial cards.
        _groupTasksByHex(rows) {
            const hexGroups = {};
            rows.forEach(r => {
                if (!hexGroups[r.hex_id]) {
                    hexGroups[r.hex_id] = {
                        hex_id: r.hex_id,
                        hex_center: r.hex_center,
                        survey_id: r.survey_id,
                        survey_title: r.survey_title,
                        status: r.status,
                        broadcast_radius_meters: r.broadcast_radius_meters,
                        // Resolve volunteer resolution flag.
                        volunteer_resolved_by: null,
                        volunteer_resolved_at: null,
                        volunteer_resolved_name: null,
                        anomalies: [],   // individual tag rows
                        _type: 'task',
                        _id: `task_${r.hex_id}`
                    };
                }
                hexGroups[r.hex_id].anomalies.push(r);

                // Merge completion states across spatial group.
                if (r.volunteer_resolved_by && !hexGroups[r.hex_id].volunteer_resolved_by) {
                    hexGroups[r.hex_id].volunteer_resolved_by = r.volunteer_resolved_by;
                    hexGroups[r.hex_id].volunteer_resolved_at = r.volunteer_resolved_at;
                    hexGroups[r.hex_id].volunteer_resolved_name = r.volunteer_resolved_name;
                }
            });
            return Object.values(hexGroups);
        },


        selectItem(item) {
            if (this.selectedItem && this.selectedItem._id === item._id) {
                this.selectedItem = null;
                this.clearMapMarkers();
                return;
            }

            this.selectedItem = item;
            this.clearMapMarkers();

            if (item._type === 'task' && item.hex_center && _vmaps.map) {
                this.focusHex(item.hex_id, item.hex_center.lat, item.hex_center.lng);
            } else if (item._type === 'survey' && item.target_lat != null && item.target_lng != null && _vmaps.map) {
                this.focusSurvey(item.target_lat, item.target_lng, item.allowed_radius_meters);
            }
        },

        clearMapMarkers() {
            if (_vmaps.hexMarker) { _vmaps.hexMarker.setMap(null); _vmaps.hexMarker = null; }
            if (_vmaps.hexCircle) { _vmaps.hexCircle.setMap(null); _vmaps.hexCircle = null; }
        },


        focusHex(_hexId, lat, lng) {
            if (!_vmaps.map) return;
            const pos = { lat, lng };
            _vmaps.map.panTo(pos);
            _vmaps.map.setZoom(14);

            _vmaps.hexMarker = new google.maps.Marker({
                position: pos,
                map: _vmaps.map,
                icon: {
                    path: google.maps.SymbolPath.CIRCLE,
                    scale: 6,
                    fillColor: '#f59e0b',
                    fillOpacity: 1,
                    strokeColor: '#7f1d1d',
                    strokeWeight: 2,
                }
            });

            _vmaps.hexCircle = new google.maps.Circle({
                strokeColor: '#f59e0b',
                strokeOpacity: 0.8,
                strokeWeight: 2,
                fillColor: '#f59e0b',
                fillOpacity: 0.15,
                map: _vmaps.map,
                center: pos,
                radius: 400
            });
        },

        focusSurvey(lat, lng, radius) {
            if (!_vmaps.map) return;
            const pos = { lat, lng };

            _vmaps.hexMarker = new google.maps.Marker({
                position: pos,
                map: _vmaps.map,
                icon: {
                    path: google.maps.SymbolPath.CIRCLE,
                    scale: 6,
                    fillColor: '#6366f1',
                    fillOpacity: 1,
                    strokeColor: '#3730a3',
                    strokeWeight: 2,
                }
            });

            _vmaps.hexCircle = new google.maps.Circle({
                strokeColor: '#6366f1',
                strokeOpacity: 0.8,
                strokeWeight: 2,
                fillColor: '#818cf8',
                fillOpacity: 0.15,
                map: _vmaps.map,
                center: pos,
                radius: radius || 10000
            });

            if (radius) {
                _vmaps.map.fitBounds(_vmaps.hexCircle.getBounds());
            } else {
                _vmaps.map.panTo(pos);
                _vmaps.map.setZoom(11);
            }
        },


        async completeTask(task) {
            this.updatingHex = task.hex_id;
            try {
                const res = await fetch(`/api/volunteer/tasks/hex/${task.hex_id}/complete`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' }
                });

                if (res.ok) {
                    const data = await res.json();
                    // Mutate local completion state variables.
                    const group = this.tasks.find(t => t.hex_id === task.hex_id);
                    if (group) {
                        group.volunteer_resolved_by = data.volunteer_resolved_by;
                        group.volunteer_resolved_at = data.volunteer_resolved_at;
                        group.volunteer_resolved_name = data.volunteer_resolved_name;
                    }
                    if (this.selectedItem && this.selectedItem.hex_id === task.hex_id) {
                        this.selectedItem = { ...this.selectedItem,
                            volunteer_resolved_by: data.volunteer_resolved_by,
                            volunteer_resolved_at: data.volunteer_resolved_at,
                            volunteer_resolved_name: data.volunteer_resolved_name
                        };
                    }
                    this.items = [...this.tasks, ...this.surveys];
                } else {
                    console.error('Complete task failed', await res.json());
                }
            } catch (e) {
                console.error('Failed to complete task', e);
            } finally {
                this.updatingHex = null;
            }
        },


        toggleSkill(tag) {
            const skills = [...(this.user.skills || [])];
            const idx = skills.indexOf(tag);
            if (idx === -1) skills.push(tag);
            else skills.splice(idx, 1);
            this.user = { ...this.user, skills };
        },

        hasSkill(tag) {
            return (this.user?.skills || []).includes(tag);
        },

        async saveProfile() {
            this.profileSaving = true;
            try {
                const res = await fetch('/api/me', {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ skills: this.user.skills || [] })
                });
                if (res.ok) {
                    this.user = await res.json();
                    this.profileOpen = false;
                    await this.fetchItems();
                } else {
                    console.error('Profile save failed', await res.json());
                }
            } catch (e) {
                console.error('Failed to save profile', e);
            } finally {
                this.profileSaving = false;
            }
        },


        formatDate(isoString) {
            if (!isoString) return 'Unknown';
            try {
                return new Date(isoString).toLocaleString(undefined, {
                    dateStyle: 'medium', timeStyle: 'short'
                });
            } catch { return isoString; }
        },

        tagColor(tag) {
            return window.TAG_COLORS[tag] || 'bg-slate-500/20 text-slate-400';
        },

        pendingCount() {
            return this.tasks.filter(t => t.status === 'pending').length;
        },

        inProgressCount() {
            return this.tasks.filter(t => t.status === 'in_progress' && !t.volunteer_resolved_by).length;
        },

        doneCount() {
            return this.tasks.filter(t => t.volunteer_resolved_by).length;
        },

        truncateHex(hexId) {
            return hexId ? hexId.slice(0, 8) + '...' : '';
        }
    }));
});
