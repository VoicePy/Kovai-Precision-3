frappe.ready(() => {
	const form = document.getElementById("kp-recommender-form");
	if (!form) return;

	const applicationSelect = document.getElementById("kp-application");
	const applicationCustom = document.getElementById("kp-application-custom");
	const waterSourceSelect = document.getElementById("kp-water-source");
	const verticalHeightInput = document.getElementById("kp-vertical-height");
	const pipeLengthInput = document.getElementById("kp-pipe-length");
	const requiredFlowInput = document.getElementById("kp-required-flow");
	const heightHint = document.getElementById("kp-height-hint");
	const pipeHint = document.getElementById("kp-pipe-hint");
	const errorBox = document.getElementById("kp-error-box");
	const submitBtn = document.getElementById("kp-submit-btn");
	const btnLabel = submitBtn.querySelector(".kp-btn-label");
	const btnLoading = submitBtn.querySelector(".kp-btn-loading");

	const resultsSection = document.getElementById("kp-results-section");
	const summaryTitle = document.getElementById("kp-summary-title");
	const inputsEcho = document.getElementById("kp-inputs-echo");
	const modelBadge = document.getElementById("kp-model-badge");
	const summaryText = document.getElementById("kp-summary-text");
	const alternativesNote = document.getElementById("kp-alternatives-note");
	const pumpsList = document.getElementById("kp-pumps-list");

	const esc = (val) => frappe.utils.escape_html(String(val ?? ""));

	function updateLengthHints() {
		const h = parseFloat(verticalHeightInput.value);
		const p = parseFloat(pipeLengthInput.value);
		if (!Number.isNaN(h) && h >= 0) {
			heightHint.textContent = `Vertical lift from water level to outlet (${h} ft ≈ ${(h * 0.3048).toFixed(1)} m).`;
		}
		if (!Number.isNaN(p) && p >= 0) {
			pipeHint.textContent = `Total horizontal + vertical pipe run (${p} ft ≈ ${(p * 0.3048).toFixed(1)} m).`;
		}
	}

	applicationSelect.addEventListener("change", () => {
		const isCustom = applicationSelect.value === "__custom__";
		applicationCustom.classList.toggle("d-none", !isCustom);
		applicationCustom.required = isCustom;
		if (isCustom) {
			applicationCustom.focus();
		}
	});

	verticalHeightInput.addEventListener("input", updateLengthHints);
	pipeLengthInput.addEventListener("input", updateLengthHints);

	document.querySelectorAll(".kp-preset-btn").forEach((btn) => {
		btn.addEventListener("click", () => {
			requiredFlowInput.value = btn.dataset.flow;
		});
	});

	function setLoading(loading) {
		submitBtn.disabled = loading;
		btnLabel.classList.toggle("d-none", loading);
		btnLoading.classList.toggle("d-none", !loading);
	}

	function showError(message) {
		errorBox.textContent = message;
		errorBox.classList.remove("d-none");
	}

	function clearError() {
		errorBox.textContent = "";
		errorBox.classList.add("d-none");
	}

	function formatSpecValue(val, unit = "") {
		if (val === null || val === undefined || val === "") return "—";
		return unit ? `${esc(val)} ${esc(unit)}` : esc(val);
	}

	function renderSuitabilityPills(suitableFor) {
		if (!suitableFor) return "";
		const items = [
			{ key: "tank", label: "Tank / Sump" },
			{ key: "well", label: "Open Well" },
			{ key: "borewell", label: "Borewell" },
		];
		return items
			.filter((item) => Boolean(suitableFor[item.key]))
			.map((item) => `<span class="kp-pill kp-pill-ok">✓ ${esc(item.label)}</span>`)
			.join("");
	}

	function renderCurveTable(curve) {
		if (!Array.isArray(curve) || !curve.length) return "";
		const rows = curve
			.map(
				(pt) => `
				<tr>
					<td>${formatSpecValue(pt.head)}</td>
					<td>${formatSpecValue(pt.flow)}</td>
					<td>${pt.efficiency !== null && pt.efficiency !== undefined ? `${esc(pt.efficiency)}%` : "—"}</td>
				</tr>
			`
			)
			.join("");

		return `
			<details class="kp-curve-details">
				<summary>Performance Curve (${curve.length} points)</summary>
				<div class="table-responsive mt-2">
					<table class="table table-sm kp-curve-table">
						<thead>
							<tr>
								<th>Head</th>
								<th>Flow (LPH)</th>
								<th>Efficiency</th>
							</tr>
						</thead>
						<tbody>${rows}</tbody>
					</table>
				</div>
			</details>
		`;
	}

	function renderPumpCard(pump, index) {
		const isBest = index === 0;
		const title = pump.item_name || pump.item || pump.spec_name;
		const suitabilityHtml = renderSuitabilityPills(pump.suitable_for);

		return `
			<article class="kp-pump-card ${isBest ? "kp-pump-card-best" : ""}">
				<div class="kp-pump-head">
					<div>
						<span class="kp-rank-badge ${isBest ? "kp-rank-best" : ""}">
							${esc(pump.suitability_label || (isBest ? "Best Match" : `Option #${index + 1}`))}
						</span>
						<h3>${esc(title)}</h3>
						<div class="kp-pump-code">
							Item: <strong>${esc(pump.item || "—")}</strong> • Spec: ${esc(pump.spec_name || "—")}
						</div>
					</div>
					<a href="/installation-request" class="btn btn-sm btn-outline-primary">
						Request Installation
					</a>
				</div>

				<div class="kp-specs-grid">
					<div class="kp-spec-item">
						<span class="kp-spec-label">Motor Power</span>
						<span class="kp-spec-val">${formatSpecValue(pump.motor_power)}</span>
					</div>
					<div class="kp-spec-item">
						<span class="kp-spec-label">Pump Type</span>
						<span class="kp-spec-val">${formatSpecValue(pump.pump_type)}</span>
					</div>
					<div class="kp-spec-item">
						<span class="kp-spec-label">Max Head</span>
						<span class="kp-spec-val">${formatSpecValue(pump.maximum_head)}</span>
					</div>
					<div class="kp-spec-item">
						<span class="kp-spec-label">Max Flow</span>
						<span class="kp-spec-val">${formatSpecValue(pump.maximum_flow, "LPH")}</span>
					</div>
					<div class="kp-spec-item">
						<span class="kp-spec-label">Max Suction Lift</span>
						<span class="kp-spec-val">${formatSpecValue(pump.maximum_suction_lift)}</span>
					</div>
					<div class="kp-spec-item">
						<span class="kp-spec-label">Voltage</span>
						<span class="kp-spec-val">${formatSpecValue(pump.voltage, "V")}</span>
					</div>
				</div>

				${suitabilityHtml ? `<div class="kp-pills-row">${suitabilityHtml}</div>` : ""}

				${
					pump.reasoning
						? `<div class="kp-reasoning"><strong>Why this pump fits:</strong> ${esc(pump.reasoning)}</div>`
						: ""
				}
				${
					pump.caveats
						? `<div class="kp-caveats"><strong>Note:</strong> ${esc(pump.caveats)}</div>`
						: ""
				}

				${renderCurveTable(pump.performance_curve)}
			</article>
		`;
	}

	function renderResults(data) {
		const recommended = data.recommended_pumps || [];
		const inputs = data.inputs || {};

		summaryTitle.textContent = data.has_suitable_pump
			? `Recommended Pumps (${recommended.length})`
			: "No Exact Match Found";

		inputsEcho.textContent =
			`${inputs.application || ""} • ${inputs.water_source || ""} • ` +
			`Height: ${inputs.vertical_height ?? 0} ft • Pipe: ${inputs.pipe_length ?? 0} ft • ` +
			`Flow: ${inputs.required_flow ?? 0} LPH`;

		if (data.model) {
			modelBadge.textContent = `Gemini AI (${data.model})`;
			modelBadge.classList.remove("d-none");
		} else {
			modelBadge.classList.add("d-none");
		}

		summaryText.textContent = data.summary || "";

		if (data.alternatives_note) {
			alternativesNote.textContent = data.alternatives_note;
			alternativesNote.classList.remove("d-none");
		} else {
			alternativesNote.classList.add("d-none");
		}

		if (recommended.length) {
			pumpsList.innerHTML = recommended.map((p, idx) => renderPumpCard(p, idx)).join("");
		} else {
			pumpsList.innerHTML = `
				<div class="kp-empty-state">
					<p class="mb-2">No matching pumps were returned from the current catalog.</p>
					<small class="text-muted">
						Evaluated ${esc(data.pumps_evaluated ?? 0)} specification(s). Try adjusting your flow or head requirements, or contact Kovai Precision for a custom selection.
					</small>
				</div>
			`;
		}

		resultsSection.classList.remove("d-none");
		resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
	}

	form.addEventListener("submit", (event) => {
		event.preventDefault();
		clearError();

		const application =
			applicationSelect.value === "__custom__"
				? applicationCustom.value.trim()
				: applicationSelect.value;
		const waterSource = waterSourceSelect.value;
		const verticalHeight = parseFloat(verticalHeightInput.value);
		const pipeLength = parseFloat(pipeLengthInput.value);
		const requiredFlow = parseFloat(requiredFlowInput.value);

		if (!application) {
			showError("Please specify your application.");
			return;
		}
		if (Number.isNaN(verticalHeight) || verticalHeight < 0) {
			showError("Please enter a valid vertical height (0 or greater).");
			return;
		}
		if (Number.isNaN(pipeLength) || pipeLength < 0) {
			showError("Please enter a valid pipe length (0 or greater).");
			return;
		}
		if (Number.isNaN(requiredFlow) || requiredFlow <= 0) {
			showError("Please enter a required flow rate greater than 0 LPH.");
			return;
		}

		setLoading(true);
		frappe.call({
			method: "kovaiprecision.recommender.recommend_pump",
			args: {
				application,
				water_source: waterSource,
				vertical_height: verticalHeight,
				pipe_length: pipeLength,
				required_flow: requiredFlow,
			},
			callback(r) {
				setLoading(false);
				if (r && r.message) {
					renderResults(r.message);
				} else {
					showError("No response received from the pump recommender service.");
				}
			},
			error(err) {
				setLoading(false);
				let message = "Unable to generate pump recommendation right now.";
				if (err && err._server_messages) {
					try {
						const msgs = JSON.parse(err._server_messages);
						const first = JSON.parse(msgs[0]);
						if (first && first.message) {
							message = first.message;
						}
					} catch (_e) {
						// fallback to default message
					}
				}
				showError(message);
			},
		});
	});
});
