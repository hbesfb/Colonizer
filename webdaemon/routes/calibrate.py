import base64
import copy
import os
import cv2
import numpy as np
from flask import Blueprint, current_app, render_template, request, session, jsonify
import hwlayer.client
from webdaemon.imagetools import rotate_image, to_jpg, draw_histogram
from webdaemon.camtools import (
	estimate_next_exposure,
	compute_crop_from_ring,
	analyze_diffuser,
	analyze_settleplate_agar,
	analyze_white_paper,
)
from settings import settings

blueprint = Blueprint("calibrate", __name__, url_prefix="/calibrate")


def get_capture_settings(mode=None):
	# deepcopy so temporary calibration adjustments never mutate saved settings
	capture_settings = copy.deepcopy(settings['camera']['_default'])
	pending = session.get('capture_settings', {})
	capture_settings.update(copy.deepcopy(pending.get('_default', {})))
	if mode:
		capture_settings.update(copy.deepcopy(settings['camera'].get(mode, {})))
		capture_settings.update(copy.deepcopy(pending.get(mode, {})))
	return capture_settings


def _get_baseline_wb(mode: str) -> list:
	saved_mode = settings['camera'].get(mode, {})
	saved_def = settings['camera'].get('_default', {})
	wb = saved_mode.get('cam_wb') or saved_def.get('cam_wb') or [2.0, 2.0]
	try:
		wb_r, wb_b = float(wb[0]), float(wb[1])
		if 0.8 <= wb_r <= 5.0 and 0.8 <= wb_b <= 5.0:
			return [round(wb_r, 2), round(wb_b, 2)]
	except (TypeError, ValueError, IndexError):
		pass
	return [2.0, 2.0]


def _get_led_off():
	illum_type = settings._data.get('illumination', {}).get('type', 'neopixel')
	return False if illum_type == 'gpio' else [0, 0, 0]


def _get_led_value(kind: str):
	illum_cfg = settings._data.get('illumination', {})
	if illum_cfg.get('type') == 'gpio':
		return True
	mode_key = 'settleplate' if kind == 'ring' else 'plate'
	val = settings['camera'].get(mode_key, {}).get(f'led_{kind}')
	if not val or isinstance(val, bool):
		default_rgb = [255, 128, 32] if kind == 'ring' else [255, 112, 17]
		val = illum_cfg.get('neopixel', {}).get(f'color_{kind}', default_rgb)
	return copy.deepcopy(val)


def _encode_preview_data_uri(vis_image: np.ndarray, max_dim: int = 1200) -> str:
	h, w = vis_image.shape[:2]
	if max(h, w) > max_dim:
		scale = max_dim / float(max(h, w))
		preview = cv2.resize(vis_image, (int(round(w * scale)), int(round(h * scale))))
	else:
		preview = vis_image
	jpg_bytes = to_jpg(preview)
	encoded = base64.b64encode(jpg_bytes).decode('ascii')
	return f"data:image/jpeg;base64,{encoded}"


def _set_session_settings(section: str, updates: dict):
	cal = session.get('capture_settings')
	if not isinstance(cal, dict):
		cal = {}
	sec = cal.get(section, {})
	sec.update(copy.deepcopy(updates))
	cal[section] = sec
	session['capture_settings'] = cal
	session.modified = True
	return copy.deepcopy(sec)


def _capture_image(capture_settings: dict, apply_rotation: bool = True) -> np.ndarray:
	success, image = hwlayer.client.capture_image(capture_settings)
	if not success or not isinstance(image, np.ndarray):
		raise RuntimeError(f"Failed to capture image: {image}")
	if apply_rotation:
		image = rotate_image(image, capture_settings)
	return image


def _saturation_pct(image: np.ndarray) -> float:
	if len(image.shape) == 3:
		return float(np.mean(np.any(image >= 250, axis=2))) * 100.0
	return float(np.mean(image >= 250)) * 100.0


@blueprint.route('/', methods=['GET'])
def calibration_wizard():
	if 'capture_settings' not in session:
		session['capture_settings'] = {}
	return render_template('calibrate.html')


@blueprint.route('/reset', methods=['POST'])
def calibrate_reset():
	session['capture_settings'] = {}
	session.modified = True
	return jsonify({"ok": True})


@blueprint.route('/data', methods=['GET'])
def get_calibration_data():
	base_old = copy.deepcopy(settings['camera'].get('_default', {}))
	sp_raw = copy.deepcopy(settings['camera'].get('settleplate', {}))
	pl_raw = copy.deepcopy(settings['camera'].get('plate', {}))
	return jsonify({
		"pending": copy.deepcopy(session.get('capture_settings', {})),
		"old": {
			"_default": base_old,
			"settleplate": {**base_old, **sp_raw},
			"plate": {**base_old, **pl_raw},
		},
		"old_explicit": {
			"_default": list(base_old.keys()),
			"settleplate": list(sp_raw.keys()),
			"plate": list(pl_raw.keys()),
		},
		"current": {
			"_default": get_capture_settings(),
			"settleplate": get_capture_settings("settleplate"),
			"plate": get_capture_settings("plate"),
		},
	})


@blueprint.route('/crop', methods=['POST'])
def calibrate_crop():
	try:
		capture_settings = get_capture_settings()
		capture_settings["cam_crop"] = None
		capture_settings["led_top"] = _get_led_off()
		capture_settings["led_ring"] = _get_led_value("ring")
		capture_settings["cam_exposure"] = 12500
		capture_settings["cam_gain"] = capture_settings.get("cam_gain", 1.0)

		raw_image = None
		for attempt in range(3):
			raw_image = _capture_image(capture_settings, apply_rotation=False)
			sat_pct = _saturation_pct(raw_image)
			p995 = float(np.percentile(raw_image, 99.5))
			cur_exp = int(capture_settings["cam_exposure"])
			if attempt < 2:
				if sat_pct > 3.0 and cur_exp > 1000:
					capture_settings["cam_exposure"] = max(1000, cur_exp // 2)
					continue
				if p995 < 120.0 and cur_exp < 500000:
					capture_settings["cam_exposure"] = min(1000000, cur_exp * 2)
					continue
			break

		vis_raw = raw_image.copy()
		result = compute_crop_from_ring(
			raw_image,
			rotation=capture_settings.get("cam_rotation", "none"),
			min_radius=0.2,
			vis_image=vis_raw,
		)
		vis_rot = rotate_image(vis_raw, capture_settings)
		_set_session_settings("_default", result)

		return jsonify({
			"ok": True,
			"section": "_default",
			"settings": result,
			"metrics": {
				"exposure_us": int(capture_settings["cam_exposure"]),
				"raw_shape": [int(raw_image.shape[0]), int(raw_image.shape[1])],
			},
			"image": _encode_preview_data_uri(vis_rot),
		})
	except Exception as e:
		current_app.logger.error(f"Calibration step 1 (crop) failed: {e}")
		return jsonify({"ok": False, "error": str(e)}), 500


@blueprint.route('/diffuser', methods=['POST'])
def calibrate_diffuser():
	try:
		capture_settings = get_capture_settings("settleplate")
		capture_settings["led_top"] = _get_led_off()
		capture_settings["led_ring"] = _get_led_value("ring")
		capture_settings["cam_wb"] = [2.0, 2.0]
		capture_settings["cam_exposure"] = 12500

		image = None
		res = None
		prev_sample = None
		needs_capture = True

		# Phase 2a: adjust exposure so diffuser ring is strictly unsaturated across all channels inside [0.55, 0.85]
		for _ in range(6):
			image = _capture_image(capture_settings, apply_rotation=True)
			needs_capture = False
			cur_exp = int(capture_settings["cam_exposure"])
			res = analyze_diffuser(image, capture_settings["cam_wb"])
			peak = res["ring_peak"]
			sat_pct = res["saturation_pct"]
			if 0.55 <= peak <= 0.85 and sat_pct < 0.5:
				break
			next_exp = estimate_next_exposure(
				cur_exp, peak, 0.72,
				saturation_pct=max(sat_pct, 10.0) if sat_pct >= 0.5 else 0.0,
				prev_sample=prev_sample, min_exp=200,
			)
			if sat_pct < 0.5 and peak < 0.95:
				prev_sample = (cur_exp, peak)
			if next_exp == cur_exp:
				break
			capture_settings["cam_exposure"] = next_exp
			needs_capture = True

		# Phase 2b: converge ring-LED white balance with zero channel saturation
		for _ in range(6):
			if needs_capture:
				image = _capture_image(capture_settings, apply_rotation=True)
				res = analyze_diffuser(image, capture_settings["cam_wb"])
				needs_capture = False
			if res["saturation_pct"] >= 0.5 or res["ring_peak"] >= 0.90:
				cur_exp = int(capture_settings["cam_exposure"])
				next_exp = estimate_next_exposure(
					cur_exp, res["ring_peak"], 0.72,
					saturation_pct=max(res["saturation_pct"], 10.0), min_exp=200,
				)
				if next_exp != cur_exp:
					capture_settings["cam_exposure"] = next_exp
					needs_capture = True
					continue
			elif res["ring_peak"] < 0.35:
				cur_exp = int(capture_settings["cam_exposure"])
				next_exp = estimate_next_exposure(
					cur_exp, res["ring_peak"], 0.72,
					saturation_pct=0.0, min_exp=200,
				)
				if next_exp != cur_exp:
					capture_settings["cam_exposure"] = next_exp
					needs_capture = True
					continue
			if not res["wb_valid"]:
				break
			prev_wb = list(capture_settings["cam_wb"])
			capture_settings["cam_wb"] = res["cam_wb"]
			if res["wb_error"] < 0.02 or capture_settings["cam_wb"] == prev_wb:
				break
			needs_capture = True

		if needs_capture:
			image = _capture_image(capture_settings, apply_rotation=True)

		vis_image = image.copy()
		res = analyze_diffuser(image, capture_settings["cam_wb"], vis_image=vis_image)
		if not res["wb_valid"] or res["saturation_pct"] >= 5.0:
			cur_exp = int(capture_settings["cam_exposure"])
			rgb = res["ring_median_rgb"]
			if res["saturation_pct"] >= 5.0:
				raise ValueError(
					f"Diffuser ring remained overexposed at {cur_exp} us "
					f"(saturation {res['saturation_pct']}%, channel sat {res['channel_saturation_pct']}%, median RGB {rgb})."
				)
			if min(rgb) <= 15 and res["ring_peak"] >= 0.35:
				raise ValueError(
					f"Diffuser ring is missing one or more color channels for white balance "
					f"(median RGB {rgb} at {cur_exp} us). Check ring LED color and camera white balance."
				)
			raise ValueError(
				f"Insufficient non-saturated diffuser pixels ({res['pixel_count']}) for white balance "
				f"(ring peak {round(res['ring_peak'] * 100.0, 1)}%, saturation {res['saturation_pct']}%, median RGB {rgb})."
			)

		vis_image = draw_histogram(vis_image, source=image)

		step2_settings = {
			"crop_mask_cx": res["crop_mask_cx"],
			"crop_mask_cy": res["crop_mask_cy"],
			"crop_mask_cr": res["crop_mask_cr"],
			"cam_wb": copy.deepcopy(capture_settings["cam_wb"]),
		}
		_set_session_settings("settleplate", step2_settings)

		return jsonify({
			"ok": True,
			"section": "settleplate",
			"settings": step2_settings,
			"metrics": {
				"mean_rgb": res["mean_rgb"],
				"wb_error": res["wb_error"],
				"saturation_pct": res["saturation_pct"],
				"channel_saturation_pct": res["channel_saturation_pct"],
				"exposure_us": int(capture_settings["cam_exposure"]),
				"pixel_count": res["pixel_count"],
			},
			"image": _encode_preview_data_uri(vis_image),
		})
	except Exception as e:
		current_app.logger.error(f"Calibration step 2 (diffuser) failed: {e}")
		return jsonify({"ok": False, "error": str(e)}), 500


@blueprint.route('/settleplate', methods=['POST'])
def calibrate_settleplate():
	try:
		body = request.get_json(silent=True) or {}
		target_brightness = float(np.clip(float(body.get("target_brightness", 0.25)), 0.05, 0.85))

		capture_settings = get_capture_settings("settleplate")
		capture_settings["led_top"] = _get_led_off()
		capture_settings["led_ring"] = _get_led_value("ring")
		diffuser_cr = capture_settings.get("crop_mask_cr", 0.43)

		image = None
		res = None
		prev_sample = None
		iterations = 0
		needs_capture = True
		for it in range(6):
			iterations = it + 1
			image = _capture_image(capture_settings, apply_rotation=True)
			needs_capture = False
			cur_exp = int(capture_settings["cam_exposure"])
			res = analyze_settleplate_agar(image, max_radius=diffuser_cr)
			if abs(res["brightness"] - target_brightness) <= 0.015 and res["saturation_pct"] < 5.0:
				break
			next_exp = estimate_next_exposure(
				cur_exp, res["brightness"], target_brightness,
				saturation_pct=res["saturation_pct"], prev_sample=prev_sample,
			)
			if res["saturation_pct"] < 5.0 and res["brightness"] < 0.97:
				prev_sample = (cur_exp, res["brightness"])
			if next_exp == cur_exp:
				break
			capture_settings["cam_exposure"] = next_exp
			needs_capture = True

		if needs_capture:
			image = _capture_image(capture_settings, apply_rotation=True)

		vis_image = image.copy()
		res = analyze_settleplate_agar(image, max_radius=diffuser_cr, vis_image=vis_image)
		vis_image = draw_histogram(vis_image, source=image)
		section_settings = _set_session_settings("settleplate", {
			"cam_exposure": int(capture_settings["cam_exposure"]),
		})

		return jsonify({
			"ok": True,
			"section": "settleplate",
			"settings": section_settings,
			"metrics": {
				"agar_brightness_pct": round(res["brightness"] * 100.0, 1),
				"target_brightness_pct": round(target_brightness * 100.0, 1),
				"agar_circle": [res["agar_cx"], res["agar_cy"], res["agar_cr"]],
				"saturation_pct": res["saturation_pct"],
				"iterations": iterations,
			},
			"image": _encode_preview_data_uri(vis_image),
		})
	except Exception as e:
		current_app.logger.error(f"Calibration step 3 (settleplate) failed: {e}")
		return jsonify({"ok": False, "error": str(e)}), 500


@blueprint.route('/plate', methods=['POST'])
def calibrate_plate():
	try:
		body = request.get_json(silent=True) or {}
		target_brightness = float(np.clip(float(body.get("target_brightness", 0.90)), 0.50, 0.96))

		capture_settings = get_capture_settings("plate")
		capture_settings["led_ring"] = _get_led_off()
		capture_settings["led_top"] = _get_led_value("top")
		capture_settings["cam_wb"] = _get_baseline_wb("plate")
		max_radius = get_capture_settings().get("crop_mask_cr", 0.5)

		image = None
		res = None
		needs_capture = True

		# Phase 4a: move white paper into an unsaturated brightness band for reliable WB
		prev_sample = None
		for _ in range(4):
			image = _capture_image(capture_settings, apply_rotation=True)
			needs_capture = False
			cur_exp = int(capture_settings["cam_exposure"])
			res = analyze_white_paper(image, capture_settings["cam_wb"], max_radius=max_radius)
			level = max(res["brightness"], res["max_channel"])
			if res["wb_valid"] and 0.40 <= res["brightness"] <= 0.85:
				break
			next_exp = estimate_next_exposure(
				cur_exp, level, 0.75,
				saturation_pct=res["saturation_pct"], prev_sample=prev_sample,
			)
			if res["saturation_pct"] < 5.0 and level < 0.97:
				prev_sample = (cur_exp, level)
			if next_exp == cur_exp:
				break
			capture_settings["cam_exposure"] = next_exp
			needs_capture = True

		# Phase 4b: converge white balance gains on unsaturated paper
		for _ in range(5):
			if needs_capture:
				image = _capture_image(capture_settings, apply_rotation=True)
				res = analyze_white_paper(image, capture_settings["cam_wb"], max_radius=max_radius)
				needs_capture = False
			if res["max_channel"] >= 0.94 or res["saturation_pct"] >= 5.0:
				cur_exp = int(capture_settings["cam_exposure"])
				next_exp = estimate_next_exposure(
					cur_exp, max(res["brightness"], res["max_channel"]), 0.75,
					saturation_pct=max(res["saturation_pct"], 10.0),
				)
				if next_exp != cur_exp:
					capture_settings["cam_exposure"] = next_exp
					needs_capture = True
					continue
			if not res["wb_valid"]:
				break
			capture_settings["cam_wb"] = res["cam_wb"]
			needs_capture = True
			if res["wb_error"] < 0.02:
				break

		# Phase 4c: converge paper exposure to target brightness (default 90%)
		prev_sample = None
		for _ in range(5):
			if needs_capture:
				image = _capture_image(capture_settings, apply_rotation=True)
				res = analyze_white_paper(image, capture_settings["cam_wb"], max_radius=max_radius)
				needs_capture = False
			cur_exp = int(capture_settings["cam_exposure"])
			if abs(res["brightness"] - target_brightness) <= 0.015 and res["saturation_pct"] < 5.0:
				break
			next_exp = estimate_next_exposure(
				cur_exp, res["brightness"], target_brightness,
				saturation_pct=res["saturation_pct"], prev_sample=prev_sample,
			)
			if res["saturation_pct"] < 5.0 and res["brightness"] < 0.97:
				prev_sample = (cur_exp, res["brightness"])
			if next_exp == cur_exp:
				break
			capture_settings["cam_exposure"] = next_exp
			needs_capture = True

		if needs_capture:
			image = _capture_image(capture_settings, apply_rotation=True)

		vis_image = image.copy()
		res = analyze_white_paper(image, capture_settings["cam_wb"], max_radius=max_radius, vis_image=vis_image)
		vis_image = draw_histogram(vis_image, source=image)
		plate_settings = _set_session_settings("plate", {
			"cam_wb": copy.deepcopy(capture_settings["cam_wb"]),
			"cam_exposure": int(capture_settings["cam_exposure"]),
		})

		return jsonify({
			"ok": True,
			"section": "plate",
			"settings": plate_settings,
			"metrics": {
				"paper_brightness_pct": round(res["brightness"] * 100.0, 1),
				"target_brightness_pct": round(target_brightness * 100.0, 1),
				"mean_rgb": res["mean_rgb"],
				"wb_error": res["wb_error"],
				"saturation_pct": res["saturation_pct"],
				"rect": res["rect"],
			},
			"image": _encode_preview_data_uri(vis_image),
		})
	except Exception as e:
		current_app.logger.error(f"Calibration step 4 (plate) failed: {e}")
		return jsonify({"ok": False, "error": str(e)}), 500


@blueprint.route('/save', methods=['POST'])
def calibrate_save():
	cal = session.get('capture_settings', {})
	if not cal:
		return jsonify({"ok": False, "error": "No calibration settings in session."}), 400

	try:
		cam_cfg = copy.deepcopy(settings['camera'])
		for section, values in cal.items():
			if not isinstance(cam_cfg.get(section), dict):
				cam_cfg[section] = {}
			cam_cfg[section].update(copy.deepcopy(values))

		settings['camera'] = cam_cfg
		backup_path = settings.save()
		saved_copy = copy.deepcopy(cal)
		session['capture_settings'] = {}
		session.modified = True

		# NOTE (k8s): the config file lives on the container's ephemeral filesystem,
		# so saved calibration only affects the running pod and is lost on restart.
		# For persistent changes in k8s, update config/kubernetes.json in git and
		# redeploy; this UI save is only durable on the Pi deployment.
		is_k8s = os.environ.get('SETTLEPLATE_CONFIG') == 'kubernetes'

		return jsonify({
			"ok": True,
			"saved_file": os.path.basename(settings._filepath),
			"backup_file": os.path.basename(backup_path),
			"saved": saved_copy,
			"ephemeral": is_k8s,
			"notice": ('Calibration saved to the running container only; changes will be '
					   'lost on pod restart. Update config/kubernetes.json in git for '
					   'a persistent change.') if is_k8s else None,
		})
	except Exception as e:
		current_app.logger.error(f"Saving calibration settings failed: {e}")
		return jsonify({"ok": False, "error": str(e)}), 500
