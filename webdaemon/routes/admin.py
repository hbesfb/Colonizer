import os
from flask import Blueprint, render_template, g, abort, request, jsonify
from settings import settings
from webdaemon.barcodeparser import Decoder, EDITABLE_CATEGORIES

blueprint = Blueprint("admin", __name__, url_prefix="/admin")


@blueprint.route('/settings', methods=['GET'])
def admin_settings():
	if not g.isAdmin:
		abort(404)

	return render_template('settings.html', settings=settings.data)#, form=form)


@blueprint.route('/barcodes', methods=['GET'])
def admin_barcodes():
	if not g.isAdmin:
		abort(404)

	regex_settings = settings['regex']
	regex_config = {cat: list(regex_settings.get(cat, [])) for cat in EDITABLE_CATEGORIES}
	user_regex = list(regex_settings.get('user', []))
	return render_template('barcodes.html', regex_config=regex_config, user_regex=user_regex)


@blueprint.route('/barcodes/test', methods=['POST'])
def admin_barcodes_test():
	if not g.isAdmin:
		return jsonify({'error': 'Admin access required'}), 403

	payload = request.get_json(silent=True) or {}
	barcode = payload.get('barcode', '')
	if not isinstance(barcode, str):
		return jsonify({'error': 'barcode must be a string'}), 400

	raw_regex = payload.get('regex')
	draft_regex = None
	if raw_regex is not None:
		if not isinstance(raw_regex, dict):
			return jsonify({'error': 'regex must be an object'}), 400
		draft_regex = {cat: raw_regex.get(cat, []) for cat in EDITABLE_CATEGORIES}

	return jsonify(Decoder.parse_detailed(barcode, regex_config=draft_regex))


@blueprint.route('/barcodes/save', methods=['POST'])
def admin_barcodes_save():
	if not g.isAdmin:
		return jsonify({'error': 'Admin access required'}), 403

	payload = request.get_json(silent=True) or {}
	incoming = payload.get('regex')
	if not isinstance(incoming, dict):
		return jsonify({'ok': False, 'error': 'Invalid request payload: expected regex object.'}), 400

	cleaned, errors, warnings = Decoder.validate_regex_config(incoming, categories=EDITABLE_CATEGORIES)
	if errors:
		return jsonify({
			'ok': False,
			'error': 'Invalid regular expression(s). Fix highlighted errors before saving.',
			'pattern_errors': errors,
		}), 400

	updated_regex = dict(settings['regex'])
	for cat in EDITABLE_CATEGORIES:
		updated_regex[cat] = cleaned[cat]
	settings['regex'] = updated_regex
	backup_path = settings.save()
	Decoder.update_regexp()

	# NOTE (k8s): the config file lives on the container's ephemeral filesystem,
	# so saved changes only affect the running pod and are lost on restart.
	# For persistent changes in k8s, update config/kubernetes.json in git and
	# redeploy; this UI save is only durable on the Pi deployment.
	is_k8s = os.environ.get('SETTLEPLATE_CONFIG') == 'kubernetes'

	return jsonify({
		'ok': True,
		'regex': {cat: updated_regex[cat] for cat in EDITABLE_CATEGORIES},
		'warnings': warnings,
		'saved_file': os.path.basename(settings._filepath),
		'backup_file': os.path.basename(backup_path),
		'ephemeral': is_k8s,
		'notice': ('Settings saved to the running container only; changes will be '
				   'lost on pod restart. Update config/kubernetes.json in git for '
				   'a persistent change.') if is_k8s else None,
	})
