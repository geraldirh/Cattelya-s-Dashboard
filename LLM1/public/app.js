/* â”€â”€ State â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        let chatAttachedImageBase64 = null;
        let logsChart = null;
        let telemetryEventSource = null;
        let sseConnected = false;
        let lastLogsFetchAt = 0;
        let actuatorMode = 'unknown';

        // Persistent Client ID to keep chats isolated per browser
        let clientId = localStorage.getItem("orchid_client_id");
        if (!clientId) {
            clientId = "c_" + crypto.randomUUID().replace(/-/g, '').substring(0, 12);
            localStorage.setItem("orchid_client_id", clientId);
        }

        let currentSessionId = clientId + "_" + crypto.randomUUID();
        let chatHistory = [];
        let currentActuators = { exhaust_fan: 0, penyiraman_air: 0, penyiraman_pupuk: 0, mist_ruangan: 0 };

        /* â”€â”€ Mobile Hamburger Menu Toggle â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */

        function toggleChatSidebar() {
            const sidebar = document.getElementById('recentSidebar');
            if (sidebar) sidebar.classList.toggle('open');
        }

        function toggleMobileMenu(forceState) {
            const nav = document.getElementById('mainTabsNav');
            const btn = document.getElementById('mobileNavToggle');
            if (!nav || !btn) return;
            const isOpen = forceState !== undefined ? forceState : !nav.classList.contains('open');
            if (isOpen) {
                nav.classList.add('open');
                btn.classList.add('active');
            } else {
                nav.classList.remove('open');
                btn.classList.remove('active');
            }
        }

        /* â”€â”€ Tab Switch â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        function safeMarkdown(text) {
            const html = (typeof marked !== 'undefined') ? marked.parse(text) : String(text).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
            return (typeof DOMPurify !== 'undefined') ? DOMPurify.sanitize(html) : html;
        }
        const numFmt = (v, d = 1) => (typeof v === 'number') ? new Intl.NumberFormat('id-ID', { maximumFractionDigits: d }).format(v) : v;

        function switchTab(id) {
            document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
            document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));

            const targetTab = document.getElementById(id + '-tab');
            const targetBtn = document.getElementById('tabBtn-' + id);
            if (targetTab) {
                targetTab.classList.add('active');
                if (typeof gsap !== 'undefined' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
                    gsap.fromTo(targetTab, 
                        { opacity: 0, y: 15 }, 
                        { opacity: 1, y: 0, duration: 0.4, ease: "power2.out" }
                    );
                }
            }
            if (targetBtn) {
                targetBtn.classList.add('active');
                const mobileTitle = document.getElementById('mobileNavTitle');
                if (mobileTitle) mobileTitle.innerText = targetBtn.innerText.trim();
            }

            // Tutup burger menu di layar smartphone setelah memilih tab
            toggleMobileMenu(false);

            document.querySelectorAll('.dock-item[data-tab]').forEach(d => {
                if (d.dataset.tab === id) d.setAttribute('aria-current', 'page'); else d.removeAttribute('aria-current');
            });
            if (history.replaceState) history.replaceState(null, '', '#' + id);

            if (id === 'logger') fetchAndPopulateLogs();
        }



        /* â”€â”€ Actuator Mode â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        async function setActuatorMode(mode) {
            actuatorMode = mode;
            document.getElementById('btnModeAuto').classList.toggle('active', mode === 'auto');
            document.getElementById('btnModeManual').classList.toggle('active', mode === 'manual');
            document.getElementById('btnModeAuto').setAttribute('aria-pressed', String(mode === 'auto'));
            document.getElementById('btnModeManual').setAttribute('aria-pressed', String(mode === 'manual'));
            
            const gridContainer = document.getElementById('actuatorsGridContainer');
            if (gridContainer) {
                if (mode === 'auto') gridContainer.classList.add('locked');
                else gridContainer.classList.remove('locked');
            }

            document.getElementById('modeDesc').innerText = mode === 'auto'
                ? 'Mode otomatis aktif. Aktuator dikontrol AI berdasarkan data sensor secara real-time.'
                : 'Mode manual aktif. Anda bebas menyalakan/mematikan aktuator dengan sakelar berikut.';
            document.querySelectorAll('.actuator-switch').forEach(sw => sw.disabled = mode === 'auto');

            const payload = {
                Mode: mode === 'manual',
                Spray: currentActuators.mist_ruangan === 1,
                Murni: currentActuators.penyiraman_air === 1,
                Nutrisi: currentActuators.penyiraman_pupuk === 1,
                Fan: currentActuators.exhaust_fan === 1
            };
            try {
                await fetch('/control-actuator', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ device: 'mode_switch', state: mode === 'manual' ? 1 : 0, payload_data: payload })
                });
            } catch (err) {
                console.error("Gagal mengirim perubahan mode ke MQTT:", err);
            }

            if (mode === 'auto') {
                sendMetricsToBackend(false);
            }
        }

        async function toggleManualActuator(act, on) {
            if (actuatorMode !== 'manual') return;

            const swMap = {
                exhaust_fan: 'exhaust_fanSwitch',
                penyiraman_air: 'penyiraman_airSwitch',
                penyiraman_pupuk: 'penyiraman_pupukSwitch',
                mist_ruangan: 'mist_ruanganSwitch'
            };
            const nameMap = {
                exhaust_fan: 'Exhaust Fan',
                penyiraman_air: 'Pompa Air Murni',
                penyiraman_pupuk: 'Pompa Nutrisi',
                mist_ruangan: 'Mist Ruangan'
            };

            // Verifikasi konfirmasi khusus saat ingin menyalakan aktuator
            if (on) {
                const actName = nameMap[act] || act;
                let confirmed = false;

                if (typeof Swal !== 'undefined') {
                    const result = await Swal.fire({
                        title: 'Konfirmasi Menyalakan Aktuator',
                        html: `Apakah Anda yakin ingin menyalakan <b>${actName}</b> secara manual?`,
                        icon: 'warning',
                        showCancelButton: true,
                        confirmButtonColor: '#2e7d32',
                        cancelButtonColor: '#d33',
                        confirmButtonText: 'Ya, Nyalakan',
                        cancelButtonText: 'Batal',
                        reverseButtons: true
                    });
                    confirmed = result.isConfirmed;
                } else {
                    confirmed = window.confirm(`Apakah Anda yakin ingin menyalakan ${actName}?`);
                }

                if (!confirmed) {
                    const swEl = document.getElementById(swMap[act]);
                    if (swEl) swEl.checked = false;
                    return;
                }
            }

            const state = on ? 1 : 0;
            currentActuators[act] = state;

            const map = {
                exhaust_fan: ['fanStatus', 'fanBox'],
                penyiraman_air: ['siramAirStatus', 'siramAirBox'],
                penyiraman_pupuk: ['pupukStatus', 'pupukBox'],
                mist_ruangan: ['mistRoomStatus', 'mistRoomBox']
            };
            updateActuatorUI(...map[act], state);

            try {
                const payload = {
                    Mode: true,
                    Spray: currentActuators.mist_ruangan === 1,
                    Murni: currentActuators.penyiraman_air === 1,
                    Nutrisi: currentActuators.penyiraman_pupuk === 1,
                    Fan: currentActuators.exhaust_fan === 1
                };
                await fetch('/control-actuator', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ device: act, state: state, payload_data: payload })
                });

            } catch (err) {
                console.error("Gagal mengirim perintah ke MQTT:", err);
            }
        }

        function updateActuatorUI(badgeId, boxId, status) {
            const badge = document.getElementById(badgeId);
            const box = document.getElementById(boxId);
            if (!badge || !box) return;
            const isOn = status === 1;
            badge.innerText = isOn ? 'ON' : 'OFF';
            const isFan = badgeId.includes('fan');
            if (isOn) {
                badge.style.cssText = isFan
                    ? 'background:rgba(200,230,201,.95);color:#1b5e20;border-color:rgba(46,125,50,.3)'
                    : 'background:rgba(187,222,251,.95);color:#0277bd;border-color:rgba(2,119,189,.3)';
                box.className = 'actuator-card ' + (isFan ? 'on-fan' : 'on-mist');
            } else {
                badge.style.cssText = 'background:#f1f5f9;color:#64748b;border-color:#cbd5e1';
                box.className = 'actuator-card';
            }
        }

        /* â”€â”€ File Upload / Image Attachment in Chat â”€â”€ */
        function handleChatFileSelect(e) {
            const file = e.target.files && e.target.files[0];
            if (!file) return;
            if (!file.type.match('image.*')) {
                Swal.fire({icon: 'error', title: 'Format Tidak Didukung', text: 'Pilih ulang file berformat JPEG, PNG, atau WebP.'});
                return;
            }
            const reader = new FileReader();
            reader.onload = ev => {
                chatAttachedImageBase64 = ev.target.result;
                const previewBar = document.getElementById('chatAttachPreviewBar');
                const thumb = document.getElementById('chatAttachThumb');
                if (thumb) thumb.src = chatAttachedImageBase64;
                if (previewBar) previewBar.style.display = 'flex';
                const input = document.getElementById('chatInputField');
                if (input) input.focus();
            };
            reader.readAsDataURL(file);
        }

        function clearChatImageAttachment() {
            chatAttachedImageBase64 = null;
            const fileInput = document.getElementById('chatFileInput');
            if (fileInput) fileInput.value = '';
            const previewBar = document.getElementById('chatAttachPreviewBar');
            if (previewBar) previewBar.style.display = 'none';
            const thumb = document.getElementById('chatAttachThumb');
            if (thumb) thumb.src = '';
        }

        /* â”€â”€ Markdown converter (simple) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        function fmtMD(t) {
            return t.replace(/\n/g, '<br>').replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
        }

        /* â”€â”€ Chat bubble helper & Typing Indicator â”€â”€â”€ */
        function appendBubble(role, html, imageSrc = null) {
            const el = document.createElement('div');
            el.className = 'chat-bubble ' + (role === 'user' ? 'user' : 'ai');

            let contentHtml = '';
            if (imageSrc) {
                contentHtml += `<img src="${imageSrc}" class="chat-bubble-img" alt="Foto Anggrek Terlampir">`;
            }
            if (html) {
                const parsedHtml = (role === 'ai' && typeof marked !== 'undefined') ? marked.parse(html) : html;
                contentHtml += `<div class="chat-markdown-body">${parsedHtml}</div>`;
            }
            el.innerHTML = contentHtml;

            const msgs = document.getElementById('chatMessages');
            msgs.appendChild(el);
            msgs.scrollTop = msgs.scrollHeight;
        }

        function showTypingIndicator() {
            removeTypingIndicator();
            const msgs = document.getElementById('chatMessages');
            const typingEl = document.createElement('div');
            typingEl.className = 'typing-bubble';
            typingEl.id = 'aiTypingIndicator';
            typingEl.innerHTML = `
                <span class="typing-dot"></span>
                <span class="typing-dot"></span>
                <span class="typing-dot"></span>
            `;
            msgs.appendChild(typingEl);
            msgs.scrollTop = msgs.scrollHeight;
        }

        function removeTypingIndicator() {
            const typingEl = document.getElementById('aiTypingIndicator');
            if (typingEl) typingEl.remove();
        }

        async function loadRecentChats() {
            const list = document.getElementById('recentChatsList');
            try {
                const res = await fetch('/recent-chats?client_id=' + encodeURIComponent(clientId));
                const data = await res.json();
                if (data.status === 'success' && Array.isArray(data.data)) {
                    list.innerHTML = '';
                    if (data.data.length === 0) {
                        list.innerHTML = '<div style="text-align:center; color:#94a3b8; font-size:0.85rem; margin-top:20px;">Belum ada riwayat</div>';
                        return;
                    }
                    data.data.forEach(chat => {
                        const div = document.createElement('div');
                        div.className = 'recent-item' + (chat.session_id === currentSessionId ? ' active' : '');

                        const titleSpan = document.createElement('span');
                        titleSpan.className = 'title';
                        titleSpan.innerText = chat.title || 'Percakapan';

                        const delBtn = document.createElement('button');
                        delBtn.className = 'chat-delete-btn';
                        delBtn.title = 'Hapus riwayat';
            delBtn.type = 'button';
            delBtn.setAttribute('aria-label', 'Hapus riwayat chat');
                        delBtn.innerHTML = '<i aria-hidden="true" data-lucide="trash-2"></i>';
                        delBtn.onclick = (e) => {
                            e.stopPropagation();
                            deleteChatHistory(chat.session_id);
                        };

                        div.onclick = () => loadChatHistory(chat.session_id);
                        div.appendChild(titleSpan);
                        div.appendChild(delBtn);
                        list.appendChild(div);
                    });
                    lucide.createIcons();
                } else {
                    list.innerHTML = '<div style="text-align:center; color:#94a3b8; font-size:0.85rem; margin-top:20px;">Belum ada riwayat</div>';
                }
            } catch (e) {
                console.error("Error loading recent chats:", e);
                if (list) list.innerHTML = '<div style="text-align:center; color:#94a3b8; font-size:0.85rem; margin-top:20px;">Belum ada riwayat</div>';
            }
        }

        async function deleteChatHistory(sessionId) {
            const result = await Swal.fire({
                title: 'Yakin ingin menghapus?',
                text: "Riwayat chat ini tidak dapat dikembalikan!",
                icon: 'warning',
                showCancelButton: true,
                confirmButtonColor: '#ef4444',
                cancelButtonColor: '#94a3b8',
                confirmButtonText: 'Ya, hapus!'
            });
            if (!result.isConfirmed) return;
            try {
                const res = await fetch(`/chat-history/${sessionId}`, { method: 'DELETE' });
                const data = await res.json();
                if (data.status === 'success') {
                    if (currentSessionId === sessionId) {
                        resetChat();
                    } else {
                        loadRecentChats();
                    }
                } else {
                    Swal.fire('Gagal', data.detail || "Kesalahan server", 'error');
                }
            } catch (e) {
                console.error("Error deleting chat:", e);
                Swal.fire('Error', "Terjadi kesalahan saat menghapus chat.", 'error');
            }
        }

        async function loadChatHistory(sessionId) {
            currentSessionId = sessionId;
            chatHistory = [];
            clearChatImageAttachment();

            // Tandai item aktif di sidebar
            document.querySelectorAll('.recent-item').forEach(el => el.classList.remove('active'));
            loadRecentChats();

            document.getElementById('chatMessages').innerHTML = '<div style="text-align:center; color:#94a3b8; font-size:0.85rem; margin-top:20px;">Memuat riwayat chat…</div>';
            try {
                const res = await fetch(`/chat-history/${sessionId}`);
                const data = await res.json();
                if (data.status === 'success') {
                    document.getElementById('chatMessages').innerHTML = '';
                    if (!data.data || data.data.length === 0) {
                        resetChatUI();
                        return;
                    }
                    data.data.forEach(msg => {
                        appendBubble(msg.role === 'model' ? 'ai' : 'user', fmtMD(msg.message));
                        chatHistory.push({ role: msg.role, content: msg.message });
                    });
                } else {
                    resetChatUI();
                }
            } catch (e) {
                console.error("Error loading chat history:", e);
                resetChatUI();
            }
        }

        function createNewChat() {
            currentSessionId = clientId + "_" + crypto.randomUUID();
            chatHistory = [];
            clearChatImageAttachment();
            resetChatUI();
            loadRecentChats();
            const input = document.getElementById('chatInputField');
            if (input) input.focus();
        }

        function resetChatUI() {
            document.getElementById('chatMessages').innerHTML = `
                <div class="chat-bubble ai">
                    Halo! Saya <b>Dokter Anggrek AI</b> <i data-lucide="flower"></i><br><br>
                    Saya siap membantu Anda dalam:<br>
                    • Diagnosis penyakit & hama anggrek via foto<br>
                    • Perawatan, penyiraman, dan pemupukan<br>
                    • Tips media tanam & pencegahan hama<br>
                    • Konsultasi anggrek lainnya<br><br>
                    Ketik pertanyaan atau klik ikon <b><i data-lucide="paperclip"></i> Foto</b> untuk melampirkan gambar anggrek Anda! <i data-lucide="stethoscope"></i>
                </div>`;
            clearChatImageAttachment();
        }

        async function sendChatMessage() {
            const input = document.getElementById('chatInputField');
            const btn = document.getElementById('chatSendBtn');
            const attachBtn = document.getElementById('chatAttachBtn');
            const msg = input.value.trim();
            const attachedImg = chatAttachedImageBase64;

            // Jika tidak ada teks maupun gambar terlampir, jangan kirim apa-apa
            if (!msg && !attachedImg) return;

            // Tampilkan bubble user di antarmuka
            appendBubble('user', msg || '<i>[Melampirkan foto anggrek untuk dianalisis]</i>', attachedImg);

            // Bersihkan input dan pratinjau lampiran
            input.value = '';
            clearChatImageAttachment();

            // Kunci input saat menunggu respon
            input.disabled = true;
            btn.disabled = true;
            if (attachBtn) attachBtn.disabled = true;
            btn.innerHTML = '<div class="typing-indicator"><span></span><span></span><span></span></div>';
            showTypingIndicator();

            try {
                const res = await fetch('/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        session_id: currentSessionId,
                        message: msg,
                        image: attachedImg,
                        history: chatHistory
                    })
                });
                const rawText = await res.text();
                let data = {};
                if (rawText) {
                    try {
                        data = JSON.parse(rawText);
                    } catch (e) {
                        throw new Error(`Respon server tidak valid (${res.status}): ${rawText.slice(0, 120)}`);
                    }
                }
                removeTypingIndicator();
                if (!res.ok) throw new Error(data.detail || `Error server (${res.status})`);
                if (!rawText) throw new Error(`Server mengembalikan respon kosong (${res.status})`);
                
                const responseText = data.response;
                const el = document.createElement('div');
                el.className = 'chat-bubble ai chat-markdown-body';
                const msgs = document.getElementById('chatMessages');
                msgs.appendChild(el);
                
                // Frontend Typewriter Effect
                let i = 0;
                let currentText = "";
                el.setAttribute('aria-busy', 'true');
                const typeInterval = setInterval(() => {
                    currentText += responseText.charAt(i);
                    el.innerHTML = safeMarkdown(currentText);
                    msgs.scrollTop = msgs.scrollHeight;
                    i++;
                    if (i >= responseText.length) {
                        clearInterval(typeInterval);
                        el.removeAttribute('aria-busy');
                    }
                }, 10); // 10ms per char is very fast and smooth

                const historyUserMsg = msg ? (attachedImg ? `${msg} [Foto terlampir]` : msg) : '[Melampirkan foto anggrek]';
                chatHistory.push({ role: 'user', content: historyUserMsg });
                chatHistory.push({ role: 'model', content: responseText });
                loadRecentChats(); // Refresh daftar riwayat chat di sidebar
            } catch (err) {
                removeTypingIndicator();
                appendBubble('ai', '<i data-lucide="alert-triangle"></i> Gagal mendapatkan respon: ' + err.message);
            } finally {
                input.disabled = false;
                btn.disabled = false;
                if (attachBtn) attachBtn.disabled = false;
                btn.innerHTML = '<i data-lucide="send-horizontal"></i>'; lucide.createIcons();
                input.focus();
            }
        }

        async function resetChat() {
            const result = await Swal.fire({
                title: 'Mulai obrolan baru?',
                icon: 'question',
                showCancelButton: true,
                confirmButtonColor: '#2e7d32',
                confirmButtonText: 'Ya, mulai'
            });
            if (!result.isConfirmed) return;
            createNewChat();
        }

        /* â”€â”€ Metrics to Backend â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        async function sendMetricsToBackend(redirect = true) {
            const vals = {
                air_temperature: parseFloat(document.getElementById('simAirTemp').value),
                air_humidity: parseFloat(document.getElementById('simAirHumid').value),
                lux: parseFloat(document.getElementById('simLux').value),
                tds: parseFloat(document.getElementById('simTDS').value),
                meja1: {
                    suhu: parseFloat(document.getElementById('simM1Suhu').value),
                    kelembapan: parseFloat(document.getElementById('simM1Humid').value),
                    ph: parseFloat(document.getElementById('simM1pH').value)
                },
                meja2: {
                    suhu: parseFloat(document.getElementById('simM2Suhu').value),
                    kelembapan: parseFloat(document.getElementById('simM2Humid').value),
                    ph: parseFloat(document.getElementById('simM2pH').value)
                },
                meja3: {
                    suhu: parseFloat(document.getElementById('simM3Suhu').value),
                    kelembapan: parseFloat(document.getElementById('simM3Humid').value),
                    ph: parseFloat(document.getElementById('simM3pH').value)
                }
            };
            const loader = document.getElementById('greenhouseLoader');
            const btn = document.getElementById('analyzeBtn');
            loader.style.display = 'block'; btn.disabled = true;

            const payload = { ...vals, mode: actuatorMode, manual_actions: actuatorMode === 'manual' ? currentActuators : null };

            try {
                const res = await fetch('/analyze-metrics', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || 'Error');

                // Update UI manually immediately (will also be synced by SSE/polling)
                updateGauge('cAirTemp', 'vAirTemp', vals.air_temperature, 15, 45, '°C');
                updateGauge('cAirHumid', 'vAirHumid', vals.air_humidity, 20, 100, '%');
                updateGauge('cTDS', 'vTDS', vals.tds, 0, 600, '');
                updateGauge('cLuxGauge', 'vLux', vals.lux, 0, 10000, '');
                if (typeof updateSoilCardsFromTelemetry === "function") updateSoilCardsFromTelemetry({ ...vals, plc_online: true });

                // AI summary
                document.getElementById('resAir').innerText = data.status_udara || 'â€”';
                document.getElementById('resSoil').innerText = data.status_tanah || 'â€”';
                document.getElementById('resTDS').innerText = data.status_nutrisi || 'â€”';
                document.getElementById('resSolar').innerText = data.status_cahaya || 'â€”';
                document.getElementById('resRec').innerHTML = fmtMD(data.rekomendasi || '');

                // Actuators (auto)
                if (actuatorMode === 'auto') {
                    currentActuators = { ...data.actions };
                    const autoOffDevices = ['penyiraman_air', 'penyiraman_pupuk', 'mist_ruangan'];
                    ['exhaust_fan', ...autoOffDevices].forEach(k => {
                        const sw = document.getElementById(k + 'Switch');
                        if (sw) sw.checked = data.actions[k] === 1;
                    });

                    updateActuatorUI('fanStatus', 'fanBox', data.actions.exhaust_fan);
                    updateActuatorUI('siramAirStatus', 'siramAirBox', data.actions.penyiraman_air);
                    updateActuatorUI('pupukStatus', 'pupukBox', data.actions.penyiraman_pupuk);
                    updateActuatorUI('mistRoomStatus', 'mistRoomBox', data.actions.mist_ruangan);
                }
                if (redirect) switchTab('greenhouse');
            } catch (err) {
                alert('Gagal menganalisis: ' + err.message);
            } finally {
                loader.style.display = 'none'; btn.disabled = false;
            }
        }

        /* â”€â”€ Logger â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        let activeLogView = 'env';
        let cachedTableLogs = [];

        window.switchLogView = function(view) {
            activeLogView = view;
            document.querySelectorAll('[data-log-tab]').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.logTab === view);
            });
            renderLogTableView(cachedTableLogs, true);
        };

        function renderLogTableView(tableData, silent = false) {
            const thead = document.getElementById('logsTableHead');
            const tbody = document.getElementById('logsTableBody');
            const strip = document.getElementById('logSummaryStrip');
            if (!thead || !tbody) return;

            const fmtTimeCell = (ts) => {
                if (!ts) return '<span class="log-null">&mdash;</span>';
                const parts = String(ts).trim().split(' ');
                if (parts.length === 2 && parts[0].includes('-')) {
                    const dp = parts[0].split('-');
                    const shortDate = dp.length >= 2 ? `${dp[0]}/${dp[1]}` : parts[0];
                    return `<div class="log-time-cell"><span class="log-clock">${parts[1]}</span><span class="log-date">${shortDate}</span></div>`;
                }
                return `<span class="log-clock">${ts}</span>`;
            };
            const fmtDec = (val, dec, suffix) => {
                if (val == null || val === '' || Number.isNaN(Number(val))) {
                    return '<span class="log-null">&mdash;</span>';
                }
                return `${Number(val).toFixed(dec)}${suffix}`;
            };
            const fmtAct = (val, cls) => {
                if (val === 1) return `<span class="log-badge act-on ${cls}">ON</span>`;
                if (val === 0) return '<span class="log-badge act-off">OFF</span>';
                return '<span class="log-null">&mdash;</span>';
            };
            const avgValid = (arr) => {
                const valid = arr.filter(v => v != null && v !== '' && !Number.isNaN(Number(v))).map(Number);
                return valid.length ? (valid.reduce((a, b) => a + b, 0) / valid.length) : null;
            };
            const firstValid = (arr) => {
                for (const v of arr) {
                    if (v != null && v !== '' && !Number.isNaN(Number(v))) return Number(v);
                }
                return null;
            };

            const viewHeaders = {
                env: '<tr><th>Waktu</th><th>Suhu Udara</th><th>Kelembapan Udara</th><th>Intensitas Cahaya</th><th>TDS Nutrisi</th></tr>',
                soil: '<tr><th>Waktu</th><th>Meja 1</th><th>Meja 2</th><th>Meja 3</th></tr>',
                actuator: '<tr><th>Waktu</th><th>Mode</th><th>Kipas Exhaust</th><th>Pompa Air</th><th>Pompa Pupuk</th><th>Mist Ruangan</th></tr>'
            };
            thead.innerHTML = viewHeaders[activeLogView] || viewHeaders.env;

            if (strip) {
                if (!tableData || tableData.length === 0) {
                    strip.innerHTML = '';
                } else if (activeLogView === 'env') {
                    const avgT = avgValid(tableData.map(l => l.air_temperature));
                    const avgH = avgValid(tableData.map(l => l.air_humidity));
                    const curLux = firstValid(tableData.map(l => l.lux));
                    const curTds = firstValid(tableData.map(l => l.tds));
                    strip.innerHTML = `
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Rata-rata Suhu</span><span class="log-kpi-val">${avgT != null ? avgT.toFixed(1) + '&deg;C' : '&mdash;'}</span></div>
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Rata-rata Kelembapan</span><span class="log-kpi-val">${avgH != null ? avgH.toFixed(1) + '%' : '&mdash;'}</span></div>
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Cahaya Terakhir</span><span class="log-kpi-val">${curLux != null ? curLux.toFixed(0) + ' Lux' : '&mdash;'}</span></div>
                        <div class="log-kpi-card"><span class="log-kpi-lbl">TDS Terakhir</span><span class="log-kpi-val">${curTds != null ? curTds.toFixed(0) + ' ppm' : '&mdash;'}</span></div>
                    `;
                } else if (activeLogView === 'soil') {
                    strip.innerHTML = [1, 2, 3].map(n => {
                        const key = `meja${n}`;
                        const avgM = avgValid(tableData.map(l => l[key]?.kelembapan));
                        const avgS = avgValid(tableData.map(l => l[key]?.suhu));
                        const avgP = avgValid(tableData.map(l => l[key]?.ph));
                        return `
                            <div class="log-kpi-card">
                                <span class="log-kpi-lbl">Rata-rata Meja ${n}</span>
                                <span class="log-kpi-val" style="color:#2563eb;">${avgM != null ? avgM.toFixed(1) + '%' : '&mdash;'}</span>
                                <span class="log-kpi-sub">${avgS != null ? avgS.toFixed(1) + '&deg;C' : '-'} &middot; pH ${avgP != null ? avgP.toFixed(1) : '-'}</span>
                            </div>
                        `;
                    }).join('');
                } else {
                    const total = tableData.length;
                    const countOn = (k) => tableData.filter(l => l.actions?.[k] === 1).length;
                    strip.innerHTML = `
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Kipas Exhaust</span><span class="log-kpi-val">${countOn('exhaust_fan')}/${total}</span><span class="log-kpi-sub">log aktif (ON)</span></div>
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Pompa Air</span><span class="log-kpi-val">${countOn('penyiraman_air')}/${total}</span><span class="log-kpi-sub">log aktif (ON)</span></div>
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Pompa Pupuk</span><span class="log-kpi-val">${countOn('penyiraman_pupuk')}/${total}</span><span class="log-kpi-sub">log aktif (ON)</span></div>
                        <div class="log-kpi-card"><span class="log-kpi-lbl">Mist Ruangan</span><span class="log-kpi-val">${countOn('mist_ruangan')}/${total}</span><span class="log-kpi-sub">log aktif (ON)</span></div>
                    `;
                }
            }

            tbody.innerHTML = '';
            if (!tableData || tableData.length === 0) {
                tbody.innerHTML = '<tr><td colspan="6" style="padding:28px;color:#64748b;">Belum ada data riwayat.</td></tr>';
                return;
            }

            const fmtSoilCell = (mObj) => {
                if (!mObj || (mObj.kelembapan == null && mObj.suhu == null && mObj.ph == null)) {
                    return '<span class="log-null">&mdash;</span>';
                }
                const mStr = mObj.kelembapan != null ? `${Number(mObj.kelembapan).toFixed(1)}%` : '&mdash;';
                const sStr = mObj.suhu != null ? `${Number(mObj.suhu).toFixed(1)}&deg;C` : '-';
                const pStr = mObj.ph != null ? `pH ${Number(mObj.ph).toFixed(1)}` : 'pH -';
                return `<div class="log-soil-cell"><span class="log-soil-moist">${mStr}</span><span class="log-soil-sub">${sStr} &middot; ${pStr}</span></div>`;
            };

            tableData.forEach((log, idx) => {
                const tr = document.createElement('tr');
                if (activeLogView === 'env') {
                    tr.innerHTML = `
                        <td>${fmtTimeCell(log.timestamp)}</td>
                        <td>${fmtDec(log.air_temperature, 1, '&deg;C')}</td>
                        <td>${fmtDec(log.air_humidity, 1, '%')}</td>
                        <td>${fmtDec(log.lux, 0, ' Lux')}</td>
                        <td>${fmtDec(log.tds, 0, ' ppm')}</td>
                    `;
                } else if (activeLogView === 'soil') {
                    tr.innerHTML = `
                        <td>${fmtTimeCell(log.timestamp)}</td>
                        <td>${fmtSoilCell(log.meja1)}</td>
                        <td>${fmtSoilCell(log.meja2)}</td>
                        <td>${fmtSoilCell(log.meja3)}</td>
                    `;
                } else {
                    const actions = log.actions || { exhaust_fan: null, penyiraman_air: null, penyiraman_pupuk: null, mist_ruangan: null };
                    const modeStr = actions.mode === 'manual'
                        ? '<span class="log-badge mode-manual">Manual</span>'
                        : '<span class="log-badge mode-auto">Auto</span>';
                    tr.innerHTML = `
                        <td>${fmtTimeCell(log.timestamp)}</td>
                        <td>${modeStr}</td>
                        <td>${fmtAct(actions.exhaust_fan, 'act-fan')}</td>
                        <td>${fmtAct(actions.penyiraman_air, 'act-water')}</td>
                        <td>${fmtAct(actions.penyiraman_pupuk, 'act-nutri')}</td>
                        <td>${fmtAct(actions.mist_ruangan, 'act-mist')}</td>
                    `;
                }

                if (!silent && typeof gsap !== 'undefined') {
                    tr.style.opacity = 0;
                    tr.style.transform = 'translateY(8px)';
                    tbody.appendChild(tr);
                    gsap.to(tr, { opacity: 1, y: 0, duration: 0.25, delay: Math.min(idx * 0.015, 0.25), ease: "power2.out" });
                } else {
                    tbody.appendChild(tr);
                }
            });
        }

        async function fetchAndPopulateLogs(silent = false) {
            const tbody = document.getElementById('logsTableBody');
            const timeRangeEl = document.getElementById('timeRangeSelector');
            const period = timeRangeEl ? timeRangeEl.value : '1h';
            if (!silent && tbody) {
                tbody.innerHTML = Array(5).fill('<tr>' + Array(5).fill('<td><div class="skeleton" style="height: 20px; width: 100%;"></div></td>').join('') + '</tr>').join('');
            }
            try {
                const res = await fetch('/get-logs?period=' + period);
                const data = await res.json();
                if (!res.ok) throw new Error();
                lastLogsFetchAt = Date.now();
                const logs = Array.isArray(data.logs) ? data.logs : [];
                const tableData = data.table_logs || [...logs].reverse();
                cachedTableLogs = tableData;
                renderLogTableView(tableData, silent);

                
                // Helper to safely parse timestamp formats (ISO, YYYY-MM-DD, DD-MM-YYYY, HH:MM:SS)
                const parseTimestamp = (ts) => {
                    if (!ts) return null;
                    if (typeof ts === 'string' && ts.includes('-')) {
                        const parts = ts.trim().split(' ');
                        const dateParts = parts[0].split('-');
                        if (dateParts[0].length === 2 && dateParts[2].length === 4) {
                            return new Date(`${dateParts[2]}-${dateParts[1]}-${dateParts[0]}T${parts[1] || '00:00:00'}`);
                        }
                    }
                    const d = new Date(ts);
                    return isNaN(d.getTime()) ? null : d;
                };

                // Ensure data for charts is strictly sorted from oldest (left) to newest (right)
                const chartLogs = [...logs].sort((a, b) => {
                    const da = parseTimestamp(a.timestamp);
                    const db = parseTimestamp(b.timestamp);
                    if (da && db) return da.getTime() - db.getTime();
                    return (a.timestamp || '').localeCompare(b.timestamp || '');
                });

                const labels = chartLogs.map(l => {
                    const d = parseTimestamp(l.timestamp);
                    if (d && !isNaN(d.getTime())) {
                        const dd = String(d.getDate()).padStart(2, '0');
                        const mm = String(d.getMonth() + 1).padStart(2, '0');
                        const hh = String(d.getHours()).padStart(2, '0');
                        const mi = String(d.getMinutes()).padStart(2, '0');
                        return `${dd}/${mm} ${hh}:${mi}`;
                    }
                    return l.timestamp && l.timestamp.includes(' ') ? l.timestamp.split(' ')[1] : (l.timestamp || '-');
                });

                // Filter for sudden impulse anomalies / spikes that drop/jump and return to normal
                const despikeFilter = (arr, minSpikeThreshold = 2.0, decimals = 2) => {
                    if (!arr || arr.length < 3) return arr;
                    const res = [...arr];
                    
                    // 1-point spike removal (e.g. baseline -> spike -> baseline)
                    for (let i = 1; i < res.length - 1; i++) {
                        const prev = res[i - 1];
                        const curr = res[i];
                        const nxt = res[i + 1];
                        const dPrev = curr - prev;
                        const dNext = curr - nxt;
                        
                        if (dPrev * dNext > 0) {
                            const neighborDiff = Math.abs(prev - nxt);
                            const spikeMag = Math.min(Math.abs(dPrev), Math.abs(dNext));
                            if (spikeMag > Math.max(neighborDiff * 1.8, minSpikeThreshold)) {
                                res[i] = Number(((prev + nxt) / 2).toFixed(decimals));
                            }
                        }
                    }
                    
                    // 2-point spike removal (glitch lasting 2 consecutive samples)
                    for (let i = 1; i < res.length - 2; i++) {
                        const prev = res[i - 1];
                        const c1 = res[i];
                        const c2 = res[i + 1];
                        const nxt = res[i + 2];
                        const d1 = c1 - prev;
                        const d2 = c2 - nxt;
                        const bridgeDiff = Math.abs(prev - nxt);
                        
                        if (d1 * d2 > 0 && Math.abs(c1 - c2) < Math.max(Math.abs(d1), Math.abs(d2)) * 0.6) {
                            const spikeMag = Math.min(Math.abs(d1), Math.abs(d2));
                            if (spikeMag > Math.max(bridgeDiff * 1.8, minSpikeThreshold)) {
                                res[i] = Number((prev + (nxt - prev) * (1 / 3)).toFixed(decimals));
                                res[i + 1] = Number((prev + (nxt - prev) * (2 / 3)).toFixed(decimals));
                            }
                        }
                    }
                    
                    return res;
                };

                // Simple Moving Average function to filter noise
                const movingAverage = (arr, windowSize = 3, decimals = 2) => {
                    let res = [];
                    for (let i = 0; i < arr.length; i++) {
                        let sum = 0, count = 0;
                        for (let j = Math.max(0, i - windowSize + 1); j <= i; j++) {
                            sum += arr[j];
                            count++;
                        }
                        res.push(Number((sum / count).toFixed(decimals)));
                    }
                    return res;
                };

                // Pipeline: Despike Anomaly Filter -> Moving Average Smoother
                const cleanSensorData = (arr, threshold = 2.0, decimals = 2) => {
                    return movingAverage(despikeFilter(arr, threshold, decimals), 3, decimals);
                };

                // Helper for soil average across tables
                const getAvg = (l, param) => {
                    const vals = [];
                    const parseAndPush = (val) => {
                        const num = parseFloat(val);
                        if (!isNaN(num)) {
                            if (param === 'ph' && (num <= 0 || num > 14)) return;
                            vals.push(num);
                        }
                    };
                    if (l.meja1 && l.meja1[param] !== undefined) parseAndPush(l.meja1[param]);
                    if (l.meja2 && l.meja2[param] !== undefined) parseAndPush(l.meja2[param]);
                    if (l.meja3 && l.meja3[param] !== undefined) parseAndPush(l.meja3[param]);
                    if (vals.length === 0) return 0;
                    const dec = 2;
                    return Number((vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(dec));
                };

                // Cleaned Environment Data Series
                const envSuhu = cleanSensorData(chartLogs.map(l => l.air_temperature != null ? Number(l.air_temperature) : 0), 2.0);
                const envHumid = cleanSensorData(chartLogs.map(l => l.air_humidity != null ? Number(l.air_humidity) : 0), 4.0);
                const envLux = cleanSensorData(chartLogs.map(l => l.lux != null ? Number(l.lux) : 0), 400.0);

                // Cleaned Soil Data Series
                const soilSuhu = cleanSensorData(chartLogs.map(l => getAvg(l, 'suhu')), 1.5);
                const soilHumid = cleanSensorData(chartLogs.map(l => getAvg(l, 'kelembapan')), 3.0);
                const soilPh = cleanSensorData(chartLogs.map(l => getAvg(l, 'ph')), 0.3);

                // --- MASTER CHART RENDERING LOGIC ---
                const renderMasterChart = () => {
                    const selector = document.getElementById('mainChartSelector');
                    const selection = selector ? selector.value : 'envSuhu';
                    const el = document.querySelector('#chart-main');
                    if (!el) return;
                    
                    let series = [];
                    let yaxisOptions = [];
                    let colors = [];
                    let strokeWidth = [];
                    
                    // Single Parameter Configurations
                    if (selection === 'envSuhu') {
                        series = [{ name: 'Suhu Lingkungan (°C)', type: 'area', data: envSuhu }];
                        yaxisOptions = [{ title: { text: 'Suhu (°C)', style: { color: '#8b5cf6' } }, labels: { style: { colors: '#8b5cf6' }, formatter: v => v.toFixed(1) } }];
                        colors = ['#8b5cf6']; strokeWidth = [2];
                    } else if (selection === 'envHumid') {
                        series = [{ name: 'Kelembapan Lingkungan (%)', type: 'area', data: envHumid }];
                        yaxisOptions = [{ title: { text: 'Kelembapan (%)', style: { color: '#10b981' } }, labels: { style: { colors: '#10b981' }, formatter: v => v.toFixed(1) } }];
                        colors = ['#10b981']; strokeWidth = [2];
                    } else if (selection === 'envLux') {
                        series = [{ name: 'Cahaya (Lux)', type: 'area', data: envLux }];
                        yaxisOptions = [{ title: { text: 'Cahaya (Lux)', style: { color: '#eab308' } }, labels: { style: { colors: '#eab308' }, formatter: v => v.toFixed(0) } }];
                        colors = ['#eab308']; strokeWidth = [2];
                    } else if (selection === 'soilSuhu') {
                        series = [{ name: 'Suhu Tanah (°C)', type: 'area', data: soilSuhu }];
                        yaxisOptions = [{ title: { text: 'Suhu (°C)', style: { color: '#f97316' } }, labels: { style: { colors: '#f97316' }, formatter: v => v.toFixed(1) } }];
                        colors = ['#f97316']; strokeWidth = [2];
                    } else if (selection === 'soilHumid') {
                        series = [{ name: 'Kelembapan Tanah (%)', type: 'area', data: soilHumid }];
                        yaxisOptions = [{ title: { text: 'Kelembapan (%)', style: { color: '#0ea5e9' } }, labels: { style: { colors: '#0ea5e9' }, formatter: v => v.toFixed(1) } }];
                        colors = ['#0ea5e9']; strokeWidth = [2];
                    } else if (selection === 'soilPh') {
                        series = [{ name: 'pH', type: 'area', data: soilPh }];
                        yaxisOptions = [{ title: { text: 'pH', style: { color: '#ec4899' } }, labels: { style: { colors: '#ec4899' }, formatter: v => v.toFixed(2) } }];
                        colors = ['#ec4899']; strokeWidth = [2];

                    } 
                    // Comparison Configurations
                    else if (selection === 'compEnv') {
                        series = [
                            { name: 'Suhu Lingkungan (°C)', type: 'area', data: envSuhu },
                            { name: 'Kelembapan Lingkungan (%)', type: 'area', data: envHumid }
                        ];
                        yaxisOptions = [
                            { seriesName: 'Suhu Lingkungan (°C)', title: { text: 'Suhu (°C)', style: { color: '#8b5cf6' } }, labels: { style: { colors: '#8b5cf6' }, formatter: v => v.toFixed(1) } },
                            { seriesName: 'Kelembapan Lingkungan (%)', opposite: true, title: { text: 'Kelembapan (%)', style: { color: '#10b981' } }, labels: { style: { colors: '#10b981' }, formatter: v => v.toFixed(1) } }
                        ];
                        colors = ['#8b5cf6', '#10b981']; strokeWidth = [2, 2];
                    } else if (selection === 'compSoil') {
                        series = [
                            { name: 'Suhu Tanah (°C)', type: 'area', data: soilSuhu },
                            { name: 'Kelembapan Tanah (%)', type: 'area', data: soilHumid }
                        ];
                        yaxisOptions = [
                            { seriesName: 'Suhu Tanah (°C)', title: { text: 'Suhu (°C)', style: { color: '#f97316' } }, labels: { style: { colors: '#f97316' }, formatter: v => v.toFixed(1) } },
                            { seriesName: 'Kelembapan Tanah (%)', opposite: true, title: { text: 'Kelembapan (%)', style: { color: '#0ea5e9' } }, labels: { style: { colors: '#0ea5e9' }, formatter: v => v.toFixed(1) } }
                        ];
                        colors = ['#f97316', '#0ea5e9']; strokeWidth = [2, 2];

                    }

                    const opt = {
                        chart: { height: 380, type: 'line', fontFamily: 'Inter, sans-serif', toolbar: { show: true, tools: { zoom: true, pan: true, download: false } } },
                        series: series,
                        colors: colors,
                        dataLabels: { enabled: false },
                        stroke: { curve: 'smooth', width: strokeWidth },
                        fill: { type: Array(series.length).fill('solid'), opacity: Array(series.length).fill(0.15) },
                        grid: { show: true, borderColor: '#e2e8f0', strokeDashArray: 4, xaxis: { lines: { show: true } }, yaxis: { lines: { show: true } } },
                        xaxis: { categories: labels, labels: { style: { colors: '#64748b', fontSize: '11px' }, rotate: -45 }, axisBorder: { show: true, color: '#e2e8f0' }, axisTicks: { show: true }, tickAmount: 10, title: { text: 'Waktu', style: { color: '#64748b', fontWeight: 500 } } },
                        yaxis: yaxisOptions,
                        legend: { position: 'bottom', horizontalAlign: 'center', itemMargin: { horizontal: 15, vertical: 5 }, markers: { radius: 12 } },
                        tooltip: { theme: 'light', shared: true, intersect: false, x: { show: true } },
                        title: { text: 'Filter Aktif: Despike Anomaly & Moving Average', align: 'left', style: { fontSize: '11px', color: '#64748b', fontWeight: 'normal' } }
                    };
                    
                    if (el._chart && silent) {
                        el._chart.updateOptions(opt, false, false);
                    } else {
                        if (el._chart) el._chart.destroy();
                        el._chart = new ApexCharts(el, opt);
                        el._chart.render();
                    }
                };

                // Add event listener to dropdown
                const selector = document.getElementById('mainChartSelector');
                if (selector) {
                    selector.onchange = renderMasterChart;
                }
                
                // Initial render
                renderMasterChart();

                // --- ACTUATOR TIMELINE (RANGEBAR / GANTT) RENDERING LOGIC ---
                let cachedActuatorLogs = data.actuator_logs || [];

                const renderActuatorTimeline = (overrideLogs = null) => {
                    const elAct = document.querySelector('#chart-actuators');
                    const badgesContainer = document.getElementById('actuatorSummaryBadges');
                    if (!elAct) return;

                    const actLogsToUse = overrideLogs || cachedActuatorLogs;
                    const dataSource = (actLogsToUse && actLogsToUse.length > 0) ? actLogsToUse : chartLogs;

                    const devices = [
                        { key: 'exhaust_fan', label: 'Kipas Exhaust', color: '#10b981' },
                        { key: 'penyiraman_air', label: 'Pompa Air', color: '#0ea5e9' },
                        { key: 'penyiraman_pupuk', label: 'Pompa Pupuk', color: '#8b5cf6' },
                        { key: 'mist_ruangan', label: 'Mist Ruangan', color: '#f59e0b' }
                    ];

                    const timelineSeries = [];
                    const activeMinutesCount = {
                        exhaust_fan: 0,
                        penyiraman_air: 0,
                        penyiraman_pupuk: 0,
                        mist_ruangan: 0
                    };

                    devices.forEach(dev => {
                        const intervals = [];
                        let inInterval = false;
                        let startMs = 0;
                        let prevMs = 0;

                        dataSource.forEach(log => {
                            const d = parseTimestamp(log.timestamp);
                            if (!d) return;
                            const tsMs = d.getTime();
                            const val = (log.actions && log.actions[dev.key] !== undefined) ? log.actions[dev.key] : log[dev.key];
                            const isOn = val === 1 || val === true || val === '1';

                            if (isOn) {
                                activeMinutesCount[dev.key]++;
                                if (!inInterval) {
                                    inInterval = true;
                                    startMs = tsMs;
                                }
                                prevMs = tsMs;
                            } else {
                                if (inInterval) {
                                    intervals.push({
                                        x: dev.label,
                                        y: [startMs, prevMs + 60000]
                                    });
                                    inInterval = false;
                                }
                            }
                        });

                        if (inInterval) {
                            intervals.push({
                                x: dev.label,
                                y: [startMs, prevMs + 60000]
                            });
                        }

                        timelineSeries.push({
                            name: dev.label,
                            data: intervals
                        });
                    });

                    // Render dynamic summary badges
                    if (badgesContainer) {
                        badgesContainer.innerHTML = devices.map(dev => {
                            const mins = activeMinutesCount[dev.key];
                            return `<span style="padding: 3px 8px; border-radius: 6px; background: rgba(241,245,249,0.9); border: 1px solid #e2e8f0; color: #334155;">
                                <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:${dev.color}; margin-right:5px;"></span>
                                <b>${dev.label}:</b> ${mins} mnt
                            </span>`;
                        }).join('');
                    }

                    const validTimestamps = dataSource.map(l => {
                        const d = parseTimestamp(l.timestamp);
                        return d ? d.getTime() : null;
                    }).filter(t => t !== null);

                    const minX = validTimestamps.length > 0 ? Math.min(...validTimestamps) : undefined;
                    const maxX = validTimestamps.length > 0 ? Math.max(...validTimestamps) + 60000 : undefined;

                    const actOpt = {
                        chart: {
                            height: 250,
                            type: 'rangeBar',
                            fontFamily: 'Inter, sans-serif',
                            toolbar: { show: true, tools: { zoom: true, pan: true, download: false } }
                        },
                        plotOptions: {
                            bar: {
                                horizontal: true,
                                barHeight: '55%',
                                rangeBarGroupRows: true
                            }
                        },
                        colors: devices.map(d => d.color),
                        series: timelineSeries,
                        xaxis: {
                            type: 'datetime',
                            min: minX,
                            max: maxX,
                            labels: {
                                datetimeUTC: false,
                                style: { colors: '#64748b', fontSize: '11px' }
                            },
                            axisBorder: { show: true, color: '#e2e8f0' },
                            title: { text: 'Waktu Aktivitas (WIB)', style: { color: '#64748b', fontWeight: 500 } }
                        },
                        yaxis: {
                            labels: {
                                style: { colors: '#1e293b', fontWeight: 600, fontSize: '12px' }
                            }
                        },
                        grid: {
                            show: true,
                            borderColor: '#e2e8f0',
                            strokeDashArray: 4,
                            xaxis: { lines: { show: true } }
                        },
                        tooltip: {
                            theme: 'light',
                            custom: function(opts) {
                                const from = new Date(opts.y1);
                                const to = new Date(opts.y2);
                                const diffMin = Math.round((opts.y2 - opts.y1) / 60000);
                                const formatTime = d => {
                                    const hh = String(d.getHours()).padStart(2, '0');
                                    const mi = String(d.getMinutes()).padStart(2, '0');
                                    const dd = String(d.getDate()).padStart(2, '0');
                                    const mm = String(d.getMonth() + 1).padStart(2, '0');
                                    return `${dd}/${mm} ${hh}:${mi} WIB`;
                                };
                                return `<div style="padding: 10px 14px; font-family: Inter, sans-serif; font-size: 12px; line-height: 1.5; color: #1e293b; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1); border-radius: 8px; background: #fff;">
                                    <div style="font-weight: 700; margin-bottom: 4px; color: ${opts.w.globals.colors[opts.seriesIndex]};">
                                        [ON] ${opts.w.globals.seriesNames[opts.seriesIndex]}
                                    </div>
                                    <div><b>Mulai:</b> ${formatTime(from)}</div>
                                    <div><b>Selesai:</b> ${formatTime(to)}</div>
                                    <div><b>Durasi:</b> ${diffMin} menit</div>
                                </div>`;
                            }
                        },
                        legend: {
                            show: true,
                            position: 'top',
                            horizontalAlign: 'right',
                            markers: { radius: 12 }
                        },
                        noData: {
                            text: 'Tidak ada aktivitas aktuator aktif pada rentang waktu ini (Semua OFF)',
                            align: 'center',
                            verticalAlign: 'middle',
                            style: { color: '#94a3b8', fontSize: '13px' }
                        }
                    };

                    if (elAct._chart && silent) {
                        elAct._chart.updateOptions(actOpt, false, false);
                    } else {
                        if (elAct._chart) elAct._chart.destroy();
                        elAct._chart = new ApexCharts(elAct, actOpt);
                        elAct._chart.render();
                    }
                };

                // Helper window function for independent actuator time range change
                window.onActuatorTimeRangeChange = async (selectedPeriod) => {
                    if (selectedPeriod === 'sync') {
                        renderActuatorTimeline(cachedActuatorLogs);
                        return;
                    }
                    try {
                        const actRes = await fetch('/get-logs?period=' + selectedPeriod);
                        const actData = await actRes.json();
                        if (actData.actuator_logs && actData.actuator_logs.length > 0) {
                            renderActuatorTimeline(actData.actuator_logs);
                        } else if (actData.logs) {
                            renderActuatorTimeline(actData.logs);
                        }
                    } catch (err) {
                        console.error('Failed to fetch custom actuator range:', err);
                    }
                };

                // Check if user previously selected independent actuator range
                const actSel = document.getElementById('actuatorTimeRangeSelector');
                if (actSel && actSel.value && actSel.value !== 'sync') {
                    window.onActuatorTimeRangeChange(actSel.value);
                } else {
                    renderActuatorTimeline();
                }

            } catch (e) { console.error('Logger error:', e); }
        }

        function unlockSecretConfig() {
            const btn = document.getElementById('tabBtn-simconfig');
            if (btn.style.display === 'none') {
                btn.style.display = 'inline-block';
                switchTab('simconfig');
            } else {
                btn.style.display = 'none';
                switchTab('greenhouse');
            }
        }

        async function sendThresholdsToPLC() {
            const loader = document.getElementById('greenhouseLoader');
            loader.classList.add('active');

            const payloadSensor = {
                Suhu_Siang: parseFloat(document.getElementById('spSuhuSiang').value) || 0,
                Suhu_Malam: parseFloat(document.getElementById('spSuhuMalam').value) || 0,
                Hum_Low: parseFloat(document.getElementById('spHumLow').value) || 0,
                TDS_Sp: parseFloat(document.getElementById('spTDSSp').value) || 0,
                Soil_Temp: parseFloat(document.getElementById('spSoilTemp').value) || 0,
                Soil_moist: parseFloat(document.getElementById('spSoilMoist').value) || 0
            };

            const payloadDurasi = {
                mist_on: parseInt(document.getElementById('spMistOn').value) || 0,
                mist_off: parseInt(document.getElementById('spMistOff').value) || 0,
                murni_on: parseInt(document.getElementById('spMurniOn').value) || 0,
                murni_off: parseInt(document.getElementById('spMurniOff').value) || 0,
                nutrisi_on: parseInt(document.getElementById('spNutrisiOn').value) || 0,
                nutrisi_off: parseInt(document.getElementById('spNutrisiOff').value) || 0
            };

            const payloadNutrisi = {
                Senin: document.getElementById('spSenin').checked,
                Selasa: document.getElementById('spSelasa').checked,
                Rabu: document.getElementById('spRabu').checked,
                Kamis: document.getElementById('spKamis').checked,
                Jumat: document.getElementById('spJumat').checked,
                Sabtu: document.getElementById('spSabtu').checked,
                Minggu: document.getElementById('spMinggu').checked,
                Jam: parseInt(document.getElementById('spJamNutrisi').value) || 0
            };

            try {
                const res1 = await fetch('/setpoint/sensor', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payloadSensor)
                });
                const res2 = await fetch('/setpoint/durasi', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payloadDurasi)
                });
                const res3 = await fetch('/setpoint/nutrisi', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payloadNutrisi)
                });

                if (res1.ok && res2.ok && res3.ok) {
                    Swal.fire('Berhasil', 'Semua setpoint berhasil dikirim ke PLC via MQTT!', 'success');
                } else {
                    Swal.fire('Gagal', 'Gagal mengirim salah satu atau lebih setpoint. Periksa log backend.', 'error');
                }
            } catch (e) {
                Swal.fire('Error Jaringan', e.message, 'error');
            } finally {
                loader.classList.remove('active');
            }
        }

        /* â”€â”€ Gauge & Meter Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
        const GAUGE_CIRCUMFERENCE = 201.06; // 2 * PI * 32

        function setMetricText(id, value, unit) {
            const el = document.getElementById(id);
            if (!el) return;
            if (value === null || value === undefined || value === '' || Number.isNaN(parseFloat(value))) {
                el.innerText = '--';
                return;
            }
            const num = parseFloat(value);
            const formatted = (num % 1 !== 0) ? num.toFixed(1) : num;
            el.innerText = formatted + (unit || '');
        }

        function updateGauge(circleId, textId, value, min, max, unit, decimals = null) {
            const circle = document.getElementById(circleId);
            const textEl = document.getElementById(textId);
            const isNullish = (value === null || value === undefined || value === '' || Number.isNaN(parseFloat(value)));

            if (isNullish) {
                if (typeof gsap !== 'undefined' && textEl && textEl._gsapTarget) {
                    gsap.killTweensOf(textEl._gsapTarget);
                    textEl._gsapTarget = null;
                }
                if (textEl) textEl.innerText = '--';
                if (circle) circle.style.strokeDasharray = `0 ${GAUGE_CIRCUMFERENCE}`;
                return;
            }

            const num = parseFloat(value);
            if (textEl) {
                const formatVal = (v) => {
                    if (decimals !== null) return v.toFixed(decimals);
                    return (num % 1 !== 0) ? v.toFixed(2) : Math.round(v);
                };

                if (typeof gsap !== 'undefined') {
                    if (textEl._gsapTarget) gsap.killTweensOf(textEl._gsapTarget);
                    const parsedCur = parseFloat(textEl.innerText);
                    const startVal = Number.isNaN(parsedCur) ? num : parsedCur;
                    const targetObj = { val: startVal };
                    textEl._gsapTarget = targetObj;
                    gsap.to(targetObj, {
                        val: num,
                        duration: 1.2,
                        ease: "power2.out",
                        onUpdate: function() {
                            textEl.innerText = formatVal(targetObj.val) + (unit || '');
                        }
                    });
                } else {
                    textEl.innerText = formatVal(num) + (unit || '');
                }
            }

            if (circle) {
                const clamped = Math.min(Math.max(num, min), max);
                const percent = (clamped - min) / (max - min);
                const strokeDash = (percent * GAUGE_CIRCUMFERENCE).toFixed(1);
                circle.style.strokeDasharray = `${strokeDash} ${GAUGE_CIRCUMFERENCE}`;
            }
        }

        function updateBar(barId, value, min, max) {
            const bar = document.getElementById(barId);
            if (bar) {
                const num = parseFloat(value) || 0;
                const clamped = Math.min(Math.max(num, min), max);
                const pct = Math.round(((clamped - min) / (max - min)) * 100);
                bar.style.width = pct + '%';
            }
        }

        window.addEventListener('DOMContentLoaded', () => {
            // Render recent chats
            loadRecentChats();

            // Inisialisasi awal nilai gauge kosong hingga data live diterima
            updateGauge('cAirTemp', 'vAirTemp', null, 15, 45, '°C');
            updateGauge('cAirHumid', 'vAirHumid', null, 20, 100, '%');
            updateGauge('cLuxGauge', 'vLux', null, 0, 10000, '');
            updateGauge('cTDS', 'vTDS', null, 0, 600, '');

            // Real-time SSE push dengan fallback polling saat SSE terputus
            fetchRealTimeTelemetry();
            initTelemetrySSE();
            setInterval(() => {
                if (document.visibilityState === 'visible' && !sseConnected) {
                    fetchRealTimeTelemetry();
                }
            }, 15000);

            // Data Logger: hanya fetch saat tab Logger aktif & interval 60 detik selaras jadwal insert DB
            const isLoggerTabActive = () => {
                const el = document.getElementById('logger-tab');
                return Boolean(el && el.classList.contains('active'));
            };
            if (isLoggerTabActive()) {
                fetchAndPopulateLogs();
            }
            setInterval(() => {
                if (document.visibilityState === 'visible' && isLoggerTabActive()) {
                    fetchAndPopulateLogs(true);
                }
            }, 60000);

            document.addEventListener('visibilitychange', () => {
                if (document.visibilityState === 'visible') {
                    if (!sseConnected) {
                        fetchRealTimeTelemetry();
                    }
                    if (isLoggerTabActive() && (Date.now() - lastLogsFetchAt) >= 60000) {
                        fetchAndPopulateLogs(true);
                    }
                }
            });

            // Cuaca awal dan berkala
            fetchWeather();
            setInterval(fetchWeather, 600000);
        });

                async function fetchWeather() {
            try {
                // Gunakan lokasi tetap (Bandung) untuk Greenhouse IoT (Lebih cepat & tidak di-block AdBlocker)
                const lat = -6.9147;
                const lon = 107.6098;
                
                const res = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m,relative_humidity_2m,wind_speed_10m`);
                if (res.ok) {
                    const data = await res.json();
                    const current = data.current;
                    document.getElementById('wTemp').innerHTML = '<i data-lucide="thermometer"></i> ' + numFmt(current.temperature_2m) + '&deg;C';
                    document.getElementById('wWind').innerHTML = '<i data-lucide="wind"></i> ' + numFmt(current.wind_speed_10m) + '&nbsp;km/h';
                    document.getElementById('wHumid').innerHTML = '<i data-lucide="droplet"></i> ' + numFmt(current.relative_humidity_2m, 0) + '%';
                    if (typeof lucide !== 'undefined') lucide.createIcons();
                } else {
                    console.error("Open-Meteo Error:", res.status);
                    document.getElementById('wTemp').innerHTML = '<i data-lucide="alert-triangle"></i> Err';
                }
            } catch (e) {
                console.error("Gagal mengambil data cuaca", e);
                document.getElementById('wTemp').innerHTML = '<i data-lucide="wifi-off"></i> Err';
            }
        }

        function applyTelemetryData(data) {
            if (!data) return;

                    // Cek status koneksi PLC (online jika menerima MQTT dalam 5 menit terakhir / 300 detik)
                    const nowSec = Date.now() / 1000;
                    const lastUpdate = data.last_update || 0;
                    const isOnline = data.plc_online !== undefined ? Boolean(data.plc_online) : (lastUpdate > 0 && (nowSec - lastUpdate) < 300);
                    const plcEl = document.getElementById('plcStatus');
                    const plcText = document.getElementById('plcStatusText');

                    if (plcEl && plcText) {
                        if (isOnline) {
                            plcEl.className = 'plc-status online';
                            plcText.innerText = 'PLC Online';
                        } else {
                            plcEl.className = 'plc-status offline';
                            plcText.innerText = 'PLC Offline';
                        }
                    }

                    // Lingkungan, Cahaya & Kualitas Toren Nutrisi (-- jika PLC offline atau belum ada data)
                    if (!isOnline) {
                        updateGauge('cAirTemp', 'vAirTemp', null, 15, 45, '°C');
                        updateGauge('cAirHumid', 'vAirHumid', null, 20, 100, '%');
                        updateGauge('cLuxGauge', 'vLux', null, 0, 10000, '');
                        updateGauge('cTDS', 'vTDS', null, 0, 600, '');
                    } else {
                        updateGauge('cAirTemp', 'vAirTemp', data.air_temperature, 15, 45, '°C');
                        updateGauge('cAirHumid', 'vAirHumid', data.air_humidity, 20, 100, '%');
                        const luxVal = (data.lux !== undefined && data.lux !== null) ? Number(data.lux) : (data.solar != null ? Number(data.solar) : null);
                        updateGauge('cLuxGauge', 'vLux', luxVal, 0, 10000, '');
                        const tdsVal = (data.tds !== undefined && data.tds !== null) ? Number(data.tds) : null;
                        updateGauge('cTDS', 'vTDS', tdsVal, 0, 600, '');
                    }

                    if (typeof updateSoilCardsFromTelemetry === "function") updateSoilCardsFromTelemetry(data);

                    // Sinkronisasi Aktuator dari MQTT
                    if (data.actuators) {
                        const acts = data.actuators;
                        
                        // Update UI Toggles & Badges
                        const deviceMap = {
                            exhaust_fan: 'exhaust_fanSwitch',
                            penyiraman_air: 'penyiraman_airSwitch',
                            penyiraman_pupuk: 'penyiraman_pupukSwitch',
                            mist_ruangan: 'mist_ruanganSwitch'
                        };
                        const statusMap = {
                            exhaust_fan: { statusId: 'fanStatus', boxId: 'fanBox' },
                            penyiraman_air: { statusId: 'siramAirStatus', boxId: 'siramAirBox' },
                            penyiraman_pupuk: { statusId: 'pupukStatus', boxId: 'pupukBox' },
                            mist_ruangan: { statusId: 'mistRoomStatus', boxId: 'mistRoomBox' }
                        };

                        for (const key in deviceMap) {
                            const sw = document.getElementById(deviceMap[key]);
                            if (sw && acts[key] !== undefined) {
                                sw.checked = acts[key] === 1;
                                updateActuatorUI(statusMap[key].statusId, statusMap[key].boxId, acts[key]);
                                currentActuators[key] = acts[key];
                            }
                        }

                        // Sinkronisasi Mode (Jika berubah dari alat fisik/MQTT lain)
                        if (acts.mode && acts.mode !== 'unknown' && actuatorMode !== acts.mode) {
                            actuatorMode = acts.mode;
                            document.getElementById('btnModeAuto').classList.toggle('active', acts.mode === 'auto');
                            document.getElementById('btnModeManual').classList.toggle('active', acts.mode === 'manual');
                            
                            const gridContainer = document.getElementById('actuatorsGridContainer');
                            if (gridContainer) {
                                if (acts.mode === 'auto') gridContainer.classList.add('locked');
                                else gridContainer.classList.remove('locked');
                            }
                            
                            document.getElementById('modeDesc').innerText = acts.mode === 'auto'
                                ? 'Mode otomatis aktif. Aktuator dikontrol AI berdasarkan data sensor secara real-time.'
                                : 'Mode manual aktif. Anda bebas menyalakan/mematikan aktuator dengan sakelar berikut.';
                            
                            document.querySelectorAll('.actuator-switch').forEach(sw => sw.disabled = acts.mode === 'auto');
                        }
                    }
        }

        async function fetchRealTimeTelemetry() {
            try {
                const res = await fetch('/latest-telemetry');
                if (res.ok) {
                    const data = await res.json();
                    applyTelemetryData(data);
                }
            } catch (e) {
                console.error("Gagal mengambil telemetry real-time", e);
            }
        }

        function initTelemetrySSE() {
            if (typeof EventSource === 'undefined') return;
            if (telemetryEventSource) {
                telemetryEventSource.close();
            }
            telemetryEventSource = new EventSource('/telemetry-stream');
            telemetryEventSource.onopen = () => {
                sseConnected = true;
            };
            telemetryEventSource.onmessage = (event) => {
                try {
                    const data = JSON.parse(event.data);
                    applyTelemetryData(data);
                } catch (e) {
                    console.error("Gagal mem-parse data SSE telemetry:", e);
                }
            };
            telemetryEventSource.onerror = () => {
                sseConnected = false;
            };
        }

        /* â”€â”€â”€ MAC DOCK MAGNIFICATION LOGIC â”€â”€â”€ */
        const macDock = document.getElementById('macDock');
        const dockItems = macDock ? macDock.querySelectorAll('.dock-item') : [];
        const maxScale = 1.4;
        const proximity = 120; // Radius sensor kursor

        if (macDock && typeof gsap !== 'undefined' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            let isTicking = false;
            macDock.addEventListener('mousemove', (e) => {
                if (!isTicking) {
                    window.requestAnimationFrame(() => {
                        const mouseX = e.clientX;
                        dockItems.forEach(item => {
                            const rect = item.getBoundingClientRect();
                            const itemCenterX = rect.left + rect.width / 2;
                            const distance = Math.abs(mouseX - itemCenterX);
                            
                            let scale = 1;
                            if (distance < proximity) {
                                scale = 1 + (maxScale - 1) * Math.cos((distance / proximity) * (Math.PI / 2));
                            }
                            
                            gsap.to(item, {
                                width: 48 * scale,
                                height: 48 * scale,
                                marginBottom: (48 * scale - 48) / 2,
                                duration: 0.1,
                                ease: "power2.out"
                            });
                            
                            const svg = item.querySelector('svg');
                            if (svg) {
                                gsap.to(svg, {
                                    width: 20 * scale,
                                    height: 20 * scale,
                                    duration: 0.1
                                });
                            }
                        });
                        isTicking = false;
                    });
                    isTicking = true;
                }
            });

            macDock.addEventListener('mouseleave', () => {
                dockItems.forEach(item => {
                    gsap.to(item, {
                        width: 48,
                        height: 48,
                        marginBottom: 0,
                        duration: 0.4,
                        ease: "elastic.out(1, 0.4)"
                    });
                    const svg = item.querySelector('svg');
                    if (svg) {
                        gsap.to(svg, {
                            width: 20,
                            height: 20,
                            duration: 0.4,
                            ease: "elastic.out(1, 0.4)"
                        });
                    }
                });
            });
        }

        /* Initialize Lucide Icons */
        lucide.createIcons();

/* Dark Mode Logic */
function applyDarkMode(isDark) {
    const root = document.documentElement;
    const icon = document.getElementById('darkModeIcon');
    if (isDark) {
        root.classList.add('dark-theme');
        if(icon) icon.setAttribute('data-lucide', 'sun');
        document.querySelector('meta[name="theme-color"]')?.setAttribute('content', '#0f172a');
    } else {
        root.classList.remove('dark-theme');
        if(icon) icon.setAttribute('data-lucide', 'moon');
        document.querySelector('meta[name="theme-color"]')?.setAttribute('content', '#f4f7f2');
    }
    document.getElementById('darkModeBtn')?.setAttribute('aria-pressed', String(isDark));
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function toggleDarkMode() {
    const root = document.documentElement;
    const isDark = !root.classList.contains('dark-theme');
    localStorage.setItem('orchid_dark_mode', isDark);
    applyDarkMode(isDark);
}

// Initial Apply
if (localStorage.getItem('orchid_dark_mode') === 'true') {
    applyDarkMode(true);
}

async function testTelegramAlert() {
    Swal.fire({
        title: 'Mengirim Test…',
        text: 'Menghubungi server Telegram…',
        allowOutsideClick: false,
        didOpen: () => { Swal.showLoading(); }
    });
    try {
        const res = await fetch('/test-telegram', { method: 'POST' });
        const data = await res.json();
        if (data.status === 'success') {
            Swal.fire('Berhasil!', data.message, 'success');
        } else {
            Swal.fire('Error', data.message, 'error');
        }
    } catch (e) {
        Swal.fire('Error', 'Gagal menghubungi server.', 'error');
    }
}

// === SENSOR SOIL PERMEJA (3 CARDS + DETAIL MODAL) ===
const soilState = {
    plcOnline: false,
    meja: [
        { id: 1, nama: 'MEJA 1', mainMoisture: null, mainSuhu: null, mainPh: null, mainTimestamp: 0, history: [], sensors: [1,2,3,4].map(i => ({ id: i, nama: `SOIL ${i}`, moisture: null, suhu: null, ph: null, timestamp: 0, online: false })) },
        { id: 2, nama: 'MEJA 2', mainMoisture: null, mainSuhu: null, mainPh: null, mainTimestamp: 0, history: [], sensors: [5,6,7,8].map(i => ({ id: i, nama: `SOIL ${i}`, moisture: null, suhu: null, ph: null, timestamp: 0, online: false })) },
        { id: 3, nama: 'MEJA 3', mainMoisture: null, mainSuhu: null, mainPh: null, mainTimestamp: 0, history: [], sensors: [9,10,11,12].map(i => ({ id: i, nama: `SOIL ${i}`, moisture: null, suhu: null, ph: null, timestamp: 0, online: false })) }
    ],
    activeModalMejaId: null,
    lastFocused: null,
    hydrated1h: false
};

function calcAverage(sensors) {
    const online = sensors.filter(s => s.online);
    const count = online.length;
    if (count === 0) {
        return { moisture: null, suhu: null, ph: null, onlineCount: 0, latestTimestamp: 0, minMoisture: null, maxMoisture: null };
    }
    const mVals = online.map(s => s.moisture).filter(v => v !== null && !Number.isNaN(v));
    const sVals = online.map(s => s.suhu).filter(v => v !== null && !Number.isNaN(v));
    const pVals = online.map(s => s.ph).filter(v => v !== null && !Number.isNaN(v));
    const avgArr = arr => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null);

    return {
        moisture: avgArr(mVals),
        suhu: avgArr(sVals),
        ph: avgArr(pVals),
        onlineCount: count,
        latestTimestamp: Math.max(...online.map(s => s.timestamp || 0)),
        minMoisture: mVals.length ? Math.min(...mVals) : null,
        maxMoisture: mVals.length ? Math.max(...mVals) : null
    };
}

function renderCard(meja) {
    const card = document.getElementById(`soil-card-meja-${meja.id}`);
    if (!card) return;
    const stats = calcAverage(meja.sensors);
    const isPlcOnline = Boolean(soilState.plcOnline);
    const mVal = isPlcOnline ? (meja.mainMoisture ?? stats.moisture) : null;
    const sVal = isPlcOnline ? (meja.mainSuhu ?? stats.suhu) : null;
    const pVal = isPlcOnline ? (meja.mainPh ?? stats.ph) : null;

    card.querySelector('[data-field="avg-label"]').textContent = !isPlcOnline
        ? 'PLC Offline'
        : (stats.onlineCount > 0 ? `${stats.onlineCount}/4 sensor aktif` : ((mVal !== null || sVal !== null || pVal !== null) ? 'Data utama MQTT' : 'Menunggu data'));

    const mEl = card.querySelector('[data-field="moisture"]');
    const mUnitEl = card.querySelector('[data-field="moisture-unit"]');
    const mBarEl = card.querySelector('[data-field="moisture-bar"]');
    if (mVal !== null && !Number.isNaN(mVal)) {
        mEl.textContent = mVal.toFixed(1);
        if (mUnitEl) mUnitEl.textContent = '%';
        mBarEl.style.width = `${Math.max(0, Math.min(100, mVal))}%`;
    } else {
        mEl.textContent = '--';
        if (mUnitEl) mUnitEl.textContent = '';
        mBarEl.style.width = '0%';
    }

    const sEl = card.querySelector('[data-field="suhu"]');
    const sUnitEl = card.querySelector('[data-field="suhu-unit"]');
    if (sVal !== null && !Number.isNaN(sVal)) {
        sEl.textContent = sVal.toFixed(1);
        if (sUnitEl) sUnitEl.innerHTML = '&deg;C';
    } else {
        sEl.textContent = '--';
        if (sUnitEl) sUnitEl.textContent = '';
    }

    card.querySelector('[data-field="ph"]').textContent = (pVal !== null && !Number.isNaN(pVal)) ? pVal.toFixed(2) : '--';

    const hist = meja.history.length ? meja.history : (mVal !== null && mVal > 0 ? [mVal] : []);
    if (isPlcOnline && hist.length) {
        card.querySelector('[data-field="min"]').textContent = `${Math.round(Math.min(...hist))}%`;
        card.querySelector('[data-field="max"]').textContent = `${Math.round(Math.max(...hist))}%`;
        card.querySelector('[data-field="avg"]').textContent = `${Math.round(hist.reduce((a, b) => a + b, 0) / hist.length)}%`;
    } else {
        card.querySelector('[data-field="min"]').textContent = '--';
        card.querySelector('[data-field="max"]').textContent = '--';
        card.querySelector('[data-field="avg"]').textContent = '--';
    }

    const effTs = stats.latestTimestamp || meja.mainTimestamp || 0;
    const updEl = card.querySelector('[data-field="updated"]');
    if (!isPlcOnline) {
        updEl.textContent = 'PLC Offline';
    } else if (effTs > 0) {
        const diffSec = Math.max(0, Math.floor((Date.now() - effTs) / 1000));
        updEl.textContent = diffSec < 60 ? `Update ${diffSec} dtk lalu` : `Update ${Math.floor(diffSec / 60)} mnt lalu`;
    } else {
        updEl.textContent = 'Menunggu data';
    }
}

function renderModal(meja) {
    const titleEl = document.getElementById('soilModalTitle');
    if (!titleEl) return;
    titleEl.textContent = `Meja ${meja.id} - Detail Sensor`;
    document.querySelectorAll('[data-soil-tab]').forEach(btn => {
        const active = Number(btn.dataset.soilTab) === meja.id;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', String(active));
    });

    const miniGrid = document.getElementById('soilModalMiniGrid');
    miniGrid.innerHTML = meja.sensors.map(s => {
        if (!s.online) {
            return `<div class="soil-mini-card offline"><div class="soil-mini-title">${s.nama}</div><div class="soil-mini-offline-msg">Tidak ada data</div></div>`;
        }
        const hasM = s.moisture !== null && !Number.isNaN(s.moisture);
        const hasS = s.suhu !== null && !Number.isNaN(s.suhu);
        const hasP = s.ph !== null && !Number.isNaN(s.ph);
        const mPct = hasM ? Math.max(0, Math.min(100, s.moisture)) : 0;
        return `
            <div class="soil-mini-card">
                <div class="soil-mini-title">${s.nama}</div>
                <div>
                    <div class="soil-mini-moisture-val">${hasM ? s.moisture.toFixed(1) + '%' : '--%'}</div>
                    <div class="soil-mini-moisture-track"><div class="soil-mini-moisture-fill" style="width:${mPct}%"></div></div>
                </div>
                <div class="soil-mini-sub-row">
                    <div class="soil-mini-suhu">
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#F97316" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/></svg>
                        <span>${hasS ? s.suhu.toFixed(1) + '&deg;C' : '--&deg;C'}</span>
                    </div>
                    <div class="soil-mini-ph-val">${hasP ? 'pH ' + s.ph.toFixed(2) : 'pH --'}</div>
                </div>
            </div>
        `;
    }).join('');

    const stats = calcAverage(meja.sensors);
    const fmtCell = (val, dec) => (val !== null && val !== undefined && !Number.isNaN(val)) ? val.toFixed(dec) : '-';
    const tbody = document.getElementById('soilModalTableBody');
    tbody.innerHTML = meja.sensors.map(s => `
        <tr>
            <td>${s.nama}</td>
            <td>${s.online ? fmtCell(s.moisture, 1) : '-'}</td>
            <td>${s.online ? fmtCell(s.suhu, 1) : '-'}</td>
            <td>${s.online ? fmtCell(s.ph, 2) : '-'}</td>
        </tr>
    `).join('') + `
        <tr class="avg-row">
            <td>Rata-rata</td>
            <td>${fmtCell(stats.moisture, 1)}</td>
            <td>${fmtCell(stats.suhu, 1)}</td>
            <td>${fmtCell(stats.ph, 2)}</td>
        </tr>
        <tr class="minmax-row">
            <td>Min / Maks Moisture</td>
            <td colspan="3">${stats.minMoisture !== null ? `${stats.minMoisture.toFixed(1)}% / ${stats.maxMoisture.toFixed(1)}%` : '-'}</td>
        </tr>
    `;

    document.getElementById('soilModalUpdatedAt').textContent = stats.latestTimestamp
        ? `Update terakhir: ${new Date(stats.latestTimestamp).toLocaleTimeString('id-ID', { hour12: false })}`
        : 'Update terakhir: --:--:--';
    document.getElementById('soilModalActiveCount').textContent = `${stats.onlineCount}/${meja.sensors.length} sensor aktif`;
}

function openSoilModal(mejaId) {
    soilState.activeModalMejaId = mejaId;
    soilState.lastFocused = document.activeElement;
    const meja = soilState.meja.find(m => m.id === mejaId);
    if (!meja) return;
    renderModal(meja);
    document.getElementById('soilDetailModal')?.classList.add('is-open');
    document.body.style.overflow = 'hidden';
    document.getElementById('soilModalCloseBtn')?.focus();
}

function closeSoilModal() {
    document.getElementById('soilDetailModal')?.classList.remove('is-open');
    document.body.style.overflow = '';
    soilState.activeModalMejaId = null;
    if (soilState.lastFocused) soilState.lastFocused.focus();
}

function parseNullableNumber(val) {
    if (val === null || val === undefined || val === '') return null;
    const n = Number(val);
    return Number.isNaN(n) ? null : n;
}

function updateSoilCardsFromTelemetry(data) {
    const globalTs = data.last_update ? Number(data.last_update) * 1000 : 0;
    soilState.plcOnline = data.plc_online !== undefined
        ? Boolean(data.plc_online)
        : Boolean(globalTs > 0 && (Date.now() - globalTs) < 300000);

    [1, 2, 3].forEach(idx => {
        const src = data[`meja${idx}`];
        const meja = soilState.meja[idx - 1];
        if (!meja) return;
        if (!soilState.plcOnline || !src) {
            meja.mainMoisture = null;
            meja.mainSuhu = null;
            meja.mainPh = null;
            meja.mainTimestamp = 0;
            meja.sensors = meja.sensors.map((s, i) => ({
                id: s.id || ((idx - 1) * 4 + i + 1),
                nama: s.nama || `SOIL ${(idx - 1) * 4 + i + 1}`,
                moisture: null,
                suhu: null,
                ph: null,
                timestamp: 0,
                online: false
            }));
        } else {
            meja.mainMoisture = parseNullableNumber(src.kelembapan);
            meja.mainSuhu = parseNullableNumber(src.suhu);
            meja.mainPh = parseNullableNumber(src.ph);
            if (globalTs > 0) meja.mainTimestamp = globalTs;

            if (Array.isArray(src.sensors) && src.sensors.length === 4) {
                meja.sensors = src.sensors.map((s, i) => ({
                    id: s.id || ((idx - 1) * 4 + i + 1),
                    nama: s.nama || `SOIL ${(idx - 1) * 4 + i + 1}`,
                    moisture: parseNullableNumber(s.moisture),
                    suhu: parseNullableNumber(s.suhu),
                    ph: parseNullableNumber(s.ph),
                    timestamp: Number(s.timestamp || 0),
                    online: Boolean(s.online)
                }));
            }
            const stats = calcAverage(meja.sensors);
            const histVal = meja.mainMoisture !== null ? meja.mainMoisture : stats.moisture;
            if (histVal !== null && histVal > 0) {
                meja.history.push(histVal);
                if (meja.history.length > 60) meja.history.shift();
            }
        }
        renderCard(meja);
        if (soilState.activeModalMejaId === meja.id) renderModal(meja);
    });
}

async function hydrateSoilHistory1h() {
    if (soilState.hydrated1h) return;
    try {
        const res = await fetch('/get-logs?period=1h');
        if (!res.ok) return;
        const data = await res.json();
        const logs = Array.isArray(data.logs) ? data.logs : [];
        if (!logs.length) return;
        [1, 2, 3].forEach(idx => {
            const meja = soilState.meja[idx - 1];
            const dbHist = logs
                .map(l => l[`meja${idx}`]?.kelembapan)
                .filter(v => v !== null && v !== undefined && Number(v) > 0)
                .map(Number);
            if (dbHist.length) {
                meja.history = [...dbHist, ...meja.history].slice(-60);
                renderCard(meja);
            }
        });
        soilState.hydrated1h = true;
    } catch (e) {
        console.warn('Skip 1h soil history hydration:', e);
    }
}

document.addEventListener('click', (e) => {
    const t = e.target.closest('.log-tab-btn');
    if (!t) return;
    document.querySelectorAll('.log-tab-btn').forEach(b => b.setAttribute('aria-selected', String(b === t)));
});
document.addEventListener('keydown', (e) => {
    const tab = e.target.closest?.('[role="tab"]');
    if (!tab || !['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    const tabs = [...tab.parentElement.querySelectorAll('[role="tab"]')];
    const next = tabs[(tabs.indexOf(tab) + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
    next.focus(); next.click();
});
window.addEventListener('DOMContentLoaded', () => {
    const h = location.hash.slice(1);
    if (h && document.getElementById(h + '-tab') && h !== 'simconfig') switchTab(h);
});

function initSoilUI() {
    soilState.meja.forEach(renderCard);
    hydrateSoilHistory1h();
    document.getElementById('soilCardsGrid')?.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-open-soil-detail]');
        if (btn) openSoilModal(Number(btn.dataset.openSoilDetail));
    });
    document.getElementById('soilModalCloseBtn')?.addEventListener('click', closeSoilModal);
    document.getElementById('soilDetailModal')?.addEventListener('click', (e) => {
        if (e.target.id === 'soilDetailModal') closeSoilModal();
    });
    document.querySelectorAll('[data-soil-tab]').forEach(btn => {
        btn.addEventListener('click', () => {
            const id = Number(btn.dataset.soilTab);
            soilState.activeModalMejaId = id;
            const meja = soilState.meja.find(m => m.id === id);
            if (meja) renderModal(meja);
        });
    });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && soilState.activeModalMejaId !== null) closeSoilModal();
    });
}
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initSoilUI);
} else {
    initSoilUI();
}
