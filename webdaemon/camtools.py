import cv2
import numpy as np

def _cast_radial_rays(
   image,
   num_rays: int,
   edge_threshold: int,
   blur_ksize: tuple,
   inward: bool,
   min_radius: float,
   max_radius: float = None,
):
   """Cast radial rays from or toward the image center and return detected edge points."""
   # convert to grayscale image if needed
   if len(image.shape) == 3:
      gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
   else:
      gray = image

   h, w = gray.shape
   ref = min(h, w)
   x0, y0 = w / 2.0, h / 2.0  # Center of image as ray origin
   r_min_px = max(0, int(round(min_radius * ref)))
   r_max_cap = max(0, int(round(max_radius * ref))) if max_radius is not None else None

   # Smooth high-frequency sensor noise
   blurred = cv2.GaussianBlur(gray, blur_ksize, 0)

   # Apply Otsu's thresholding to find optimal threshold for edge detection
   if edge_threshold == -1:
      if r_max_cap is not None and r_max_cap > 0:
         otsu_mask = np.zeros_like(blurred, dtype=np.uint8)
         cv2.circle(otsu_mask, (int(round(x0)), int(round(y0))), r_max_cap, 255, -1)
         edge_threshold, _ = cv2.threshold(blurred[otsu_mask > 0], 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
      else:
         edge_threshold, _ = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

   angles = np.linspace(0, 2 * np.pi, num_rays, endpoint=False)

   edge_points = []
   ray_origins = []

   for theta in angles:
      cos_t = np.cos(theta)
      sin_t = np.sin(theta)

      # Determine maximum radius within image boundaries along this ray
      r_limits = []
      if cos_t > 0:
         r_limits.append((w - 1 - x0) / cos_t)
      elif cos_t < 0:
         r_limits.append(-x0 / cos_t)

      if sin_t > 0:
         r_limits.append((h - 1 - y0) / sin_t)
      elif sin_t < 0:
         r_limits.append(-y0 / sin_t)

      r_bound = int(min(r_limits)) if r_limits else int(np.hypot(w, h))
      r_max = min(r_bound, r_max_cap) if r_max_cap is not None else r_bound

      # Choose ray march range and ray origin based on direction
      if inward:
         r_range = range(r_max, r_min_px - 1, -1)
         origin = (int(round(x0 + r_max * cos_t)), int(round(y0 + r_max * sin_t)))
      else:
         r_range = range(r_min_px, r_max + 1)
         origin = (int(round(x0 + r_min_px * cos_t)), int(round(y0 + r_min_px * sin_t)))

      for r in r_range:
         x = int(round(x0 + r * cos_t))
         y = int(round(y0 + r * sin_t))

         # Boundary check
         if x < 0 or x >= w or y < 0 or y >= h:
            if inward:
               continue
            else:
               break

         if blurred[y, x] >= edge_threshold:
            edge_points.append((x, y))
            ray_origins.append(origin)
            break

   points = np.array(edge_points, dtype=np.float64)
   return points, edge_points, ray_origins, h, w


def _draw_rays(vis_image, ray_origins, edge_points, inlier_indices, line_color, outlier_color, sx: float = 1.0, sy: float = 1.0):
   """Draw inlier and outlier rays and detected edge markers on vis_image."""
   ref = min(vis_image.shape[:2])
   thickness = max(1, ref // 600)
   dot_radius = max(2, thickness * 2)
   marker_size = max(4, thickness * 4)
   for i, (orig, pt) in enumerate(zip(ray_origins, edge_points)):
      o = (int(round(orig[0] * sx)), int(round(orig[1] * sy)))
      p = (int(round(pt[0] * sx)), int(round(pt[1] * sy)))
      if i in inlier_indices:
         cv2.line(vis_image, o, p, line_color, thickness)
         cv2.circle(vis_image, p, dot_radius, line_color, -1)
      else:
         cv2.line(vis_image, o, p, outlier_color, thickness)
         cv2.drawMarker(vis_image, p, outlier_color, cv2.MARKER_TILTED_CROSS, marker_size, thickness)


def _find_shape(
   image,
   fit_fn,
   residual_fn,
   min_points: int,
   shape_name: str,
   refit_fn=None,
   num_rays: int = 64,
   edge_threshold: int = -1,
   blur_ksize: tuple = (9, 9),
   inward: bool = False,
   line_color: tuple = (0, 0, 255),
   vis_image=None,
   min_radius: float = 0.4,
   max_radius: float = None,
   outlier_sigma: float = 2.5,
   max_outlier_iters: int = 10,
   outlier_color: tuple = (128, 128, 128),
):
   """Shared ray-marching shape detector with iterative MAD outlier rejection and visualization."""
   points, edge_points, ray_origins, h, w = _cast_radial_rays(
      image, num_rays, edge_threshold, blur_ksize, inward, min_radius, max_radius
   )
   if len(points) < min_points:
      raise ValueError(f"Fewer than {min_points} edge points detected; cannot fit {shape_name}.")

   ref = min(h, w)
   min_tol = max(2.0, 0.002 * ref)
   min_keep = max(min_points, (len(points) + 1) // 2)
   refit = refit_fn if refit_fn is not None else (lambda pts, _m: fit_fn(pts))

   model = fit_fn(points)
   inlier_mask = np.ones(len(points), dtype=bool)

   if outlier_sigma > 0.0 and len(points) > min_points:
      seen_masks = {inlier_mask.tobytes()}
      for _ in range(max_outlier_iters):
         residuals = residual_fn(points, model)
         r_in = residuals[inlier_mask]
         med = float(np.median(r_in))
         mad_sigma = 1.4826 * float(np.median(np.abs(r_in - med)))
         threshold = max(med + outlier_sigma * mad_sigma, min_tol)
         new_mask = residuals <= threshold
         if int(np.count_nonzero(new_mask)) < min_keep:
            order = np.argsort(residuals)
            new_mask = np.zeros(len(points), dtype=bool)
            new_mask[order[:min_keep]] = True
         mask_key = new_mask.tobytes()
         if mask_key in seen_masks:
            inlier_mask = new_mask
            break
         seen_masks.add(mask_key)
         inlier_mask = new_mask
         model = refit(points[inlier_mask], model)

   model = refit(points[inlier_mask], model)
   inlier_indices = set(np.flatnonzero(inlier_mask).tolist())

   if vis_image is not None:
      _draw_rays(
         vis_image,
         ray_origins,
         edge_points,
         inlier_indices,
         line_color,
         outlier_color,
         sx=vis_image.shape[1] / float(w),
         sy=vis_image.shape[0] / float(h),
      )
   return model, h, w


def _fit_circle(pts, _prev_model=None):
   """Algebraic least-squares circle fit returning (cx, cy, cr)."""
   # (x - cx)^2 + (y - cy)^2 = cr^2
   # Expands to: 2*cx*x + 2*cy*y + (cr^2 - cx^2 - cy^2) = x^2 + y^2
   px = pts[:, 0]
   py = pts[:, 1]
   A = np.column_stack([2 * px, 2 * py, np.ones_like(px)])
   b = px**2 + py**2
   solution, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
   c_x, c_y = solution[0], solution[1]
   c_r = np.sqrt(max(0.0, solution[2] + c_x**2 + c_y**2))
   return float(c_x), float(c_y), float(c_r)


def _circle_residuals(pts, model):
   """Radial distance residual from each point to the fitted circle."""
   cx, cy, cr = model
   return np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy) - cr)


def _fit_circle_robust(pts):
   """Robust initial circle fit selecting the lowest-median-residual 3-point hypothesis."""
   n = len(pts)
   base = _fit_circle(pts)
   if n <= 3:
      return base

   best_model = base
   best_score = float(np.median(_circle_residuals(pts, base)))
   strides = ((max(1, n // 4), max(2, n // 2)), (max(1, n // 5), max(2, (2 * n) // 5)))
   idx0 = np.arange(n)
   cands_i, cands_j, cands_k = [], [], []
   for s1, s2 in strides:
      cands_i.append(idx0)
      cands_j.append((idx0 + s1) % n)
      cands_k.append((idx0 + s2) % n)

   i = np.concatenate(cands_i)
   j = np.concatenate(cands_j)
   k = np.concatenate(cands_k)
   p1, p2, p3 = pts[i], pts[j], pts[k]
   x1, y1 = p1[:, 0], p1[:, 1]
   x2, y2 = p2[:, 0], p2[:, 1]
   x3, y3 = p3[:, 0], p3[:, 1]
   d = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
   valid = np.abs(d) > 1e-6
   if np.any(valid):
      x1, y1, x2, y2, x3, y3, d = x1[valid], y1[valid], x2[valid], y2[valid], x3[valid], y3[valid], d[valid]
      a1 = x1 * x1 + y1 * y1
      a2 = x2 * x2 + y2 * y2
      a3 = x3 * x3 + y3 * y3
      ux = (a1 * (y2 - y3) + a2 * (y3 - y1) + a3 * (y1 - y2)) / d
      uy = (a1 * (x3 - x2) + a2 * (x1 - x3) + a3 * (x2 - x1)) / d
      ur = np.hypot(x1 - ux, y1 - uy)
      res = np.abs(np.hypot(pts[None, :, 0] - ux[:, None], pts[None, :, 1] - uy[:, None]) - ur[:, None])
      scores = np.median(res, axis=1)
      best_idx = int(np.argmin(scores))
      if float(scores[best_idx]) < best_score:
         best_model = (float(ux[best_idx]), float(uy[best_idx]), float(ur[best_idx]))
   return best_model


def find_circle(
   image,
   num_rays: int = 64,
   edge_threshold: int = -1,
   blur_ksize: tuple = (9, 9),
   inward: bool = False,
   line_color: tuple = (0, 0, 255),
   vis_image = None,
   min_radius: float = 0.4,
   max_radius: float = None,
   outlier_sigma: float = 2.5,
   outlier_color: tuple = (128, 128, 128)
):
   """
   Finds a circle in an image using radial ray-marching and algebraic circle fitting.

   :param image: Input BGR or grayscale image.
   :param num_rays: Number of radial rays cast around 360 degrees.
   :param edge_threshold: Intensity threshold on blurred grayscale to detect an edge.
   :param blur_ksize: Gaussian blur kernel size to suppress noise.
   :param inward: Search direction along each ray.
      True: march from image edges towards center.
      False: march from center outward (default).
   :param line_color: (B, G, R) color for ray lines drawn on the visualization image.
   :param vis_image: Optional image to draw rays onto in-place. If None, no visualization is drawn.
   :param min_radius: Minimum radius as fraction of min(h, w) (outward rays start here; inward rays end here, ignoring center).
   :param max_radius: Optional maximum radius as fraction of min(h, w) (inward rays start here; outward rays end here, ignoring outer region). If None, uses image boundary.
   :param outlier_sigma: MAD sigma multiplier for iterative outlier rejection (default 2.5; <= 0 disables rejection).
   :param outlier_color: (B, G, R) color for discarded outlier rays on the visualization image.
   :return: (cx, cy, cr) rounded center coordinates and radius normalized by min(h, w).
   """
   (cx, cy, cr), h, w = _find_shape(
      image,
      fit_fn=_fit_circle_robust,
      residual_fn=_circle_residuals,
      min_points=3,
      shape_name="circle",
      refit_fn=_fit_circle,
      num_rays=num_rays,
      edge_threshold=edge_threshold,
      blur_ksize=blur_ksize,
      inward=inward,
      line_color=line_color,
      vis_image=vis_image,
      min_radius=min_radius,
      max_radius=max_radius,
      outlier_sigma=outlier_sigma,
      outlier_color=outlier_color,
   )

   ref = min(h, w)
   cx = round(cx / ref, 4)
   cy = round(cy / ref, 4)
   cr = round(cr / ref, 4)

   return cx, cy, cr


def _rect_residuals_uv(u, v, u0, u1, v0, v1):
   """Exact Euclidean distance from (u, v) points to the perimeter of [u0, u1] x [v0, v1]."""
   du = np.maximum(np.maximum(u0 - u, 0.0), u - u1)
   dv = np.maximum(np.maximum(v0 - v, 0.0), v - v1)
   outside = np.hypot(du, dv)
   inside = np.minimum(np.minimum(u - u0, u1 - u), np.minimum(v - v0, v1 - v))
   return np.where((du > 0.0) | (dv > 0.0), outside, inside)


def _rectangle_residuals(pts, model):
   """Exact Euclidean distance from image points to the fitted rotated rectangle perimeter."""
   theta, u0, u1, v0, v1 = model
   c, s = np.cos(theta), np.sin(theta)
   u = pts[:, 0] * c + pts[:, 1] * s
   v = -pts[:, 0] * s + pts[:, 1] * c
   return _rect_residuals_uv(u, v, u0, u1, v0, v1)


def _wrap_quarter_turn(theta):
   """Wrap angle in radians into (-pi/4, pi/4]."""
   half_pi = np.pi / 2.0
   q = np.pi / 4.0
   t = ((theta + q) % half_pi) - q
   if t <= -q:
      t += half_pi
   return float(t)


def _normalize_rect_frame(theta, u0, u1, v0, v1):
   """Ensure u0 <= u1, v0 <= v1, and theta is in (-pi/4, pi/4] with exact 90-degree axis swaps."""
   if u0 > u1:
      u0, u1 = u1, u0
   if v0 > v1:
      v0, v1 = v1, v0
   while theta > np.pi / 4.0:
      theta -= np.pi / 2.0
      u0, u1, v0, v1 = -v1, -v0, u0, u1
   while theta <= -np.pi / 4.0:
      theta += np.pi / 2.0
      u0, u1, v0, v1 = v0, v1, -u1, -u0
   return float(theta), float(u0), float(u1), float(v0), float(v1)


def _assign_rect_sides(u, v, u0, u1, v0, v1):
   """Assign each (u, v) point to its nearest rectangle side (0=left, 1=right, 2=top, 3=bottom)."""
   dv_span = np.maximum(np.maximum(v0 - v, 0.0), v - v1)
   du_span = np.maximum(np.maximum(u0 - u, 0.0), u - u1)
   return np.argmin(np.vstack([
      np.hypot(u - u0, dv_span),
      np.hypot(u - u1, dv_span),
      np.hypot(du_span, v - v0),
      np.hypot(du_span, v - v1),
   ]), axis=0)


def _fit_rect_sides_at_angle(pts, theta, use_median=True, iters=4):
   """Fit the 4 rectangle side coordinates [u0, u1] x [v0, v1] at a fixed orientation theta."""
   c, s = np.cos(theta), np.sin(theta)
   u = pts[:, 0] * c + pts[:, 1] * s
   v = -pts[:, 0] * s + pts[:, 1] * c

   cu, cv = np.median(u), np.median(v)
   k = max(1, min(len(pts) // 8, 5))

   def init_side(primary, secondary, mask, fallback):
      if not np.any(mask):
         return fallback
      p_vals = primary[mask]
      s_dist = np.abs(secondary[mask])
      idx = np.argsort(s_dist)[:min(k, len(p_vals))]
      return float(np.median(p_vals[idx]))

   u0 = init_side(u, v - cv, u < cu, float(np.min(u)))
   u1 = init_side(u, v - cv, u >= cu, float(np.max(u)))
   v0 = init_side(v, u - cu, v < cv, float(np.min(v)))
   v1 = init_side(v, u - cu, v >= cv, float(np.max(v)))
   if u0 > u1:
      u0, u1 = u1, u0
   if v0 > v1:
      v0, v1 = v1, v0

   agg = np.median if use_median else np.mean
   for _ in range(iters):
      assign = _assign_rect_sides(u, v, u0, u1, v0, v1)
      if np.any(assign == 0):
         u0 = float(agg(u[assign == 0]))
      if np.any(assign == 1):
         u1 = float(agg(u[assign == 1]))
      if np.any(assign == 2):
         v0 = float(agg(v[assign == 2]))
      if np.any(assign == 3):
         v1 = float(agg(v[assign == 3]))
      if u0 > u1:
         u0, u1 = u1, u0
      if v0 > v1:
         v0, v1 = v1, v0

   res = _rect_residuals_uv(u, v, u0, u1, v0, v1)
   return u0, u1, v0, v1, res


def _fit_rectangle_initial(pts, trim_keep=None):
   """Coarse-to-fine robust search over rectangle angles in (-45, 45] degrees."""
   k_trim = max(4, int(round(len(pts) * 0.6))) if trim_keep is None else trim_keep

   def score(res):
      if k_trim < len(res):
         part = np.partition(res, k_trim - 1)[:k_trim]
         return float(np.sum(part * part))
      return float(np.sum(res * res))

   best_cost = np.inf
   best = None
   for deg in np.linspace(-42.0, 45.0, 30):
      th = np.deg2rad(deg)
      u0, u1, v0, v1, res = _fit_rect_sides_at_angle(pts, th, use_median=True, iters=4)
      cost = score(res)
      if cost < best_cost:
         best_cost = cost
         best = (float(th), u0, u1, v0, v1)

   best_deg = np.rad2deg(best[0])
   for deg in np.linspace(best_deg - 3.0, best_deg + 3.0, 13):
      th = _wrap_quarter_turn(np.deg2rad(deg))
      u0, u1, v0, v1, res = _fit_rect_sides_at_angle(pts, th, use_median=True, iters=4)
      cost = score(res)
      if cost < best_cost:
         best_cost = cost
         best = (th, u0, u1, v0, v1)

   return best


def _refine_rectangle_tls(pts, initial_model, iters: int = 8):
   """Continuous Total Least Squares refinement of rectangle orientation and sides on inliers."""
   theta, u0, u1, v0, v1 = initial_model

   for _ in range(iters):
      c, s = np.cos(theta), np.sin(theta)
      u = pts[:, 0] * c + pts[:, 1] * s
      v = -pts[:, 0] * s + pts[:, 1] * c

      assign = _assign_rect_sides(u, v, u0, u1, v0, v1)

      Mxx = Myy = Mxy = 0.0
      for side_id in (0, 1):
         p = pts[assign == side_id]
         if len(p) >= 2:
            d = p - np.mean(p, axis=0)
            Mxx += float(np.sum(d[:, 0] ** 2))
            Myy += float(np.sum(d[:, 1] ** 2))
            Mxy += float(np.sum(d[:, 0] * d[:, 1]))
      for side_id in (2, 3):
         p = pts[assign == side_id]
         if len(p) >= 2:
            d = p - np.mean(p, axis=0)
            Mxx += float(np.sum(d[:, 1] ** 2))
            Myy += float(np.sum(d[:, 0] ** 2))
            Mxy -= float(np.sum(d[:, 0] * d[:, 1]))

      if Mxx + Myy > 1e-12:
         theta_tls = 0.5 * np.arctan2(-2.0 * Mxy, Myy - Mxx)
         # Track angle continuously without 90-degree jumps so side assignments stay valid
         diff = ((theta_tls - theta + np.pi / 2.0) % np.pi) - np.pi / 2.0
         theta = theta + diff

      c, s = np.cos(theta), np.sin(theta)
      u = pts[:, 0] * c + pts[:, 1] * s
      v = -pts[:, 0] * s + pts[:, 1] * c
      if np.any(assign == 0):
         u0 = float(np.mean(u[assign == 0]))
      if np.any(assign == 1):
         u1 = float(np.mean(u[assign == 1]))
      if np.any(assign == 2):
         v0 = float(np.mean(v[assign == 2]))
      if np.any(assign == 3):
         v1 = float(np.mean(v[assign == 3]))
      if u0 > u1:
         u0, u1 = u1, u0
      if v0 > v1:
         v0, v1 = v1, v0

   return _normalize_rect_frame(theta, u0, u1, v0, v1)


def find_rectangle(
   image,
   num_rays: int = 64,
   edge_threshold: int = -1,
   blur_ksize: tuple = (9, 9),
   inward: bool = False,
   line_color: tuple = (0, 0, 255),
   vis_image=None,
   min_radius: float = 0.4,
   max_radius: float = None,
   outlier_sigma: float = 2.5,
   outlier_color: tuple = (128, 128, 128),
):
   """
   Finds a rotated rectangle in an image using radial ray-marching and iterative MAD TLS fitting.

   :param image: Input BGR or grayscale image.
   :param num_rays: Number of radial rays cast around 360 degrees.
   :param edge_threshold: Intensity threshold on blurred grayscale to detect an edge.
   :param blur_ksize: Gaussian blur kernel size to suppress noise.
   :param inward: Search direction along each ray.
      True: march from image edges towards center.
      False: march from center outward (default).
   :param line_color: (B, G, R) color for ray lines drawn on the visualization image.
   :param vis_image: Optional image to draw rays onto in-place. If None, no visualization is drawn.
   :param min_radius: Minimum radius as fraction of min(h, w) (outward rays start here; inward rays end here, ignoring center).
   :param max_radius: Optional maximum radius as fraction of min(h, w) (inward rays start here; outward rays end here, ignoring outer region). If None, uses image boundary.
   :param outlier_sigma: MAD sigma multiplier for iterative outlier rejection (default 2.5; <= 0 disables rejection).
   :param outlier_color: (B, G, R) color for discarded outlier rays on the visualization image.
   :return: (x, y, w, h, angle) where (x, y) is the rotated top-left corner and (w, h) are width
      and height normalized by min(image_height, image_width), and angle is clockwise rotation in degrees
      within (-45, 45].
   """
   (theta, u0, u1, v0, v1), h, w = _find_shape(
      image,
      fit_fn=_fit_rectangle_initial,
      residual_fn=_rectangle_residuals,
      min_points=4,
      shape_name="rectangle",
      refit_fn=_refine_rectangle_tls,
      num_rays=num_rays,
      edge_threshold=edge_threshold,
      blur_ksize=blur_ksize,
      inward=inward,
      line_color=line_color,
      vis_image=vis_image,
      min_radius=min_radius,
      max_radius=max_radius,
      outlier_sigma=outlier_sigma,
      outlier_color=outlier_color,
   )

   cos_t, sin_t = np.cos(theta), np.sin(theta)
   tl_x = u0 * cos_t - v0 * sin_t
   tl_y = u0 * sin_t + v0 * cos_t
   rw = u1 - u0
   rh = v1 - v0

   ref = min(h, w)
   x = round(float(tl_x / ref), 4)
   y = round(float(tl_y / ref), 4)
   rw = round(float(rw / ref), 4)
   rh = round(float(rh / ref), 4)
   angle = round(float(np.rad2deg(theta)), 4)
   if angle == 0.0:
      angle = 0.0

   return x, y, rw, rh, angle

def compute_white_balance_and_gamma(
   image,
   lower_threshold: int = 20,
   upper_threshold: int = 240,
   sample_size: int = 0,
):
   """Calculates linear gain corrections and relative gamma curve adjustments

   from non-saturated gradient pixels.
   """
   # Load image in BGR format
   bgr = image

   # use whole image for samples
   if sample_size <= 0:
      sample_size = bgr.shape[0] * bgr.shape[1]

   # Convert to float64
   b = bgr[:, :, 0].astype(np.float64)
   g = bgr[:, :, 1].astype(np.float64)
   r = bgr[:, :, 2].astype(np.float64)

   # 1. Mask valid pixels:
   # Create circular mask
   h, w = b.shape
   circular_mask = np.zeros((h, w), dtype=np.uint8)
   center_x = w // 2
   center_y = h // 2
   radius = min(h, w) // 2
   cv2.circle(circular_mask, (center_x, center_y), radius, 255, thickness=-1)

   # Exclude saturated pixels (>= upper_threshold) and sensor floor noise (<= lower_threshold)
   valid_mask = (
      (r > lower_threshold)
      & (r < upper_threshold)
      & (g > lower_threshold)
      & (g < upper_threshold)
      & (b > lower_threshold)
      & (b < upper_threshold)
      & (circular_mask > 0)
   )

   r_vals = r[valid_mask]
   g_vals = g[valid_mask]
   b_vals = b[valid_mask]

   if len(g_vals) < 100:
      raise ValueError(
         "Insufficient non-saturated pixels found in the specified range."
      )

   # Subsample if pixel count is very large for faster regression
   if len(g_vals) > sample_size:
      idx = np.random.choice(len(g_vals), size=sample_size, replace=False)
      r_vals, g_vals, b_vals = r_vals[idx], g_vals[idx], b_vals[idx]

   # 2. Simple Linear Balance (Gray World / Mean ratio on gradient)
   # Target: g_mean / c_mean
   g_mean = np.mean(g_vals)
   linear_gain_r = g_mean / np.mean(r_vals)
   linear_gain_g = 1.0
   linear_gain_b = g_mean / np.mean(b_vals)

   # 3. Log-linear regression for Gamma Curve Divergence
   ln_g = np.log(g_vals)
   ln_r = np.log(r_vals)
   ln_b = np.log(b_vals)

   # Fit ln(R) = m_r * ln(G) + b_r
   A_g = np.column_stack([ln_g, np.ones_like(ln_g)])
   (m_r, b_r), _, _, _ = np.linalg.lstsq(A_g, ln_r, rcond=None)
   (m_b, b_b), _, _, _ = np.linalg.lstsq(A_g, ln_b, rcond=None)

   # Relative gamma corrections needed to match Green:
   # Target is m = 1.0
   gamma_corr_r = 1.0 / m_r
   gamma_corr_g = 1.0
   gamma_corr_b = 1.0 / m_b

   return {
      "linear_gains": {"R": float(linear_gain_r), "G": float(linear_gain_g), "B": float(linear_gain_b)},
      "measured_gamma_ratio": {"R/G": float(m_r), "G/G": 1.0, "B/G": float(m_b)},
      "gamma_corrections": {
         "gamma_R_mult": float(gamma_corr_r),
         "gamma_G_mult": float(gamma_corr_g),
         "gamma_B_mult": float(gamma_corr_b),
      },
      "pixel_count": len(g_vals),
   }

def get_exposure_factor(image, target_max=0.95, percentile=99.8):
   """Adjusts the exposure of an image based on the maximum pixel intensity."""
   current_max = np.percentile(image, percentile) / 255.0
   if current_max == 0:
      return 1.0  # Avoid division by zero
   exposure_factor = target_max / current_max
   return exposure_factor

def is_overexposed(image, percentile=99, threshold=0.95):
   """Checks if the image is overexposed based on a threshold."""
   exposure_value = np.percentile(image, percentile)
   return exposure_value > threshold * 255


def _rect_corners(px: float, py: float, pw: float, ph: float, cos_t: float, sin_t: float):
   """Return the 4 corner points (4x2 float64) of a rotated rectangle from top-left + size."""
   return np.array([
      [px, py],
      [px + pw * cos_t, py + pw * sin_t],
      [px + pw * cos_t - ph * sin_t, py + pw * sin_t + ph * cos_t],
      [px - ph * sin_t, py + ph * cos_t],
   ], dtype=np.float64)


def _wb_gains(bgr_pixels: np.ndarray, current_wb: list, max_step: float = 2.0, damping: float = 0.75):
   """Compute updated [wb_red, wb_blue] gains and max residual from BGR sRGB pixels."""
   med_b, med_g, med_r = [float(x) for x in np.median(bgr_pixels, axis=0)]
   gain_r = med_g / max(1.0, med_r)
   gain_b = med_g / max(1.0, med_b)
   step_r = float(np.clip(gain_r ** damping, 1.0 / max_step, max_step))
   step_b = float(np.clip(gain_b ** damping, 1.0 / max_step, max_step))
   wb_r = round(float(np.clip(current_wb[0] * step_r, 0.5, 8.0)), 2)
   wb_b = round(float(np.clip(current_wb[1] * step_b, 0.5, 8.0)), 2)
   wb_error = float(max(abs(1.0 - gain_r), abs(1.0 - gain_b)))
   return [wb_r, wb_b], wb_error


def estimate_next_exposure(
   current_exp: int,
   current_brightness: float,
   target_brightness: float,
   saturation_pct: float = 0.0,
   prev_sample=None,
   min_exp: int = 1000,
   max_exp: int = 1000000,
) -> int:
   """Estimate the next exposure duration in microseconds to reach target_brightness."""
   if saturation_pct > 5.0 or current_brightness >= 0.97:
      divisor = 3.0 if (saturation_pct > 50.0 or current_brightness >= 0.99) else 2.0
      next_exp = current_exp / divisor
   elif current_brightness <= 0.01:
      next_exp = current_exp * 4.0
   else:
      gamma = 1.6
      if prev_sample is not None:
         prev_exp, prev_b = prev_sample
         if prev_exp > 0 and prev_b > 0.01 and current_exp > 0:
            log_b = abs(np.log(current_brightness / prev_b))
            log_e = abs(np.log(current_exp / prev_exp))
            if log_b > 0.05 and log_e > 0.05:
               gamma = float(np.clip(np.log(current_exp / prev_exp) / np.log(current_brightness / prev_b), 0.8, 3.0))
      scale = float(np.clip((target_brightness / current_brightness) ** gamma, 0.25, 4.0))
      next_exp = current_exp * scale

   next_exp = int(round(next_exp / 100.0) * 100)
   return int(max(min_exp, min(max_exp, next_exp)))


def compute_crop_from_ring(
   raw_image,
   rotation: str = "none",
   min_radius: float = 0.2,
   edge_threshold: int = -1,
   vis_image=None,
) -> dict:
   """Find LED ring circle on an uncropped raw sensor frame and compute 8px-aligned square crop."""
   cx, cy, cr = find_circle(
      raw_image,
      inward=False,
      min_radius=min_radius,
      edge_threshold=edge_threshold,
      line_color=(0, 255, 255),
      vis_image=vis_image,
   )

   raw_h, raw_w = raw_image.shape[:2]
   ref = min(raw_h, raw_w)
   cx_px = cx * ref
   cy_px = cy * ref
   cr_px = cr * ref

   max_side = int(np.floor(min(raw_h, raw_w) / 8.0) * 8)
   desired_side = int(np.ceil((2.0 * cr_px) / 8.0) * 8)
   side = max(8, min(max_side, desired_side))

   max_x = int(np.floor((raw_w - side) / 8.0) * 8)
   max_y = int(np.floor((raw_h - side) / 8.0) * 8)
   crop_x = max(0, min(max_x, int(round((cx_px - side / 2.0) / 8.0) * 8)))
   crop_y = max(0, min(max_y, int(round((cy_px - side / 2.0) / 8.0) * 8)))

   rel_x = cx_px - crop_x
   rel_y = cy_px - crop_y
   rot = (rotation or "none").lower()
   if rot == "cw":
      mask_cx_px, mask_cy_px = side - rel_y, rel_x
   elif rot == "ccw":
      mask_cx_px, mask_cy_px = rel_y, side - rel_x
   elif rot == "180":
      mask_cx_px, mask_cy_px = side - rel_x, side - rel_y
   else:
      mask_cx_px, mask_cy_px = rel_x, rel_y

   if vis_image is not None:
      thickness = max(5, ref // 400)
      cv2.circle(vis_image, (int(round(cx_px)), int(round(cy_px))), int(round(cr_px)), (255, 0, 0), thickness)
      cv2.rectangle(vis_image, (crop_x, crop_y), (crop_x + side, crop_y + side), (0, 0, 255), thickness)

   return {
      "cam_crop": [int(crop_x), int(crop_y), int(side), int(side)],
      "crop_mask_cx": round(float(mask_cx_px / side), 4),
      "crop_mask_cy": round(float(mask_cy_px / side), 4),
      "crop_mask_cr": round(float(cr_px / side), 4),
   }


def analyze_diffuser(
   image,
   current_wb,
   min_radius: float = 0.2,
   edge_threshold: int = -1,
   lower_threshold: int = 15,
   upper_threshold: int = 240,
   vis_image=None,
) -> dict:
   """Detect inner diffuser circle and compute white-balance gains from diffuser ring pixels."""
   if image.ndim != 3:
      raise ValueError("Expected a 3-channel color image for diffuser white balance.")

   cx, cy, cr = find_circle(
      image,
      inward=False,
      min_radius=min_radius,
      edge_threshold=edge_threshold,
      line_color=(0, 255, 255),
      vis_image=vis_image,
   )

   h, w = image.shape[:2]
   ref = min(h, w)
   cx_px = cx * ref
   cy_px = cy * ref
   y_grid, x_grid = np.ogrid[:h, :w]
   dist = np.hypot(x_grid - cx_px, y_grid - cy_px)
   annulus = (dist >= cr * ref) & (dist <= (cr + 0.025) * ref)

   ring_px = image[annulus]
   max_ch = np.max(ring_px, axis=1)
   min_ch = np.min(ring_px, axis=1)
   lit_mask = max_ch > 40
   if np.count_nonzero(lit_mask) < 100:
      lit_mask = max_ch > 15
   if np.count_nonzero(lit_mask) < 100:
      lit_mask = np.ones(len(ring_px), dtype=bool)
   lit_px = ring_px[lit_mask]
   lit_max = max_ch[lit_mask]

   ring_peak = float(np.percentile(lit_max, 98)) / 255.0 if len(lit_max) else 0.0
   ring_sat_pct = float(np.mean(lit_max >= upper_threshold)) * 100.0 if len(lit_max) else 0.0
   channel_sat_pct = (
      [round(float(np.mean(lit_px[:, c] >= upper_threshold)) * 100.0, 2) for c in (2, 1, 0)]
      if len(lit_px)
      else [0.0, 0.0, 0.0]
   )
   if len(lit_px):
      med_b, med_g, med_r = [float(x) for x in np.median(lit_px, axis=0)]
      ring_median_rgb = [round(med_r, 1), round(med_g, 1), round(med_b, 1)]
   else:
      ring_median_rgb = [0.0, 0.0, 0.0]

   core_floor = max(40.0, 0.45 * ring_peak * 255.0)
   valid_ring = (max_ch >= core_floor) & (min_ch > lower_threshold) & (max_ch < upper_threshold)
   vpx = ring_px[valid_ring]
   min_valid = max(100, int(0.05 * len(lit_px)))
   wb_valid = bool(len(vpx) >= min_valid)

   if wb_valid:
      new_wb, wb_error = _wb_gains(vpx, current_wb)
      med_b, med_g, med_r = [float(x) for x in np.median(vpx, axis=0)]
      mean_rgb = [round(med_r, 1), round(med_g, 1), round(med_b, 1)]
   else:
      new_wb = [round(float(current_wb[0]), 2), round(float(current_wb[1]), 2)]
      wb_error = 1.0
      mean_rgb = ring_median_rgb

   if vis_image is not None:
      thickness = max(5, ref // 400)
      cv2.circle(vis_image, (int(round(cx_px)), int(round(cy_px))), int(round(cr * ref)), (255, 0, 0), thickness)
      cv2.circle(vis_image, (int(round(cx_px)), int(round(cy_px))), int(round((cr + 0.025) * ref)), (0, 255, 0), thickness)

   return {
      "crop_mask_cx": float(cx),
      "crop_mask_cy": float(cy),
      "crop_mask_cr": float(cr),
      "cam_wb": new_wb,
      "mean_rgb": mean_rgb,
      "ring_median_rgb": ring_median_rgb,
      "ring_peak": round(ring_peak, 4),
      "saturation_pct": round(ring_sat_pct, 2),
      "channel_saturation_pct": channel_sat_pct,
      "wb_error": round(wb_error, 4),
      "wb_valid": wb_valid,
      "pixel_count": int(len(vpx)),
   }


def analyze_settleplate_agar(
   image,
   max_radius: float = None,
   min_radius: float = 0.1,
   agar_inset: float = 0.85,
   edge_threshold: int = -1,
   vis_image=None,
) -> dict:
   """Detect inner settleplate agar circle and measure interior agar brightness."""
   cx, cy, cr = find_circle(
      image,
      inward=False,
      min_radius=min_radius,
      max_radius=max_radius,
      edge_threshold=edge_threshold,
      line_color=(0, 255, 255),
      vis_image=vis_image,
   )

   h, w = image.shape[:2]
   ref = min(h, w)
   cx_px = cx * ref
   cy_px = cy * ref
   y_grid, x_grid = np.ogrid[:h, :w]
   mask = np.hypot(x_grid - cx_px, y_grid - cy_px) <= (cr * agar_inset * ref)
   if not np.any(mask):
      raise ValueError("Detected agar region is empty.")

   if len(image.shape) == 3:
      gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
      sat_pct = float(np.mean(np.any(image[mask] >= 250, axis=1))) * 100.0
   else:
      gray = image
      sat_pct = float(np.mean(image[mask] >= 250)) * 100.0

   vals = gray[mask]
   brightness = float(np.median(vals)) / 255.0
   mean_brightness = float(np.mean(vals)) / 255.0

   if vis_image is not None:
      thickness = max(5, ref // 400)
      cv2.circle(vis_image, (int(round(cx_px)), int(round(cy_px))), int(round(cr * ref)), (255, 0, 0), thickness)
      cv2.circle(vis_image, (int(round(cx_px)), int(round(cy_px))), int(round(cr * agar_inset * ref)), (0, 255, 0), thickness)

   return {
      "agar_cx": float(cx),
      "agar_cy": float(cy),
      "agar_cr": float(cr),
      "brightness": round(brightness, 4),
      "mean_brightness": round(mean_brightness, 4),
      "saturation_pct": round(sat_pct, 2),
   }


def analyze_white_paper(
   image,
   current_wb,
   max_radius: float = None,
   min_radius: float = 0.0,
   inset: float = 0.1,
   edge_threshold: int = -1,
   vis_image=None,
) -> dict:
   """Detect white paper target rectangle and measure brightness + white-balance gains."""
   h, w = image.shape[:2]
   ref = min(h, w)
   if max(h, w) > 600:
      scale = 600.0 / float(max(h, w))
      detect_img = cv2.resize(
         image,
         (int(round(w * scale)), int(round(h * scale))),
         interpolation=cv2.INTER_AREA,
      )
   else:
      detect_img = image

   rx, ry, rw, rh, ang = find_rectangle(
      detect_img,
      inward=True,
      min_radius=min_radius,
      max_radius=max_radius,
      edge_threshold=edge_threshold,
      line_color=(0, 255, 255),
      vis_image=vis_image,
   )

   th = np.deg2rad(ang)
   c, s = np.cos(th), np.sin(th)
   px, py, pw, ph = rx * ref, ry * ref, rw * ref, rh * ref

   outer_pts = _rect_corners(px, py, pw, ph, c, s)
   px_i = px + inset * pw * c - inset * ph * s
   py_i = py + inset * pw * s + inset * ph * c
   pw_i = pw * (1.0 - 2.0 * inset)
   ph_i = ph * (1.0 - 2.0 * inset)
   inner_pts = _rect_corners(px_i, py_i, pw_i, ph_i, c, s)

   mask = np.zeros((h, w), dtype=np.uint8)
   cv2.fillPoly(mask, [np.intp(np.round(inner_pts))], 255)
   paper = image[mask > 0]
   if len(paper) < 100:
      raise ValueError("Detected white paper region is too small.")

   if len(image.shape) == 3:
      med_b, med_g, med_r = [float(x) for x in np.median(paper, axis=0)]
      gray_vals = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)[mask > 0]
      sat_pct = float(np.mean(np.any(paper >= 250, axis=1))) * 100.0
   else:
      med_g = med_r = med_b = float(np.median(paper))
      gray_vals = paper
      sat_pct = float(np.mean(paper >= 250)) * 100.0

   brightness = float(np.median(gray_vals)) / 255.0
   max_channel = max(med_r, med_g, med_b) / 255.0
   wb_valid = bool((max_channel < 0.96) and (sat_pct < 5.0) and (min(med_r, med_g, med_b) > 20))

   if wb_valid and len(image.shape) == 3:
      # Use median BGR pixel vector as single representative unbiased sample
      new_wb, wb_error = _wb_gains(np.array([[med_b, med_g, med_r]], dtype=np.float64), current_wb)
   else:
      new_wb = [round(float(current_wb[0]), 2), round(float(current_wb[1]), 2)]
      wb_error = 1.0

   if vis_image is not None:
      thickness = max(5, ref // 400)
      cv2.polylines(vis_image, [np.intp(np.round(outer_pts))], isClosed=True, color=(255, 0, 0), thickness=thickness)
      cv2.polylines(vis_image, [np.intp(np.round(inner_pts))], isClosed=True, color=(0, 255, 0), thickness=thickness)

   return {
      "rect": [float(rx), float(ry), float(rw), float(rh), float(ang)],
      "brightness": round(brightness, 4),
      "max_channel": round(max_channel, 4),
      "saturation_pct": round(sat_pct, 2),
      "mean_rgb": [round(med_r, 1), round(med_g, 1), round(med_b, 1)],
      "cam_wb": new_wb,
      "wb_error": round(wb_error, 4),
      "wb_valid": wb_valid,
   }