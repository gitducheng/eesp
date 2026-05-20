import os
import cv2
import numpy as np
import time


WEAPON_GUN = "gun"
WEAPON_GRENADE = "grenade"
WEAPON_MELEE = "melee"
WEAPON_UNKNOWN = "unknown"

FOLLOW_WEAPONS = {WEAPON_GUN, WEAPON_MELEE}
NO_FOLLOW_WEAPONS = {WEAPON_GRENADE, WEAPON_UNKNOWN}


class WeaponDetector:
    def __init__(self, config=None):
        self.roi = self._default_roi()
        self.gun_templates = []
        self.grenade_templates = []
        self.melee_templates = []
        self.match_threshold = 0.65
        self.cooldown_frames = 5
        self.last_result = WEAPON_UNKNOWN
        self.stable_count = 0
        self.stable_threshold = 3

        if config:
            self._load_config(config)

    def _default_roi(self):
        return {"x1": 0, "y1": 0, "x2": 0, "y2": 0}

    def _load_config(self, config):
        weapon_cfg = config.get("weapon_detection", {})

        roi = weapon_cfg.get("roi", {})
        if roi:
            self.roi = roi

        self.match_threshold = weapon_cfg.get("match_threshold", 0.65)
        self.stable_threshold = weapon_cfg.get("stable_threshold", 3)

        templates_dir = weapon_cfg.get("templates_dir", "")
        if templates_dir and os.path.isdir(templates_dir):
            self._load_templates(templates_dir)

    def _load_templates(self, templates_dir):
        for category in ["gun", "grenade", "melee"]:
            cat_dir = os.path.join(templates_dir, category)
            if not os.path.isdir(cat_dir):
                continue

            templates_list = getattr(self, f"{category}_templates")
            for fname in os.listdir(cat_dir):
                fpath = os.path.join(cat_dir, fname)
                if fname.lower().endswith((".png", ".jpg", ".bmp")):
                    img = cv2.imread(fpath, cv2.IMREAD_COLOR)
                    if img is not None:
                        templates_list.append(img)

    def add_template(self, image, category="gun"):
        if category == "gun":
            self.gun_templates.append(image)
        elif category == "grenade":
            self.grenade_templates.append(image)
        elif category == "melee":
            self.melee_templates.append(image)

    def capture_template(self, frame, category="gun"):
        roi = self.roi
        if roi["x2"] <= roi["x1"] or roi["y2"] <= roi["y1"]:
            return None

        template = frame[roi["y1"]:roi["y2"], roi["x1"]:roi["x2"]].copy()
        self.add_template(template, category)
        return template

    def detect(self, frame):
        roi = self.roi
        if roi["x2"] <= roi["x1"] or roi["y2"] <= roi["y1"]:
            return self.last_result

        roi_frame = frame[roi["y1"]:roi["y2"], roi["x1"]:roi["x2"]]
        if roi_frame.size == 0:
            return self.last_result

        scores = {
            WEAPON_GUN: self._match_category(roi_frame, self.gun_templates),
            WEAPON_GRENADE: self._match_category(roi_frame, self.grenade_templates),
            WEAPON_MELEE: self._match_category(roi_frame, self.melee_templates),
        }

        best_type = WEAPON_UNKNOWN
        best_score = self.match_threshold

        for wtype, score in scores.items():
            if score > best_score:
                best_score = score
                best_type = wtype

        if best_type == self.last_result:
            self.stable_count = min(self.stable_count + 1, self.stable_threshold + 5)
        else:
            self.stable_count = 0

        if self.stable_count >= self.stable_threshold:
            self.last_result = best_type

        return self.last_result

    def _match_category(self, roi_frame, templates):
        if not templates:
            return 0.0

        max_score = 0.0
        for tmpl in templates:
            score = self._template_match(roi_frame, tmpl)
            max_score = max(max_score, score)

        return max_score

    def _template_match(self, roi_frame, template):
        th, tw = template.shape[:2]
        rh, rw = roi_frame.shape[:2]

        if th > rh or tw > rw:
            template_resized = cv2.resize(template, (rw, rh))
            th, tw = rh, rw

        if th > rh or tw > rw:
            return 0.0

        roi_gray = cv2.cvtColor(roi_frame, cv2.COLOR_BGR2GRAY)
        tmpl_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)

        result = cv2.matchTemplate(roi_gray, tmpl_gray, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(result)

        return max_val

    def should_follow(self, weapon_type=None):
        if weapon_type is None:
            weapon_type = self.last_result
        return weapon_type in FOLLOW_WEAPONS

    def set_roi(self, x1, y1, x2, y2):
        self.roi = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}

    def reset(self):
        self.last_result = WEAPON_UNKNOWN
        self.stable_count = 0


class WeaponROISelector:
    def __init__(self, detector):
        self.detector = detector
        self.selecting = False
        self.start_point = None
        self.end_point = None

    def select_roi(self, frame):
        roi_frame = frame.copy()
        window_name = "Select Weapon ROI - Press ENTER to confirm, C to cancel"

        roi = cv2.selectROI(window_name, roi_frame, fromCenter=False, showCrosshair=True)
        cv2.destroyAllWindows()

        if roi[2] > 0 and roi[3] > 0:
            self.detector.set_roi(roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3])
            return True

        return False

    def capture_current_roi(self, frame, category="gun"):
        return self.detector.capture_template(frame, category)
