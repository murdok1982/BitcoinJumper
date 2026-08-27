/**
 * Bitcoin-Monero Privacy Jumper UI Client.
 * Manages WebSocket synchronization, live form validations, Dirichlet preview,
 * step progress animation, and command execution.
 */

let ws = null;
let currentStep = 0;
let isRunning = false;

// DOM Elements
const torDot = document.getElementById("tor-dot");
const torStatusText = document.getElementById("tor-status-text");
const circuitIp = document.getElementById("circuit-ip");
const killswitchBanner = document.getElementById("killswitch-banner");
const killswitchReason = document.getElementById("killswitch-reason");
const btnResetKs = document.getElementById("btn-reset-ks");
const btnKillswitch = document.getElementById("btn-killswitch");

const originBtcInput = document.getElementById("origin-btc");
const amountBtcInput = document.getElementById("amount-btc");
const externalXmrInput = document.getElementById("external-xmr");
const dstInputs = document.querySelectorAll(".dst-btc-input");
const masterPwdInput = document.getElementById("master-pwd");

const btnStart = document.getElementById("btn-start-jump");
const btnPause = document.getElementById("btn-pause-jump");
const btnResume = document.getElementById("btn-resume-jump");
const btnAbort = document.getElementById("btn-abort-jump");
const btnFillDemo = document.getElementById("btn-fill-demo");
const btnPreviewDist = document.getElementById("btn-preview-dist");
const btnClearLogs = document.getElementById("btn-clear-logs");

const terminalLogs = document.getElementById("terminal-logs");
const workflowStateBadge = document.getElementById("workflow-state-badge");
const teleActiveStep = document.getElementById("tele-active-step");
const teleDelayCountdown = document.getElementById("tele-delay-countdown");
const teleXmrA = document.getElementById("tele-xmr-a");
const teleXmrFee = document.getElementById("tele-xmr-fee");
const teleXmrB = document.getElementById("tele-xmr-b");
const teleBtcFinal = document.getElementById("tele-btc-final");

const distBarsContainer = document.getElementById("dist-bars-container");
const distTextContainer = document.getElementById("dist-text-container");

// Demo addresses for quick 1-click testing
const DEMO_DATA = {
    originBtc: "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4",
    amountBtc: "0.50000000",
    externalXmr: "44AFFq5AxmUCbvYeoUMBk5eHYdrAhjv3AeALBQ7uDJqMHgYfY9bCtmYCsRFedz5xQWgffRKyK9UhM4EDUpBQSo91424CrzH",
    dstBtc: [
        "bc1q9d80d2pkwc987q9v6l7h5m4n3b2v1c0x9z8y7a",
        "bc1q8c70d2pkwc987q9v6l7h5m4n3b2v1c0x9z8y7b",
        "bc1q7b60d2pkwc987q9v6l7h5m4n3b2v1c0x9z8y7c",
        "bc1q6a50d2pkwc987q9v6l7h5m4n3b2v1c0x9z8y7d",
        "bc1q5z40d2pkwc987q9v6l7h5m4n3b2v1c0x9z8y7e",
    ]
};

// ==============================================================================
// WEBSOCKET INITIALIZATION & EVENT DISPATCHING
// ==============================================================================

function connectWebSocket() {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host || "127.0.0.1:8765";
    const wsUrl = `${protocol}//${host}/ws`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        appendLog("SUCCESS", "Conexión WebSocket establecida con el backend local.");
        checkTorStatus();
    };

    ws.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            handleIncomingEvent(msg);
        } catch (e) {
            console.error("Error parsing WS payload:", e);
        }
    };

    ws.onclose = () => {
        appendLog("WARNING", "Conexión WebSocket cerrada. Reintentando en 3s...");
        setTimeout(connectWebSocket, 3000);
    };

    ws.onerror = (err) => {
        console.error("WS Error:", err);
    };
}

function handleIncomingEvent(msg) {
    const { type, state, data, context, tor_status } = msg;

    if (state) {
        updateStateBadge(state);
    }

    switch (type) {
        case "INITIAL_STATE":
            syncFullState(msg);
            break;

        case "STEP_UPDATE":
            setActiveStep(data.step, data.description);
            appendLog("INFO", `[PASO ${data.step}] ${data.description}`);
            break;

        case "DELAY_TICK":
            teleDelayCountdown.innerText = `${data.remaining}s`;
            break;

        case "WORKFLOW_STARTED":
            isRunning = true;
            updateActionButtons("RUNNING");
            appendLog("SUCCESS", "🚀 Flujo de privacidad iniciado autónomamente.");
            break;

        case "WORKFLOW_PAUSED":
            updateActionButtons("PAUSED");
            appendLog("WARNING", "⏸ Flujo en pausa.");
            break;

        case "WORKFLOW_RESUMED":
            updateActionButtons("RUNNING");
            appendLog("INFO", "▶ Flujo reanudado.");
            break;

        case "WORKFLOW_ABORTED":
            isRunning = false;
            resetStepCards();
            updateActionButtons("IDLE");
            appendLog("CRITICAL", "⏹ Flujo abortado por el usuario.");
            break;

        case "WORKFLOW_COMPLETED":
            isRunning = false;
            setActiveStep(5, "Completado con éxito");
            document.getElementById("card-step-5").classList.add("completed");
            updateActionButtons("IDLE");
            appendLog("SUCCESS", "🎉 ¡Salto completado! Todos los fondos BTC fueron distribuidos.");
            syncContextValues(data || context);
            break;

        case "WORKFLOW_ERROR":
            isRunning = false;
            updateActionButtons("IDLE");
            appendLog("CRITICAL", `Error en el flujo: ${data.error}`);
            break;

        case "KILLSWITCH_TRIGGERED":
            handleKillswitchTrigger(data.reason);
            break;

        case "STATE_TRANSITION":
            updateStateBadge(data.to_state);
            break;
    }

    if (context) {
        syncContextValues(context);
    }
}

function syncFullState(payload) {
    if (payload.context) {
        syncContextValues(payload.context);
        updateStateBadge(payload.context.current_state);
    }
    if (payload.tor_status) {
        updateTorStatusUI(payload.tor_status);
    }
}

function syncContextValues(ctx) {
    if (!ctx) return;
    if (ctx.step2_xmr_received && ctx.step2_xmr_received !== "0.0") {
        teleXmrA.innerText = `${ctx.step2_xmr_received} XMR`;
    }
    if (ctx.step3_fee_xmr_sent && ctx.step3_fee_xmr_sent !== "0.0") {
        teleXmrFee.innerText = `${ctx.step3_fee_xmr_sent} XMR (3%)`;
    }
    if (ctx.step3_hop_xmr_sent && ctx.step3_hop_xmr_sent !== "0.0") {
        teleXmrB.innerText = `${ctx.step3_hop_xmr_sent} XMR (97%)`;
    }
    if (ctx.step4_btc_received && ctx.step4_btc_received !== "0.0") {
        teleBtcFinal.innerText = `${ctx.step4_btc_received} BTC`;
    }
    if (ctx.logs && ctx.logs.length > 0) {
        ctx.logs.forEach(l => {
            appendLog(l.level, l.message, l.timestamp);
        });
    }
}

// ==============================================================================
// STEP PROGRESS & UI STATE
// ==============================================================================

function setActiveStep(stepNum, desc) {
    currentStep = stepNum;
    teleActiveStep.innerText = `Paso ${stepNum}: ${desc || ''}`;

    for (let i = 1; i <= 5; i++) {
        const card = document.getElementById(`card-step-${i}`);
        if (!card) continue;
        if (i < stepNum) {
            card.className = "step-card completed";
        } else if (i === stepNum) {
            card.className = "step-card active";
        } else {
            card.className = "step-card";
        }
    }
}

function resetStepCards() {
    for (let i = 1; i <= 5; i++) {
        const card = document.getElementById(`card-step-${i}`);
        if (card) card.className = "step-card";
    }
    teleActiveStep.innerText = "Esperando inicio";
    teleDelayCountdown.innerText = "0.0s";
}

function updateStateBadge(state) {
    workflowStateBadge.innerText = state;
    if (state === "COMPLETED") {
        workflowStateBadge.style.color = "var(--accent-green)";
        workflowStateBadge.style.borderColor = "var(--accent-green)";
    } else if (state === "EMERGENCY_HALT") {
        workflowStateBadge.style.color = "var(--accent-red)";
        workflowStateBadge.style.borderColor = "var(--accent-red)";
    } else {
        workflowStateBadge.style.color = "var(--accent-blue)";
        workflowStateBadge.style.borderColor = "var(--accent-blue)";
    }
}

function updateActionButtons(mode) {
    if (mode === "RUNNING") {
        btnStart.classList.add("hidden");
        btnPause.classList.remove("hidden");
        btnResume.classList.add("hidden");
        btnAbort.classList.remove("hidden");
    } else if (mode === "PAUSED") {
        btnStart.classList.add("hidden");
        btnPause.classList.add("hidden");
        btnResume.classList.remove("hidden");
        btnAbort.classList.remove("hidden");
    } else {
        btnStart.classList.remove("hidden");
        btnPause.classList.add("hidden");
        btnResume.classList.add("hidden");
        btnAbort.classList.add("hidden");
    }
}

// ==============================================================================
// TOR & KILLSWITCH CONTROLS
// ==============================================================================

async function checkTorStatus() {
    try {
        const res = await fetch("/api/tor/status");
        const data = await res.json();
        updateTorStatusUI(data.tor_details, data.killswitch_active);
    } catch (e) {
        console.error("Error checking Tor:", e);
    }
}

function updateTorStatusUI(torDetails, killswitchActive) {
    if (killswitchActive) {
        handleKillswitchTrigger("Kill-Switch activo.");
        return;
    }

    if (torDetails && torDetails.tor_active) {
        torDot.className = "status-dot green";
        torStatusText.innerText = "SOCKS5 Activo";
        circuitIp.innerText = torDetails.ip || "127.0.0.1 (Tor)";
        killswitchBanner.classList.add("hidden");
    } else {
        torDot.className = "status-dot red";
        torStatusText.innerText = "Desconectado";
        circuitIp.innerText = "N/A";
    }
}

function handleKillswitchTrigger(reason) {
    torDot.className = "status-dot red";
    torStatusText.innerText = "KILL-SWITCH ACTIVADO";
    killswitchReason.innerText = reason || "Tráfico detenido.";
    killswitchBanner.classList.remove("hidden");
    updateActionButtons("IDLE");
    appendLog("CRITICAL", `🚨 KILL-SWITCH ACTIVADO: ${reason}`);
}

btnKillswitch.addEventListener("click", async () => {
    if (confirm("¿Confirmar activación inmediata del Kill-Switch de Emergencia?")) {
        await fetch("/api/tor/killswitch/trigger", { method: "POST" });
        handleKillswitchTrigger("Activado manualmente por el usuario.");
    }
});

btnResetKs.addEventListener("click", async () => {
    try {
        const res = await fetch("/api/tor/killswitch/reset", { method: "POST" });
        if (res.ok) {
            killswitchBanner.classList.add("hidden");
            appendLog("SUCCESS", "Kill-Switch desactivado tras verificar la conexión Tor.");
            checkTorStatus();
        } else {
            const err = await res.json();
            alert("No se pudo restablecer: " + (err.detail || "Tor no disponible"));
        }
    } catch (e) {
        alert("Error al restablecer Kill-Switch: " + e.message);
    }
});

// ==============================================================================
// LIVE FORM VALIDATIONS & DIRICHLET PREVIEW
// ==============================================================================

async function validateFormInputs() {
    const originBtc = originBtcInput.value.trim();
    const externalXmr = externalXmrInput.value.trim();
    const dstAddresses = Array.from(dstInputs).map(i => i.value.trim()).filter(Boolean);

    if (!originBtc && !externalXmr && dstAddresses.length === 0) return;

    try {
        const res = await fetch("/api/validate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                origin_btc_address: originBtc,
                external_xmr_address: externalXmr,
                destination_btc_addresses: dstAddresses,
            })
        });
        const data = await res.json();
        const v = data.validation;

        // Origin BTC
        const valOriginTag = document.getElementById("val-origin-btc");
        if (v.origin_btc) {
            valOriginTag.innerText = v.origin_btc.valid ? `✓ ${v.origin_btc.type}` : `✗ ${v.origin_btc.error}`;
            valOriginTag.className = v.origin_btc.valid ? "validation-tag valid" : "validation-tag invalid";
        }

        // External XMR
        const valXmrTag = document.getElementById("val-external-xmr");
        if (v.external_xmr) {
            valXmrTag.innerText = v.external_xmr.valid ? `✓ ${v.external_xmr.type}` : `✗ ${v.external_xmr.error}`;
            valXmrTag.className = v.external_xmr.valid ? "validation-tag valid" : "validation-tag invalid";
        }

        // Destinations
        if (v.destination_btc) {
            const indicators = document.querySelectorAll(".dst-val-indicator");
            v.destination_btc.forEach((dst, idx) => {
                if (indicators[idx]) {
                    indicators[idx].innerText = dst.valid ? "✓" : "✗";
                    indicators[idx].style.color = dst.valid ? "var(--accent-green)" : "var(--accent-red)";
                }
            });
        }
    } catch (e) {
        console.error("Validation error:", e);
    }
}

async function refreshDistributionPreview() {
    const amount = amountBtcInput.value || "0.10000000";
    const dstList = Array.from(dstInputs).map((inp, idx) => inp.value.trim() || `Destino_${idx + 1}`);

    try {
        const res = await fetch("/api/preview-distribution", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                total_btc: amount,
                destination_btc_addresses: dstList,
            })
        });
        if (!res.ok) return;

        const data = await res.json();
        const dist = data.distribution;
        const total = parseFloat(data.total_btc);

        distBarsContainer.innerHTML = "";
        distTextContainer.innerHTML = "";

        let idx = 1;
        for (const [addr, btcStr] of Object.entries(dist)) {
            const btcVal = parseFloat(btcStr);
            const pct = ((btcVal / total) * 100).toFixed(2);

            // Progress bar
            const bar = document.createElement("div");
            bar.className = `dist-bar dist-bar-${idx}`;
            bar.style.width = `${pct}%`;
            bar.title = `${addr}: ${btcStr} BTC (${pct}%)`;
            distBarsContainer.appendChild(bar);

            // Breakdown card
            const item = document.createElement("div");
            item.className = "dist-item";
            item.innerHTML = `<strong>#${idx}</strong><br>${pct}%<br><span style="color:var(--text-muted)">${btcStr}</span>`;
            distTextContainer.appendChild(item);

            idx++;
        }
    } catch (e) {
        console.error("Preview error:", e);
    }
}

// Auto-fill Demo Data
btnFillDemo.addEventListener("click", () => {
    originBtcInput.value = DEMO_DATA.originBtc;
    amountBtcInput.value = DEMO_DATA.amountBtc;
    externalXmrInput.value = DEMO_DATA.externalXmr;
    dstInputs.forEach((inp, idx) => {
        inp.value = DEMO_DATA.dstBtc[idx] || "";
    });
    validateFormInputs();
    refreshDistributionPreview();
    appendLog("INFO", "🧪 Datos de prueba cargados en el formulario.");
});

// Event Listeners for inputs
originBtcInput.addEventListener("input", validateFormInputs);
externalXmrInput.addEventListener("input", validateFormInputs);
dstInputs.forEach(i => i.addEventListener("input", validateFormInputs));
amountBtcInput.addEventListener("input", refreshDistributionPreview);
btnPreviewDist.addEventListener("click", refreshDistributionPreview);

// ==============================================================================
// JUMP LIFECYCLE ACTIONS
// ==============================================================================

btnStart.addEventListener("click", async () => {
    const originBtc = originBtcInput.value.trim();
    const amountBtc = amountBtcInput.value.trim();
    const externalXmr = externalXmrInput.value.trim();
    const dstAddresses = Array.from(dstInputs).map(i => i.value.trim());
    const masterPwd = masterPwdInput.value || "session_pwd";

    if (!originBtc || !amountBtc || !externalXmr || dstAddresses.some(a => !a)) {
        alert("Por favor completa la dirección de origen, el monto, la dirección XMR externa y las 5 direcciones de destino.");
        return;
    }

    try {
        const res = await fetch("/api/jump/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                origin_btc_address: originBtc,
                amount_btc: amountBtc,
                external_xmr_address: externalXmr,
                destination_btc_addresses: dstAddresses,
                master_password: masterPwd,
            })
        });

        const data = await res.json();
        if (res.ok && data.status === "ok") {
            appendLog("SUCCESS", `Sesión iniciada con ID: ${data.session_id}`);
            resetStepCards();
            setActiveStep(1, "Monitoreando depósito en dirección de origen...");
        } else {
            const errs = data.detail && data.detail.errors ? data.detail.errors.join("\n") : "Error desconocido";
            alert("Error al iniciar el salto:\n" + errs);
        }
    } catch (e) {
        alert("Error de conexión con el servidor local: " + e.message);
    }
});

btnPause.addEventListener("click", async () => {
    await fetch("/api/jump/pause", { method: "POST" });
});

btnResume.addEventListener("click", async () => {
    await fetch("/api/jump/resume", { method: "POST" });
});

btnAbort.addEventListener("click", async () => {
    if (confirm("¿Estás seguro de que deseas abortar el flujo actual?")) {
        await fetch("/api/jump/abort", { method: "POST" });
    }
});

btnClearLogs.addEventListener("click", () => {
    terminalLogs.innerHTML = "";
});

// ==============================================================================
// TERMINAL LOGGING
// ==============================================================================

function appendLog(level, message, timestamp) {
    const timeStr = timestamp
        ? new Date(timestamp * 1000).toTimeString().split(" ")[0]
        : new Date().toTimeString().split(" ")[0];

    const line = document.createElement("div");
    line.className = `log-line ${level.toLowerCase()}`;
    line.innerHTML = `
        <span class="log-time">[${timeStr}]</span>
        <span class="log-level">[${level.toUpperCase()}]</span>
        <span class="log-msg">${escapeHtml(message)}</span>
    `;
    terminalLogs.appendChild(line);
    terminalLogs.scrollTop = terminalLogs.scrollHeight;
}

function escapeHtml(text) {
    if (!text) return "";
    return text
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
}

// Initial Boot
window.addEventListener("DOMContentLoaded", () => {
    connectWebSocket();
    refreshDistributionPreview();
});
