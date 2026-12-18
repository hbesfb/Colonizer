const EDITABLE_CATEGORIES = ['batch', 'location', 'settleplate'];

const FIELD_ORDER = ['user', 'batch', 'location', 'serial', 'lot', 'year', 'month', 'day'];

let savedRegex = cloneRegexMap(typeof INITIAL_REGEX !== 'undefined' ? INITIAL_REGEX : {});
let testDebounceTimer = null;

function cloneRegexMap(obj) {
	const copy = {};
	EDITABLE_CATEGORIES.forEach(function (cat) {
		copy[cat] = Array.isArray(obj && obj[cat]) ? obj[cat].slice() : [];
	});
	return copy;
}

function collectRegexFromUI() {
	const result = {};
	EDITABLE_CATEGORIES.forEach(function (cat) {
		const list = [];
		$(`#regex-list-${cat} .regex-input`).each(function () {
			list.push($(this).val());
		});
		result[cat] = list;
	});
	return result;
}

function normalizeNonEmpty(regexMap) {
	const norm = {};
	EDITABLE_CATEGORIES.forEach(function (cat) {
		norm[cat] = (regexMap[cat] || []).filter(function (p) {
			return p !== '';
		});
	});
	return norm;
}

function isDirty() {
	const current = normalizeNonEmpty(collectRegexFromUI());
	const saved = normalizeNonEmpty(savedRegex);
	for (let i = 0; i < EDITABLE_CATEGORIES.length; i++) {
		const cat = EDITABLE_CATEGORIES[i];
		if (current[cat].length !== saved[cat].length) {
			return true;
		}
		for (let j = 0; j < current[cat].length; j++) {
			if (current[cat][j] !== saved[cat][j]) {
				return true;
			}
		}
	}
	return false;
}

function updateDirtyIndicator() {
	const dirty = isDirty();
	$('#unsaved-badge').toggle(dirty);
	$('#btn-revert').prop('disabled', !dirty);
}

function hideSaveAlerts() {
	$('#save-success').hide();
	$('#save-error').hide();
	$('#save-warnings').hide();
}

function buildPatternRow(category, index, patternValue) {
	const row = $('<div>')
		.addClass('regex-row border rounded p-1 mb-2 bg-white')
		.attr('data-category', category)
		.attr('data-index', index);

	const inputGroup = $('<div>').addClass('input-group input-group-sm');

	const prepend = $('<div>').addClass('input-group-prepend');
	const indexLabel = $('<span>')
		.addClass('input-group-text text-monospace regex-index-label')
		.text(`#${index + 1}`);
	prepend.append(indexLabel);

	const input = $('<input>')
		.attr('type', 'text')
		.attr('placeholder', `Enter ${category} regex pattern, e.g. (?P<${category === 'settleplate' ? 'serial' : category}>...)`)
		.addClass('form-control text-monospace regex-input')
		.val(patternValue);

	const append = $('<div>').addClass('input-group-append');

	const matchBadge = $('<span>')
		.addClass('input-group-text bg-success text-white regex-match-badge')
		.css('display', 'none')
		.text('Matched');

	const btnUp = $('<button>')
		.attr('type', 'button')
		.attr('title', 'Move up')
		.addClass('btn btn-outline-secondary btn-move-up')
		.append($('<i>').addClass('fa fa-arrow-up'));

	const btnDown = $('<button>')
		.attr('type', 'button')
		.attr('title', 'Move down')
		.addClass('btn btn-outline-secondary btn-move-down')
		.append($('<i>').addClass('fa fa-arrow-down'));

	const btnRemove = $('<button>')
		.attr('type', 'button')
		.attr('title', 'Remove pattern')
		.addClass('btn btn-outline-danger btn-remove-regex')
		.append($('<i>').addClass('fa fa-trash'));

	append.append(matchBadge, btnUp, btnDown, btnRemove);

	const invalidFeedback = $('<div>').addClass('invalid-feedback regex-error-text');

	inputGroup.append(prepend, input, append, invalidFeedback);
	row.append(inputGroup);
	return row;
}

function renderCategoryList(category, patterns) {
	const container = $(`#regex-list-${category}`);
	container.empty();
	if (!patterns || patterns.length === 0) {
		container.append(
			$('<p>').addClass('text-muted small mb-1 empty-category-msg').text('No patterns configured. Click Add to create one.')
		);
		return;
	}
	patterns.forEach(function (pattern, idx) {
		container.append(buildPatternRow(category, idx, pattern));
	});
	refreshRowControls(category);
}

function refreshRowControls(category) {
	const rows = $(`#regex-list-${category} .regex-row`);
	const count = rows.length;
	rows.each(function (idx) {
		const row = $(this);
		row.attr('data-index', idx);
		row.find('.regex-index-label').text(`#${idx + 1}`);
		row.find('.btn-move-up').prop('disabled', idx === 0);
		row.find('.btn-move-down').prop('disabled', idx === count - 1);
	});
}

function renderAllCategories(regexMap) {
	EDITABLE_CATEGORIES.forEach(function (cat) {
		renderCategoryList(cat, regexMap[cat] || []);
	});
	updateDirtyIndicator();
}

function clearRowHighlightsAndErrors() {
	$('.regex-row').removeClass('border-success bg-light');
	$('.regex-match-badge').hide();
	$('.regex-input').removeClass('is-invalid');
	$('.regex-error-text').text('');
}

function applyPatternErrors(patternErrors) {
	if (!Array.isArray(patternErrors)) {
		return;
	}
	patternErrors.forEach(function (err) {
		const row = $(`#regex-list-${err.category} .regex-row`).eq(err.index);
		if (row.length) {
			row.find('.regex-input').addClass('is-invalid');
			row.find('.regex-error-text').text(err.error || 'Invalid regular expression');
		}
	});
}

function resetTestPanel() {
	clearRowHighlightsAndErrors();
	$('#test-status-summary').empty().append(
		$('<span>').addClass('badge badge-secondary').text('Waiting for input'),
		$('<span>').addClass('small text-muted ml-2').text('Scan or type a barcode to inspect what is parsed.')
	);
	$('#test-cleaned-wrap').hide();
	$('#test-warnings').hide().empty();
	$('#parsed-fields-wrap').hide();
	$('#parsed-fields-body').empty();
}

function renderWarningsList(container, items) {
	container.empty();
	if (!items || items.length === 0) {
		container.hide();
		return;
	}
	const list = $('<ul>').addClass('mb-0 pl-3 small');
	items.forEach(function (msg) {
		list.append($('<li>').text(msg));
	});
	container.append(list).show();
}

function renderTestResult(data) {
	clearRowHighlightsAndErrors();
	applyPatternErrors(data.pattern_errors);

	const summary = $('#test-status-summary').empty();
	if (data.matched) {
		summary.append(
			$('<span>').addClass('badge badge-success').text(`Matched: ${data.matched_category} (#${data.matched_index + 1})`)
		);
		if (data.matched_pattern) {
			summary.append(
				$('<code>').addClass('small ml-2').text(data.matched_pattern)
			);
		}
		if (EDITABLE_CATEGORIES.indexOf(data.matched_category) !== -1) {
			const matchedRow = $(`#regex-list-${data.matched_category} .regex-row`).eq(data.matched_index);
			matchedRow.addClass('border-success');
			matchedRow.find('.regex-match-badge').show();
		}
	} else if (data.matched_empty_groups) {
		summary.append(
			$('<span>').addClass('badge badge-warning').text('Matched without named groups'),
			$('<span>').addClass('small text-muted ml-2').text('Ignored because no (?P<name>...) group was defined.')
		);
	} else {
		summary.append(
			$('<span>').addClass('badge badge-danger').text('No match'),
			$('<span>').addClass('small text-muted ml-2').text('No pattern matched this barcode.')
		);
	}

	if (data.cleaned_input !== undefined && data.cleaned_input !== data.raw_input) {
		$('#test-cleaned-value').text(data.cleaned_input);
		$('#test-cleaned-wrap').show();
	} else {
		$('#test-cleaned-wrap').hide();
	}

	const testWarnings = (data.warnings || []).slice();
	if (Array.isArray(data.pattern_errors)) {
		data.pattern_errors.forEach(function (err) {
			testWarnings.push(`Syntax error in ${err.category} #${err.index + 1}: ${err.error}`);
		});
	}
	if (testWarnings.length > 0) {
		const warnAlert = $('<div>').addClass('alert alert-warning py-1 px-2 mb-0');
		const ul = $('<ul>').addClass('mb-0 pl-3 small');
		testWarnings.forEach(function (msg) {
			ul.append($('<li>').text(msg));
		});
		warnAlert.append(ul);
		$('#test-warnings').empty().append(warnAlert).show();
	} else {
		$('#test-warnings').hide().empty();
	}

	const tbody = $('#parsed-fields-body').empty();
	const parsed = data.parsed || {};
	const keys = Object.keys(parsed).sort(function (a, b) {
		const ia = FIELD_ORDER.indexOf(a);
		const ib = FIELD_ORDER.indexOf(b);
		if (ia !== -1 && ib !== -1) return ia - ib;
		if (ia !== -1) return -1;
		if (ib !== -1) return 1;
		return a.localeCompare(b);
	});

	if (keys.length > 0 || data.expire_error) {
		keys.forEach(function (key) {
			const tr = $('<tr>');
			const tdKey = $('<td>').addClass('text-monospace font-weight-bold').text(key);
			const tdVal = $('<td>').addClass('text-monospace').text(parsed[key]);
			tr.append(tdKey, tdVal);
			tbody.append(tr);
		});
		if (data.expire_error) {
			const trErr = $('<tr>').addClass('table-danger');
			trErr.append(
				$('<td>').addClass('text-monospace font-weight-bold').text('expire'),
				$('<td>').text(`Invalid date: ${data.expire_error}`)
			);
			tbody.append(trErr);
		}
		$('#parsed-fields-wrap').show();
	} else {
		$('#parsed-fields-wrap').hide();
	}
}

function runBarcodeTest() {
	const barcode = $('#barcode-test-input').val();
	if (barcode === '') {
		resetTestPanel();
		return;
	}

	$.ajax({
		type: 'POST',
		contentType: 'application/json; charset=utf-8',
		url: '/admin/barcodes/test',
		dataType: 'json',
		data: JSON.stringify({
			barcode: barcode,
			regex: collectRegexFromUI(),
		}),
		success: function (data) {
			renderTestResult(data);
		},
		error: function (xhr) {
			const msg = (xhr.responseJSON && xhr.responseJSON.error) || 'Failed to test barcode.';
			$('#test-status-summary').empty().append(
				$('<span>').addClass('badge badge-danger').text('Error'),
				$('<span>').addClass('small text-danger ml-2').text(msg)
			);
		},
	});
}

function scheduleBarcodeTest() {
	if (testDebounceTimer) {
		clearTimeout(testDebounceTimer);
	}
	testDebounceTimer = setTimeout(function () {
		if ($('#barcode-test-input').val() !== '') {
			runBarcodeTest();
		} else {
			resetTestPanel();
		}
	}, 250);
}

function saveRegex() {
	hideSaveAlerts();
	clearRowHighlightsAndErrors();

	const btn = $('#btn-save');
	btn.prop('disabled', true);

	$.ajax({
		type: 'POST',
		contentType: 'application/json; charset=utf-8',
		url: '/admin/barcodes/save',
		dataType: 'json',
		data: JSON.stringify({
			regex: collectRegexFromUI(),
		}),
		success: function (data) {
			savedRegex = cloneRegexMap(data.regex);
			renderAllCategories(savedRegex);

			const msg = `Saved regex settings to ${data.saved_file} (backup: ${data.backup_file}).`;
			$('#save-success-text').text(msg);
			$('#save-success').show();

			renderWarningsList($('#save-warnings'), data.warnings || []);

			if ($('#barcode-test-input').val() !== '') {
				runBarcodeTest();
			}
		},
		error: function (xhr) {
			const resp = xhr.responseJSON || {};
			if (resp.pattern_errors) {
				applyPatternErrors(resp.pattern_errors);
			}
			$('#save-error').text(resp.error || 'Failed to save barcode settings.').show();
		},
		complete: function () {
			btn.prop('disabled', false);
		},
	});
}

function revertRegex() {
	hideSaveAlerts();
	clearRowHighlightsAndErrors();
	renderAllCategories(savedRegex);
	if ($('#barcode-test-input').val() !== '') {
		runBarcodeTest();
	}
}

$(document).ready(function () {
	$('#nav_settings').addClass('active');

	renderAllCategories(savedRegex);
	resetTestPanel();

	$('#barcode-test-input').on('keydown', function (event) {
		if (event.key === 'Enter' || event.which === 13) {
			event.preventDefault();
			if (testDebounceTimer) {
				clearTimeout(testDebounceTimer);
			}
			runBarcodeTest();
			this.select();
		}
	});

	$('#barcode-test-input').on('input', function () {
		hideSaveAlerts();
		scheduleBarcodeTest();
	});

	$('#btn-test-barcode').on('click', function () {
		runBarcodeTest();
		$('#barcode-test-input').focus().select();
	});

	$('#btn-clear-barcode').on('click', function () {
		$('#barcode-test-input').val('').focus();
		resetTestPanel();
	});

	$('.btn-add-regex').on('click', function () {
		const category = $(this).data('category');
		const container = $(`#regex-list-${category}`);
		container.find('.empty-category-msg').remove();
		const newIndex = container.find('.regex-row').length;
		const row = buildPatternRow(category, newIndex, '');
		container.append(row);
		refreshRowControls(category);
		updateDirtyIndicator();
		hideSaveAlerts();
		row.find('.regex-input').focus();
	});

	EDITABLE_CATEGORIES.forEach(function (category) {
		const container = $(`#regex-list-${category}`);

		container.on('input', '.regex-input', function () {
			$(this).removeClass('is-invalid');
			$(this).closest('.regex-row').find('.regex-error-text').text('');
			updateDirtyIndicator();
			hideSaveAlerts();
			scheduleBarcodeTest();
		});

		container.on('click', '.btn-remove-regex', function () {
			$(this).closest('.regex-row').remove();
			if (container.find('.regex-row').length === 0) {
				container.append(
					$('<p>').addClass('text-muted small mb-1 empty-category-msg').text('No patterns configured. Click Add to create one.')
				);
			} else {
				refreshRowControls(category);
			}
			updateDirtyIndicator();
			hideSaveAlerts();
			scheduleBarcodeTest();
		});

		container.on('click', '.btn-move-up', function () {
			const row = $(this).closest('.regex-row');
			const prev = row.prev('.regex-row');
			if (prev.length) {
				row.insertBefore(prev);
				refreshRowControls(category);
				updateDirtyIndicator();
				hideSaveAlerts();
				scheduleBarcodeTest();
			}
		});

		container.on('click', '.btn-move-down', function () {
			const row = $(this).closest('.regex-row');
			const next = row.next('.regex-row');
			if (next.length) {
				row.insertAfter(next);
				refreshRowControls(category);
				updateDirtyIndicator();
				hideSaveAlerts();
				scheduleBarcodeTest();
			}
		});
	});

	$('#btn-save').on('click', saveRegex);
	$('#btn-revert').on('click', revertRegex);

	$('#barcode-test-input').focus();
});
