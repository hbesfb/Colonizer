import os
import secrets
import json
import re
from datetime import date
from threading import Timer
# use try-except in at import in case watchdog is not installed
# (as is the case in k8s)
try:
	from watchdog.observers import Observer
	from watchdog.events import FileSystemEvent, FileSystemEventHandler
except ImportError:
	Observer = None
	FileSystemEvent = object
	FileSystemEventHandler = object

class Settings(FileSystemEventHandler):
	def __init__(self):
		self._data = {}
		self._listeners = []
		self._changed = False
		self._logger = None
		# observer for config file changes — Disable watchdog for Kubernetes
		config_file = os.environ.get('SETTLEPLATE_CONFIG', 'default')
		is_k8s = (config_file == "kubernetes")
		self._reload_delay = 0.2

		# Only start watchdog if not k8s and watchdog is installed
		if not is_k8s and Observer is not None:
			self._observer = Observer()
			self._observer.start()
		else:
			self._observer = None

	def init(self, filename: str, logger = None):
		if logger is not None:
			self._logger = logger
		self.set_path(os.path.join('./config',f'{filename}.json'))
		return self.load()

	def __getitem__(self, name: str) -> dict:
		return self._data[name]
	
	def __setitem__(self, name: str, value) -> None:
		self._data[name] = value
		self._changed = True

	def set_path(self, filepath: str):
		self._filepath = os.path.realpath(filepath)
		# monitor file for changes - scheduling disabled for k8s
		if self._observer:
			self._observer.unschedule_all()
			self._observer.schedule(self, path=os.path.dirname(self._filepath))

	@property
	def data(self):
		return self._data.copy()
	
	def _substitute_db_env_vars(self, obj):
		"""
		Recursively substitute environment variables in the format ${VAR_NAME} picked from the db dict object
		"""
		if isinstance(obj, dict):
			return {key: self._substitute_db_env_vars(value) for key, value in obj.items()}
		elif isinstance(obj, str):
		# Find all ${VAR_NAME} patterns and replace them
			def replace_env_var(match):
				env_var = match.group(1)
				env_value = os.environ.get(env_var)
				if env_value is None:
					if self._logger:
						self._logger.warning(f"Environment variable '{env_var}' not found, keeping original placeholder text value {env_var}")
					return match.group(0)  # Return original ${VAR_NAME} if not found
				return env_value
			
			# Replace ${VAR_NAME} patterns
			return re.sub(r'\$\{([^}]+)\}', replace_env_var, obj)
		else:
			return obj  # Handle any other types (numbers, booleans, etc. eg port : 8000 an integer)

	def load(self, filepath: str = ''):
		if filepath == '':
			filepath = self._filepath
		# load file
		try:
			with open(filepath,'r') as f:
				raw_data = json.load(f)

			# Substitute environment variables
			self._data = self._substitute_db_env_vars(raw_data)

			if self._logger:
				self._logger.info(f"Settings loaded from {filepath}")
			# call listeners
			for func in self._listeners: func()
			return True
		except Exception as e:
			if self._logger:
				self._logger.info(f"Error loading settings from {filepath}: {str(e)}")
			return False

	def save(self):
<<<<<<< HEAD
		# do not trigger event on this change
		# make save() safe; temporarily disable file watching so that saving
		# the settings does not trigger an automatic reload.
		if self._observer:
			self._observer.stop()
		with open(self._filepath,'w') as f:
			json.dump(self._data, f, indent=3)
		if self._observer:
			self._observer.start()
=======
		# pause directory watch during self-write (stopping Observer thread prevents restart)
		if isinstance(self._reloader, Timer) and self._reloader.is_alive():
			self._reloader.cancel()
		config_dir = os.path.dirname(self._filepath)
		backup_dir = os.path.join(config_dir, 'backup')
		stem, ext = os.path.splitext(os.path.basename(self._filepath))
		backup_path = os.path.join(backup_dir, f"{stem}_{date.today().isoformat()}{ext}")

		self._observer.unschedule_all()
		try:
			with open(self._filepath, 'w') as f:
				json.dump(self._data, f, indent=3)
			os.makedirs(backup_dir, exist_ok=True)
			with open(backup_path, 'w') as f:
				json.dump(self._data, f, indent=3)
			self._changed = False
		finally:
			self._observer.schedule(self, path=config_dir)
		return backup_path
>>>>>>> upstream/master
	
	def on_modified(self, event: FileSystemEvent) -> None:
		# Disable reload events for k8s
		if not self._observer:
			return
		if event.src_path != self._filepath:
			return
		if type(self._reloader) is Timer:
			if self._reloader.is_alive():
				return
		self._reloader = Timer(self._reload_delay, self.load)
		self._reloader.daemon = True
		self._reloader.start()

	# Add and remove functions from the list of listeners.
	def addListener(self,func):
		if func in self._listeners: return
		self._listeners.append(func)
	def removeListener(self,func):
		if func not in self._listeners: return
		self._listeners.remove(func)

settings = Settings()

# Note: this is not used by k8s deployed Colonizer, there we use AD authentication 
# for the local admin we use local_admin_login in webdaemon/routes/users.py.
def user_validator(username, password):
	user_min = settings['general']['user_min']
	user_max = settings['general']['user_max']

	if username == 'admin':
		if password == settings['general']['adminpwd']:
			return True, ''
		else:
			return False, 'Wrong password'
	elif user_min <= len(username) <= user_max:
		return True, ''
	else:
		return False, 'Invalid username'

def get_secret():
	"""
	Retrieve or generate a stable secret key based on environment.
	This key will be used to sign session cookies.
	"""
	config_file = os.environ.get('SETTLEPLATE_CONFIG', 'default')
	is_k8s = (config_file == "kubernetes")

	if is_k8s:
		secret = os.environ.get('SESSION_COOKIE_SECRET_KEY')
		if not secret:
			raise RuntimeError("SESSION_COOKIE_SECRET_KEY not set — cannot start App in Kubernetes")
		return secret

	# Local dev: same filename/location as before
	secret_file = os.path.join(os.path.dirname(__file__), 'secret.key')
	if os.path.exists(secret_file):
		with open(secret_file, 'r') as f:
			return f.readline()

	new_secret = secrets.token_hex(16)
	with open(secret_file, 'w') as f:
		f.write(new_secret)
	return new_secret