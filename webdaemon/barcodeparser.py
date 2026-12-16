import re
from datetime import datetime
from settings import settings

CATEGORY_ORDER = ['user', 'batch', 'location', 'settleplate']
EDITABLE_CATEGORIES = ['batch', 'location', 'settleplate']
CATEGORY_FIELDS = {
	'user': {'required': ['user'], 'optional': []},
	'batch': {'required': ['batch'], 'optional': []},
	'location': {'required': ['location'], 'optional': []},
	'settleplate': {'required': ['serial'], 'optional': ['lot', 'year', 'month', 'day']},
}


class _BarcodeParser():

	def __init__(self):
		# setup logging
		#self.logger = generate_logger("DAEMON")
		# compile regexp
		self.regex_patterns = []
		self.string_pattern = re.compile(r"[^\w:\-_]")
		self.update_regexp()
		settings.addListener(self.update_regexp)

	def clean_text(self, text):
		"""Strip characters disallowed by the barcode parser before matching."""
		return self.string_pattern.sub('', text or '')

	def update_regexp(self):
		self.regex_patterns.clear()
<<<<<<< HEAD
		for pattern in ['batch', 'location', 'settleplate']:
			for regex in settings['regex'][pattern]:
=======
		regex_settings = settings['regex']
		for pattern in CATEGORY_ORDER:
			for regex in regex_settings.get(pattern, []):
>>>>>>> upstream/master
				#self.logger.debug("Compiling {p}: r'{r}'".format(p=pattern,r=regex))
				self.regex_patterns.append(re.compile(regex))

	def _inspect_pattern_groups(self, category, index, raw_pattern, group_names):
		"""Return non-blocking warnings about missing or partial named capture groups."""
		warnings = []
		if not group_names:
			warnings.append(
				f"{category} #{index + 1}: pattern '{raw_pattern}' has no named capture groups "
				f"((?P<name>...)); matches will be ignored by the parser."
			)
			return warnings

		expected = CATEGORY_FIELDS.get(category, {})
		for req in expected.get('required', []):
			if req not in group_names:
				warnings.append(
					f"{category} #{index + 1}: missing recommended named group '(?P<{req}>...)'."
				)

		if category == 'settleplate':
			date_groups = {'year', 'month', 'day'}
			present_date = date_groups.intersection(group_names)
			if present_date and len(present_date) < 3:
				missing_date = sorted(date_groups - present_date)
				warnings.append(
					f"{category} #{index + 1}: has {sorted(present_date)} without {missing_date}; "
					f"all three (year, month, day) are needed for the expiry date."
				)
		return warnings

	def validate_regex_config(self, regex_dict, categories=None):
		"""Validate pattern lists for syntax and expected named groups.

		Returns (cleaned, errors, warnings).
		"""
		target_categories = categories if categories is not None else EDITABLE_CATEGORIES
		cleaned = {}
		errors = []
		warnings = []

		for cat in target_categories:
			raw_list = regex_dict.get(cat, [])
			if not isinstance(raw_list, list):
				errors.append({
					'category': cat,
					'index': 0,
					'pattern': '',
					'error': f"Expected a list of regex patterns for '{cat}'.",
				})
				cleaned[cat] = []
				continue

			cat_patterns = []
			for idx, raw_pattern in enumerate(raw_list):
				if not isinstance(raw_pattern, str):
					errors.append({
						'category': cat,
						'index': idx,
						'pattern': str(raw_pattern),
						'error': 'Pattern must be a string.',
					})
					continue
				if raw_pattern == '':
					continue
				cat_patterns.append(raw_pattern)
				try:
					compiled = re.compile(raw_pattern)
				except re.error as exc:
					errors.append({
						'category': cat,
						'index': idx,
						'pattern': raw_pattern,
						'error': str(exc),
					})
					continue
				warnings.extend(
					self._inspect_pattern_groups(cat, idx, raw_pattern, set(compiled.groupindex.keys()))
				)
			cleaned[cat] = cat_patterns

		return cleaned, errors, warnings

	def parse_input(self, text):
<<<<<<< HEAD
		# clean the text
		text = self.string_pattern.sub('', text)
=======
		# clean text
		text = self.clean_text(text)
>>>>>>> upstream/master
		params = None
		for pattern in self.regex_patterns:
			result = pattern.search(text)
			if(result):
				params = result.groupdict()
				#self.logger.debug('Scanned: %s '%params)
				break

		# if no match, ignore text
		if not params:
			#self.logger.error('Not recognized: "%s"'%text)
			return None
		# process expire date
		if all([k in params for k in ['year', 'month', 'day']]):
			if len(params['year']) == 2:
				params['year'] = '20' + params['year']
			params['expire'] = datetime(int(params['year']), int(params['month']), int(params['day']))
		# return result
		return params

	def parse_detailed(self, text, regex_config=None):
		"""Parse barcode text against draft or active regexes and return full diagnostics."""
		raw_input = text if isinstance(text, str) else ('' if text is None else str(text))
		cleaned_input = self.clean_text(raw_input)

		active_regex = settings['regex']
		effective_config = {}
		for cat in CATEGORY_ORDER:
			if regex_config is not None and cat in regex_config:
				effective_config[cat] = regex_config.get(cat) or []
			else:
				effective_config[cat] = active_regex.get(cat, [])

		compiled_entries = []
		pattern_errors = []
		for cat in CATEGORY_ORDER:
			raw_list = effective_config.get(cat, [])
			if not isinstance(raw_list, list):
				pattern_errors.append({
					'category': cat,
					'index': 0,
					'pattern': '',
					'error': f"Expected a list of regex patterns for '{cat}'.",
				})
				continue
			for idx, raw_pattern in enumerate(raw_list):
				if not isinstance(raw_pattern, str) or raw_pattern == '':
					continue
				try:
					compiled = re.compile(raw_pattern)
					compiled_entries.append((cat, idx, raw_pattern, compiled))
				except re.error as exc:
					pattern_errors.append({
						'category': cat,
						'index': idx,
						'pattern': raw_pattern,
						'error': str(exc),
					})

		matched = False
		matched_empty_groups = False
		matched_category = None
		matched_index = None
		matched_pattern = None
		parsed = {}
		expire_error = None
		warnings = []

		for cat, idx, raw_pattern, compiled in compiled_entries:
			result = compiled.search(cleaned_input)
			if result:
				matched_category = cat
				matched_index = idx
				matched_pattern = raw_pattern
				params = result.groupdict()
				if not params:
					matched_empty_groups = True
					warnings.append(
						f"Matched {cat} #{idx + 1} ('{raw_pattern}'), but it defines no named capture groups "
						f"((?P<name>...)); the live parser ignores matches without named groups."
					)
				else:
					matched = True
					warnings.extend(
						self._inspect_pattern_groups(cat, idx, raw_pattern, set(params.keys()))
					)
					if all(k in params for k in ['year', 'month', 'day']):
						if len(params['year']) == 2:
							params['year'] = '20' + params['year']
						try:
							datetime(int(params['year']), int(params['month']), int(params['day']))
						except ValueError as exc:
							expire_error = str(exc)
					parsed = params
				break

		return {
			'raw_input': raw_input,
			'cleaned_input': cleaned_input,
			'matched': matched,
			'matched_empty_groups': matched_empty_groups,
			'matched_category': matched_category,
			'matched_index': matched_index,
			'matched_pattern': matched_pattern,
			'parsed': parsed,
			'expire_error': expire_error,
			'warnings': warnings,
			'pattern_errors': pattern_errors,
		}


Decoder = _BarcodeParser()