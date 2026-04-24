document.addEventListener('alpine:init', () => {
    Alpine.data('surveyRunner', () => ({
        surveyId: null,
        isLoading: true,
        survey: { title: '', objective: '', schema: [] },
        answers: {},
        submitText: "Submit Survey & GPS Location",
        statusMessage: "",
        isError: false,
        offlineQueue: [],

        init() {
            this.surveyId = document.querySelector('[data-survey-id]').getAttribute('data-survey-id');
            this.loadOfflineQueue();

            fetch(`/api/surveys/${this.surveyId}`)
                .then(response => {
                    if (!response.ok) throw new Error("Survey not found in database.");
                    return response.json();
                })
                .then(data => {
                    this.survey = { title: data.title, objective: data.objective, schema: data.schema };
                    this.resetForm();
                    this.isLoading = false;
                })
                .catch(err => {
                    this.statusMessage = err.message;
                    this.isError = true;
                });
        },

        resetForm() {
            this.answers = {};
            this.survey.schema.forEach(q => { this.answers[q.id] = null; });
            // Scroll strictly to top of form.
            window.scrollTo({ top: 0, behavior: 'smooth' });
        },

        endSurvey() {
            window.location.href = '/volunteer';
        },

        loadOfflineQueue() {
            const queue = localStorage.getItem('offlineSurveyQueue');
            this.offlineQueue = queue ? JSON.parse(queue) : [];
        },

        saveToOfflineQueue(payload) {
            this.offlineQueue.push(payload);
            localStorage.setItem('offlineSurveyQueue', JSON.stringify(this.offlineQueue));
        },

        async syncOffline() {
            if (this.offlineQueue.length === 0) return;
            this.submitText = "Syncing Offline Data...";
            
            let successfulSyncs = 0;
            const originalLength = this.offlineQueue.length;

            for (let i = this.offlineQueue.length - 1; i >= 0; i--) {
                const payload = this.offlineQueue[i];
                try {
                    const response = await fetch(`/api/surveys/${payload.survey_id}/submit`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload.data)
                    });
                    
                    if (response.ok) {
                        this.offlineQueue.splice(i, 1);
                        successfulSyncs++;
                    }
                } catch(e) {
                    console.log("Sync failed for a payload:", e);
                }
            }

            localStorage.setItem('offlineSurveyQueue', JSON.stringify(this.offlineQueue));
            this.submitText = "Submit Survey & GPS Location";
            
            if (successfulSyncs > 0) {
                this.statusMessage = `Successfully synced ${successfulSyncs} offline submissions!`;
                this.isError = false;
            } else {
                this.statusMessage = "Could not sync. Still offline.";
                this.isError = true;
            }
        },

        submitData(event) {
            let btn = event.target;
            btn.disabled = true;
            this.submitText = "Acquiring GPS...";
            this.statusMessage = "";

            let cleanedAnswers = {};
            this.survey.schema.forEach(q => {
                if (!q.show_if || this.answers[q.show_if.parent_id] === q.show_if.value) {
                    if (this.answers[q.id] !== null) { cleanedAnswers[q.id] = this.answers[q.id]; }
                }
            });

            if (navigator.geolocation) {
                navigator.geolocation.getCurrentPosition(
                    (position) => {
                        this.submitText = "Sending to Database...";

                        const payload = {
                            answers: cleanedAnswers,
                            lat: position.coords.latitude,
                            lng: position.coords.longitude,
                            accuracy_meters: position.coords.accuracy
                        };

                        fetch(`/api/surveys/${this.surveyId}/submit`, {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify(payload)
                        })
                        .then(response => response.json())
                        .then(data => {
                            // Handle survey completion during form submission.
                            if (data.survey_ended) {
                                this.statusMessage = "This survey has ended. Returning to home...";
                                this.isError = true;
                                setTimeout(() => { window.location.href = '/volunteer'; }, 2500);
                                return;
                            }
                            if (data.error) throw new Error(data.error);
                            this.statusMessage = "Success! Data synced to database.";
                            this.isError = false;
                            this.submitText = "Submit Survey & GPS Location";
                            btn.disabled = false;
                            this.resetForm();
                            // Clear status message asynchronously.
                            setTimeout(() => { this.statusMessage = ""; }, 5000);
                        })
                        .catch(error => {
                            // Queue payload locally on network failure.
                            if (error instanceof TypeError && error.message.includes('fetch')) {
                                this.saveToOfflineQueue({ survey_id: this.surveyId, data: payload });
                                this.statusMessage = "You're offline. Saved locally! Sync it when connection restores.";
                                this.isError = false;
                                this.submitText = "Submit Survey & GPS Location";
                                btn.disabled = false;
                                this.resetForm();
                            } else {
                                this.statusMessage = "Error: " + error.message;
                                this.isError = true;
                                this.submitText = "Submit Survey & GPS Location";
                                btn.disabled = false;
                            }
                        });
                    },
                    (error) => {
                        this.statusMessage = "You must allow GPS location to submit.";
                        this.isError = true;
                        this.submitText = "Submit Survey & GPS Location";
                        btn.disabled = false;
                    },
                    { enableHighAccuracy: true, timeout: 10000 }
                );
            } else {
                this.statusMessage = "Geolocation is not supported by your browser.";
                this.isError = true;
                btn.disabled = false;
            }
        }
    }))
})
