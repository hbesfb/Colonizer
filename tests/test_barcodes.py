import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from datetime import datetime
from flask import Flask, g

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
	sys.path.insert(0, REPO_ROOT)

from settings import settings


def _load_isolated_modules(config_path):
	"""Load barcodeparser and admin route modules without triggering webdaemon/__init__.py."""
	settings.set_path(config_path)
	assert settings.load(), f"Failed to load temp settings from {config_path}"

	# Clear any cached stub/real modules for clean isolated load
	for mod_name in ['webdaemon.routes.admin', 'webdaemon.routes', 'webdaemon.barcodeparser', 'webdaemon']:
		sys.modules.pop(mod_name, None)

	pkg = types.ModuleType('webdaemon')
	pkg.__path__ = [os.path.join(REPO_ROOT, 'webdaemon')]
	sys.modules['webdaemon'] = pkg

	bp_spec = importlib.util.spec_from_file_location(
		'webdaemon.barcodeparser',
		os.path.join(REPO_ROOT, 'webdaemon', 'barcodeparser.py'),
	)
	barcodeparser_mod = importlib.util.module_from_spec(bp_spec)
	sys.modules['webdaemon.barcodeparser'] = barcodeparser_mod
	bp_spec.loader.exec_module(barcodeparser_mod)

	routes_pkg = types.ModuleType('webdaemon.routes')
	routes_pkg.__path__ = [os.path.join(REPO_ROOT, 'webdaemon', 'routes')]
	sys.modules['webdaemon.routes'] = routes_pkg

	admin_spec = importlib.util.spec_from_file_location(
		'webdaemon.routes.admin',
		os.path.join(REPO_ROOT, 'webdaemon', 'routes', 'admin.py'),
	)
	admin_mod = importlib.util.module_from_spec(admin_spec)
	sys.modules['webdaemon.routes.admin'] = admin_mod
	admin_spec.loader.exec_module(admin_mod)

	return barcodeparser_mod, admin_mod


class BarcodeSettingsTestCase(unittest.TestCase):

	def setUp(self):
		self.tmpdir = tempfile.TemporaryDirectory()
		self.config_path = os.path.join(self.tmpdir.name, 'default.json')
		shutil.copyfile(os.path.join(REPO_ROOT, 'config', 'default.json'), self.config_path)
		self.barcodeparser, self.admin = _load_isolated_modules(self.config_path)

		self.app = Flask(
			__name__,
			template_folder=os.path.join(REPO_ROOT, 'webdaemon', 'templates'),
			static_folder=os.path.join(REPO_ROOT, 'webdaemon', 'static'),
		)
		self.is_admin = True

		@self.app.before_request
		def _inject_globals():
			g.isAdmin = self.is_admin
			g.version = '2.3.0'
			g.testserver = True
			g.timeout = 3600
			g.username = 'admin' if self.is_admin else 'operator'
			g.status = {'camera': True, 'sql': True, 'storage': True}

		self.app.register_blueprint(self.admin.blueprint)
		self.client = self.app.test_client()

	def tearDown(self):
		settings._observer.unschedule_all()
		self.tmpdir.cleanup()

	def test_default_patterns_parsing(self):
		Decoder = self.barcodeparser.Decoder

		# Batch patterns
		for batch_str in ['ABC1234567', 'ABCD12345678-1', 'MK991234567']:
			res = Decoder.parse_detailed(batch_str)
			self.assertTrue(res['matched'], f"Expected match for {batch_str}")
			self.assertEqual(res['matched_category'], 'batch')
			self.assertEqual(res['parsed']['batch'], batch_str)

		# Location pattern
		loc_res = Decoder.parse_detailed('loc:Room_A-1')
		self.assertTrue(loc_res['matched'])
		self.assertEqual(loc_res['matched_category'], 'location')
		self.assertEqual(loc_res['parsed']['location'], 'Room_A-1')

		# Settleplate 2-digit year pattern
		sp1 = '12345678901234567826123100123456789012345678'
		sp1_res = Decoder.parse_detailed(sp1)
		self.assertTrue(sp1_res['matched'])
		self.assertEqual(sp1_res['matched_category'], 'settleplate')
		self.assertEqual(sp1_res['matched_index'], 0)
		self.assertEqual(sp1_res['parsed']['serial'], sp1)
		self.assertEqual(sp1_res['parsed']['lot'], '1234567890')
		self.assertEqual(sp1_res['parsed']['year'], '2026')
		self.assertEqual(sp1_res['parsed']['month'], '12')
		self.assertEqual(sp1_res['parsed']['day'], '31')
		self.assertNotIn('expire', sp1_res['parsed'])

		live_sp1 = Decoder.parse_input(sp1)
		self.assertIsNotNone(live_sp1)
		self.assertEqual(live_sp1['expire'], datetime(2026, 12, 31))

		# Settleplate 4-digit year + stripped spaces
		sp2_raw = '001 123456789020270515ABCDEFGHI'
		sp2_res = Decoder.parse_detailed(sp2_raw)
		self.assertTrue(sp2_res['matched'])
		self.assertEqual(sp2_res['cleaned_input'], '001123456789020270515ABCDEFGHI')
		self.assertEqual(sp2_res['matched_category'], 'settleplate')
		self.assertEqual(sp2_res['matched_index'], 2)
		self.assertEqual(sp2_res['parsed']['serial'], '001123456789020270515ABCDEFGHI')
		self.assertEqual(sp2_res['parsed']['lot'], '1234567890')
		self.assertEqual(sp2_res['parsed']['year'], '2027')
		self.assertEqual(sp2_res['parsed']['month'], '05')
		self.assertEqual(sp2_res['parsed']['day'], '15')
		self.assertNotIn('expire', sp2_res['parsed'])

	def test_invalid_date_unnamed_groups_and_bad_syntax(self):
		Decoder = self.barcodeparser.Decoder

		# Invalid calendar date (month 13) -> returns expire_error without raising ValueError
		bad_date = '12345678901234567826133100123456789012345678'
		res = Decoder.parse_detailed(bad_date)
		self.assertTrue(res['matched'])
		self.assertIsNotNone(res['expire_error'])
		self.assertNotIn('expire', res['parsed'])

		# Pattern with no named groups -> matched=False, matched_empty_groups=True, warning
		res_empty = Decoder.parse_detailed(
			'TEST123',
			regex_config={'batch': [r'^TEST\d+$'], 'location': [], 'settleplate': []},
		)
		self.assertFalse(res_empty['matched'])
		self.assertTrue(res_empty['matched_empty_groups'])
		self.assertTrue(any('named capture groups' in w for w in res_empty['warnings']))

		# Broken regex syntax + valid fallback -> pattern_errors populated, valid category still works
		res_bad_syntax = Decoder.parse_detailed(
			'loc:CleanRoom1',
			regex_config={
				'batch': [r'^(?P<batch>[unclosed'],
				'location': [r'^loc:(?P<location>.+)$'],
				'settleplate': [],
			},
		)
		self.assertEqual(len(res_bad_syntax['pattern_errors']), 1)
		self.assertEqual(res_bad_syntax['pattern_errors'][0]['category'], 'batch')
		self.assertTrue(res_bad_syntax['matched'])
		self.assertEqual(res_bad_syntax['parsed']['location'], 'CleanRoom1')

	def test_admin_access_and_page_rendering(self):
		# Non-admin denied
		self.is_admin = False
		self.assertEqual(self.client.get('/admin/barcodes').status_code, 404)
		self.assertEqual(
			self.client.post('/admin/barcodes/test', json={'barcode': 'ABC1234567'}).status_code,
			403,
		)
		self.assertEqual(
			self.client.post('/admin/barcodes/save', json={'regex': {}}).status_code,
			403,
		)

		# Admin allowed and page contains expected elements
		self.is_admin = True
		resp = self.client.get('/admin/barcodes')
		self.assertEqual(resp.status_code, 200)
		html = resp.get_data(as_text=True)
		self.assertIn('/admin/barcodes', html)
		self.assertIn('id="barcode-test-input"', html)
		self.assertIn('id="regex-list-batch"', html)
		self.assertIn('id="regex-list-location"', html)
		self.assertIn('id="regex-list-settleplate"', html)
		self.assertIn('Registered Fields', html)
		self.assertIn('Simple Regex Tutorial', html)

	def test_draft_test_and_save_workflow(self):
		Decoder = self.barcodeparser.Decoder

		# Draft test endpoint evaluates unsaved regexes without modifying live Decoder
		draft = {
			'batch': [r'^CUSTOM-(?P<batch>\d{4})$'],
			'location': list(settings['regex']['location']),
			'settleplate': list(settings['regex']['settleplate']),
		}
		test_resp = self.client.post('/admin/barcodes/test', json={'barcode': 'CUSTOM-9876', 'regex': draft})
		self.assertEqual(test_resp.status_code, 200)
		data = test_resp.get_json()
		self.assertTrue(data['matched'])
		self.assertEqual(data['matched_category'], 'batch')
		self.assertEqual(data['parsed']['batch'], '9876')
		self.assertIsNone(Decoder.parse_input('CUSTOM-9876'))

		# Save rejects invalid regex with 400 and leaves file intact
		with open(self.config_path, 'r') as f:
			before_disk = f.read()

		bad_save = self.client.post(
			'/admin/barcodes/save',
			json={'regex': {'batch': [r'^(?P<batch>[broken'], 'location': [], 'settleplate': []}},
		)
		self.assertEqual(bad_save.status_code, 400)
		bad_json = bad_save.get_json()
		self.assertFalse(bad_json['ok'])
		self.assertEqual(len(bad_json['pattern_errors']), 1)

		with open(self.config_path, 'r') as f:
			self.assertEqual(f.read(), before_disk)

		# Valid save writes config + backup, preserves user regex, and updates live Decoder immediately
		orig_user_regex = list(settings['regex']['user'])
		save_resp = self.client.post('/admin/barcodes/save', json={'regex': draft})
		self.assertEqual(save_resp.status_code, 200)
		save_json = save_resp.get_json()
		self.assertTrue(save_json['ok'])
		self.assertEqual(save_json['saved_file'], 'default.json')

		backup_path = os.path.join(self.tmpdir.name, 'backup', save_json['backup_file'])
		self.assertTrue(os.path.exists(backup_path))

		with open(self.config_path, 'r') as f:
			saved_disk = json.load(f)
		self.assertEqual(saved_disk['regex']['user'], orig_user_regex)
		self.assertEqual(saved_disk['regex']['batch'], draft['batch'])

		# Live Decoder updated immediately without waiting for file watcher
		live_parsed = Decoder.parse_input('CUSTOM-9876')
		self.assertEqual(live_parsed, {'batch': '9876'})
		user_parsed = Decoder.parse_input('user:alice')
		self.assertEqual(user_parsed, {'user': 'alice'})


if __name__ == '__main__':
	unittest.main(verbosity=2)
