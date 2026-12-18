const STEPS = {
	1: {
		title: "Step 1: Sensor Crop",
		instructions: "Remove the diffuser ring and leave the stage empty. Capture uses the full sensor with the ring LEDs to center and crop the imaging circle.",
		endpoint: "/calibrate/crop",
		section: "_default",
		showTarget: false,
	},
	2: {
		title: "Step 2: Diffuser & White Balance",
		instructions: "Insert the diffuser ring on the empty stage, then confirm below. Locates the inner diffuser circle and calibrates ring-LED white balance.",
		endpoint: "/calibrate/diffuser",
		section: "settleplate",
		showTarget: false,
	},
	3: {
		title: "Step 3: Settleplate Exposure",
		instructions: "Keep the diffuser installed and insert a settleplate (agar jar). Detects the inner agar circle and adjusts exposure to the target brightness.",
		endpoint: "/calibrate/settleplate",
		section: "settleplate",
		showTarget: true,
		defaultTarget: 25,
	},
	4: {
		title: "Step 4: White Paper (Plate)",
		instructions: "Remove the diffuser ring and place a rectangular piece of white paper on the stage. Calibrates top-light white balance and exposure.",
		endpoint: "/calibrate/plate",
		section: "plate",
		showTarget: true,
		defaultTarget: 90,
	},
	5: {
		title: "Step 5: Review & Save",
		instructions: "Review the previous and newly calibrated parameters in the summary table. Saving updates the active configuration and creates a dated backup in config/backup/.",
		endpoint: null,
		section: "all",
		showTarget: false,
	},
};

const wizardState = {
	currentStep: 1,
	completed: {},
	results: {},
	images: {},
	oldSettings: {},
	oldExplicit: {},
	busy: false,
	saved: false,
};

function escapeHtml(val) {
	return String(val)
		.replace(/&/g, "&amp;")
		.replace(/</g, "&lt;")
		.replace(/>/g, "&gt;")
		.replace(/"/g, "&quot;");
}

function formatRawValue(v) {
	if (v === undefined || v === null) {
		return "";
	}
	if (Array.isArray(v)) {
		return "[" + v.join(", ") + "]";
	}
	return String(v);
}

function formatValue(v) {
	if (v === undefined) {
		return '<span class="text-muted">-</span>';
	}
	return `<code>${escapeHtml(formatRawValue(v))}</code>`;
}

function setError(msg) {
	if (msg) {
		$("#cal-error").text(msg).slideDown();
	} else {
		$("#cal-error").hide().text("");
	}
}

function setSuccess(msg) {
	if (msg) {
		$("#cal-success").html(msg).slideDown();
	} else {
		$("#cal-success").hide().text("");
	}
}

function setBusy(busy) {
	wizardState.busy = busy;
	if (busy) {
		$("#camera").addClass("imageview-loading");
		$("#camera-placeholder").hide();
		$("#btn-run").prop("disabled", true);
		$("#btn-back").prop("disabled", true);
		$("#btn-next").prop("disabled", true);
		$("#btn-save").prop("disabled", true);
		$("#btn-restart").prop("disabled", true);
	} else {
		$("#camera").removeClass("imageview-loading");
		updateControls();
	}
}

function renderImage(dataUri) {
	if (dataUri) {
		$("#camera-placeholder").hide();
		$("#camera-img").attr("src", dataUri).show();
		$("#imagezoom").attr("src", dataUri);
	} else {
		$("#camera-img").hide().attr("src", "");
		$("#imagezoom").attr("src", "");
		$("#camera-placeholder").show();
	}
}

function renderResultsRows(settingsObj, metricsObj) {
	const $tbody = $("#cal-results tbody").empty();
	if (!settingsObj && !metricsObj) {
		$tbody.append('<tr><td class="text-muted">Click <strong>Run Step</strong> to capture and analyze.</td></tr>');
		return;
	}
	if (settingsObj && Object.keys(settingsObj).length > 0) {
		$tbody.append('<tr class="table-subheader"><td colspan="2"><strong>Settings</strong></td></tr>');
		for (const [k, v] of Object.entries(settingsObj)) {
			$tbody.append(`<tr><td><code>${escapeHtml(k)}</code></td><td class="text-right">${formatValue(v)}</td></tr>`);
		}
	}
	if (metricsObj && Object.keys(metricsObj).length > 0) {
		$tbody.append('<tr class="table-subheader"><td colspan="2"><strong>Diagnostics</strong></td></tr>');
		for (const [k, v] of Object.entries(metricsObj)) {
			$tbody.append(`<tr><td>${escapeHtml(k)}</td><td class="text-right">${escapeHtml(formatRawValue(v))}</td></tr>`);
		}
	}
}

function renderSummary(pending, oldSettings, oldExplicit) {
	const $tbody = $("#cal-review-table tbody").empty();
	const sections = ["_default", "settleplate", "plate"];
	let hasAny = false;
	for (const sec of sections) {
		const secData = pending[sec];
		if (!secData || Object.keys(secData).length === 0) {
			continue;
		}
		hasAny = true;
		const secOld = (oldSettings && oldSettings[sec]) || {};
		const explicitKeys = (oldExplicit && oldExplicit[sec]) || [];
		$tbody.append(`<tr class="table-subheader"><td colspan="3"><strong>[${escapeHtml(sec)}]</strong></td></tr>`);
		for (const [k, newVal] of Object.entries(secData)) {
			const hasOld = Object.prototype.hasOwnProperty.call(secOld, k);
			const oldVal = hasOld ? secOld[k] : undefined;
			const inheritedTag = (hasOld && sec !== "_default" && !explicitKeys.includes(k))
				? ' <span class="text-muted small">(default)</span>'
				: "";
			const changed = !hasOld || formatRawValue(newVal) !== formatRawValue(oldVal);
			const newClass = changed ? "font-weight-bold text-success" : "";
			$tbody.append(
				`<tr>` +
				`<td><code>${escapeHtml(k)}</code></td>` +
				`<td class="text-right">${formatValue(oldVal)}${inheritedTag}</td>` +
				`<td class="text-right ${newClass}">${formatValue(newVal)}</td>` +
				`</tr>`
			);
		}
	}
	if (!hasAny) {
		$tbody.append('<tr><td colspan="3" class="text-muted">No pending calibration settings in session.</td></tr>');
	}
}

function updateStepper() {
	$("#wizard-steps .nav-link").each(function () {
		const s = Number($(this).data("step"));
		const isDone = Boolean(wizardState.completed[s]);
		const maxReachable = Math.max(1, ...Object.keys(wizardState.completed).map(Number).map((n) => n + 1));
		$(this).removeClass("active disabled btn-success");
		if (s === wizardState.currentStep) {
			$(this).addClass("active");
		} else if (s > maxReachable && !isDone) {
			$(this).addClass("disabled");
		}
		const labels = {
			1: "1. Sensor Crop",
			2: "2. Diffuser & WB",
			3: "3. Settleplate",
			4: "4. White Paper",
			5: "5. Save",
		};
		$(this).html(isDone && s < 5 ? `${labels[s]} &#10003;` : labels[s]);
	});
}

function updateControls() {
	const s = wizardState.currentStep;
	const cfg = STEPS[s];
	const done = Boolean(wizardState.completed[s]);

	$("#btn-back").prop("disabled", wizardState.busy || s === 1);

	if (s < 5) {
		$("#btn-run").show().prop("disabled", wizardState.busy).text(done ? "Re-run Step" : "Run Step");
		$("#btn-next").show().prop("disabled", wizardState.busy || !done);
		$("#btn-save").hide();
		$("#btn-restart").hide();
	} else {
		$("#btn-run").hide();
		$("#btn-next").hide();
		$("#btn-save").show().prop("disabled", wizardState.busy || wizardState.saved);
		$("#btn-restart").show().prop("disabled", wizardState.busy);
	}

	if (cfg.showTarget) {
		$("#target-brightness").val(cfg.defaultTarget);
		$("#target-brightness-group").show();
	} else {
		$("#target-brightness-group").hide();
	}
}

function showStep(step) {
	wizardState.currentStep = step;
	const cfg = STEPS[step];
	setError(null);
	if (step < 5) {
		setSuccess(null);
	}

	$("#step-title").text(cfg.title);
	$("#step-instructions").text(cfg.instructions);
	$("#step-target-badge").text(cfg.section);

	updateStepper();
	updateControls();

	if (step < 5) {
		$("#review-panel").hide();
		$("#results-card").show();
		$("#photo-panel").addClass("d-flex").show();
		const res = wizardState.results[step];
		renderResultsRows(res ? res.settings : null, res ? res.metrics : null);
		renderImage(wizardState.images[step] || null);
	} else {
		$("#results-card").hide();
		$("#photo-panel").removeClass("d-flex").hide();
		renderImage(null);
		$("#review-panel").show();
		$.getJSON("/calibrate/data")
			.done(function (data) {
				wizardState.oldSettings = data.old || {};
				wizardState.oldExplicit = data.old_explicit || {};
				renderSummary(data.pending || {}, wizardState.oldSettings, wizardState.oldExplicit);
			})
			.fail(function () {
				setError("Failed to load calibration summary.");
			});
	}
}

function runCurrentStep() {
	const s = wizardState.currentStep;
	const cfg = STEPS[s];
	if (!cfg.endpoint || wizardState.busy) {
		return;
	}

	setError(null);
	setSuccess(null);
	setBusy(true);

	let payload = null;
	if (cfg.showTarget) {
		const pct = parseFloat($("#target-brightness").val());
		payload = JSON.stringify({ target_brightness: isNaN(pct) ? cfg.defaultTarget / 100.0 : pct / 100.0 });
	}

	$.ajax({
		type: "POST",
		url: cfg.endpoint,
		contentType: "application/json; charset=utf-8",
		data: payload,
		dataType: "json",
	})
		.done(function (data) {
			if (!data.ok) {
				setError(data.error || "Calibration step failed.");
				return;
			}
			wizardState.completed[s] = true;
			wizardState.saved = false;
			wizardState.results[s] = { settings: data.settings, metrics: data.metrics };
			wizardState.images[s] = data.image;
			renderResultsRows(data.settings, data.metrics);
			renderImage(data.image);
			updateStepper();
		})
		.fail(function (xhr) {
			let msg = "Calibration request failed.";
			if (xhr.responseJSON && xhr.responseJSON.error) {
				msg = xhr.responseJSON.error;
			}
			setError(msg);
		})
		.always(function () {
			setBusy(false);
		});
}

function saveCalibration() {
	if (wizardState.busy) {
		return;
	}
	setError(null);
	setBusy(true);

	$.ajax({
		type: "POST",
		url: "/calibrate/save",
		dataType: "json",
	})
		.done(function (data) {
			if (!data.ok) {
				setError(data.error || "Failed to save settings.");
				return;
			}
			wizardState.saved = true;
			setSuccess(
				`<strong>Saved!</strong> Written to <code>${escapeHtml(data.saved_file)}</code> (backup: <code>backup/${escapeHtml(data.backup_file)}</code>).` +
				(data.ephemeral
					? `<div class="alert alert-warning mt-2 mb-0 py-2"><strong>Note:</strong> ${escapeHtml(data.notice)}</div>`
					: "")
			);
			renderSummary(data.saved || {}, wizardState.oldSettings, wizardState.oldExplicit);
		})
		.fail(function (xhr) {
			let msg = "Failed to save calibration settings.";
			if (xhr.responseJSON && xhr.responseJSON.error) {
				msg = xhr.responseJSON.error;
			}
			setError(msg);
		})
		.always(function () {
			setBusy(false);
		});
}

function restartWizard() {
	if (wizardState.busy) {
		return;
	}
	$.post("/calibrate/reset").always(function () {
		wizardState.completed = {};
		wizardState.results = {};
		wizardState.images = {};
		wizardState.oldSettings = {};
		wizardState.oldExplicit = {};
		wizardState.saved = false;
		setSuccess(null);
		showStep(1);
	});
}

$(document).ready(function () {
	$("#btn-run").on("click", runCurrentStep);
	$("#btn-next").on("click", function () {
		if (wizardState.currentStep < 5 && wizardState.completed[wizardState.currentStep]) {
			showStep(wizardState.currentStep + 1);
		}
	});
	$("#btn-back").on("click", function () {
		if (wizardState.currentStep > 1) {
			showStep(wizardState.currentStep - 1);
		}
	});
	$("#btn-save").on("click", saveCalibration);
	$("#btn-restart").on("click", restartWizard);

	$("#wizard-steps .nav-link").on("click", function (e) {
		e.preventDefault();
		if (wizardState.busy || $(this).hasClass("disabled")) {
			return;
		}
		const target = Number($(this).data("step"));
		showStep(target);
	});

	$("#camera-img").on("click", function () {
		if ($(this).attr("src")) {
			$("#imagemodal").modal("show");
		}
	});

	showStep(1);
});
