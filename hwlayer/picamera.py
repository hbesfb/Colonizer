from hwlayer.hwlog import logging
import time
from io import BytesIO
from picamera2 import Picamera2
Picamera2.set_logging(level=logging.WARNING, output=None)
logging.getLogger('picamera2').setLevel(logging.WARNING)
from libcamera import Transform
try:
	from libcamera import controls
	EXPOSURE_TIME_MODE_MANUAL = controls.ExposureTimeModeEnum.Manual
	ANALOGUE_GAIN_MODE_MANUAL = controls.AnalogueGainModeEnum.Manual
except (ImportError, AttributeError):
	EXPOSURE_TIME_MODE_MANUAL = 1
	ANALOGUE_GAIN_MODE_MANUAL = 1
from hwlayer.base import BaseCamera

class PiHQCamera2(BaseCamera):
	def __init__(self):
		self.timeout = 180 # seconds
		self._logger = logging.getLogger('PiHQCamera')
		self._logger.setLevel('DEBUG')
		self._logger.info('Initializing camera')
		self._cam = Picamera2()
		self._config = self._cam.create_still_configuration(
			main={'format':'RGB888'},
			lores={'size':(512,512),'format':'YUV420'},
			buffer_count=2
		)
		self._config['controls'].update({
			'ExposureTimeMode': EXPOSURE_TIME_MODE_MANUAL,
			'AnalogueGainMode': ANALOGUE_GAIN_MODE_MANUAL,
			'AnalogueGain': 1.0,
		})
		self._cam.configure(self._config)
		self._last_active = 0
		self._config_changed = True
		self._control_changed = True
		self._needs_sync = True
		self._last_crop = None
		self._last_flip = None
		self.rotation = 0
		super().__init__()
		
	def ready_cam(self):
		restarted = False
		# check if configuration changed
		if self._config_changed:
			self._logger.debug('Config changed')
			self._stop_cam()
			self._cam.configure(self._config)
			self._config_changed = False
			self._needs_sync = True
			restarted = True
		if not self._cam.started:
			self._cam.start()
			self._needs_sync = True
			restarted = True
		if self._control_changed or restarted:
			self._logger.debug('Control changed')
			self._cam.set_controls(self._config['controls'])
			self._control_changed = False
			self._needs_sync = True
		self._last_active = time.time()

	def _stop_cam(self):
		# turn off camera
		if self._cam.started:
			self._cam.stop()
	
	def update(self):
		if self._cam.started and time.time() - self._last_active > self.timeout:
			self._logger.info('Stopping camera after inactivty')
			self._stop_cam()
	
	def isReady(self):
		return self._cam.started

	def _get_request(self):
		self.ready_cam()
		if not self._needs_sync:
			return self._cam.capture_request()

		target_exp = self._config['controls'].get('ExposureTime')
		target_gain = self._config['controls'].get('AnalogueGain')
		target_wb = self._config['controls'].get('ColourGains')
		self._logger.debug(f"Syncing camera to exp={target_exp}, gain={target_gain}, wb={target_wb}")

		req = None
		m_exp = m_gain = m_wb = None
		for i in range(15):
			req = self._cam.capture_request()
			meta = req.get_metadata()
			m_exp = meta.get('ExposureTime')
			m_gain = meta.get('AnalogueGain')
			m_wb = meta.get('ColourGains')

			exp_ok = (target_exp is None) or (m_exp is not None and abs(m_exp - target_exp) <= max(1000, target_exp * 0.05))
			gain_ok = (target_gain is None) or (m_gain is not None and abs(m_gain - target_gain) <= max(0.2, target_gain * 0.05))
			wb_ok = (target_wb is None) or (
				m_wb is not None
				and len(m_wb) == 2
				and abs(m_wb[0] - target_wb[0]) <= max(0.02, target_wb[0] * 0.02)
				and abs(m_wb[1] - target_wb[1]) <= max(0.02, target_wb[1] * 0.02)
			)

			if exp_ok and gain_ok and wb_ok:
				self._logger.debug(f"Sync achieved in {i+1} frames (exp={m_exp}, gain={m_gain}, wb={m_wb})")
				self._needs_sync = False
				return req
			req.release()

		self._logger.warning(f"Sync reached frame limit; returning latest frame (exp={m_exp}, gain={m_gain}, wb={m_wb})")
		self._needs_sync = False
		return req
	
	def capture_array(self):
		self._logger.info(f"Capturing image {self._config['main']['size']}")
		req = self._get_request()
		image = req.make_array('main')
		req.release()
		if self.rotation:
			pass
			#image = np.rot90(np.copy(image,order='C'), k=self.rotation, axes=(0,1))
		return image

	def capture_jpeg(self):
		self._logger.info(f"Capturing image {self._config['main']['size']}")
		req = self._get_request()
		stream = BytesIO()
		req.save('main', stream, format='jpeg')
		req.release()
		return stream.getbuffer().tobytes()

	def set_exposure(self, exp):
		if exp is None:
			return
		exp = int(exp)
		if self._config['controls'].get('ExposureTime') != exp:
			self._config['controls']['ExposureTimeMode'] = EXPOSURE_TIME_MODE_MANUAL
			self._config['controls']['ExposureTime'] = exp
			self._logger.debug(f"Setting exposure to {exp}")
			self._control_changed = True

	def set_gain(self, gain):
		if gain is None:
			return
		gain = float(gain)
		if self._config['controls'].get('AnalogueGain') != gain:
			self._config['controls']['AnalogueGainMode'] = ANALOGUE_GAIN_MODE_MANUAL
			self._config['controls']['AnalogueGain'] = gain
			self._logger.debug(f"Setting gain to {gain}")
			self._control_changed = True

	def set_whitebalance(self, wb_red, wb_blue):
		if wb_red is None or wb_blue is None:
			return
		wb = (float(wb_red), float(wb_blue))
		if self._config['controls'].get('ColourGains') != wb or self._config['controls'].get('AwbEnable') is not False:
			self._config['controls']['AwbEnable'] = False
			self._config['controls']['ColourGains'] = wb
			self._logger.debug(f"Setting white balance to {wb[0]:0.2f} 1.00 {wb[1]:0.2f}")
			self._control_changed = True
	
	def set_flip(self, horizontal=False, vertical=False):
		flip_key = (bool(horizontal), bool(vertical))
		if flip_key != self._last_flip:
			self._logger.debug(f"Setting flip to {flip_key[0]} {flip_key[1]}")
			self._config['transform'] = Transform(hflip=flip_key[0], vflip=flip_key[1])
			self._last_flip = flip_key
			self._config_changed = True
	
	def set_rotation(self, dir:str):
		if dir == "cw":
			self.rotation = 1
		elif dir == "ccw":
			self.rotation = -1
		else:
			self.rotation = 0

	def set_crop(self, crop_rect):
		if crop_rect is None:
			# reset crop area to default
			crop_rect = self._cam.camera_properties['PixelArrayActiveAreas'][0]
		x_offset, y_offset, width, height = (int(v) for v in crop_rect)
		scaler_crop = (x_offset, y_offset, width, height)
		if scaler_crop != self._last_crop:
			self._config['controls']['ScalerCrop'] = scaler_crop
			self._config['main']['size'] = (width, height)
			self._cam.align_configuration(self._config)
			self._last_crop = scaler_crop
			self._config_changed = True
		
	def set_resolution(self, resolution):
		if resolution is None:
			return
		self._config['main']['size'] = self._cam.sensor_resolution
		self._cam.align_configuration(self._config)
		self._config_changed = True
