import math
import random
import cv2
import numpy as np
import torch


class SyntheticBox:
    def __init__(self, x1, y1, x2, y2, conf=0.9):
        self._xyxy = torch.tensor([[float(x1), float(y1), float(x2), float(y2)]])
        self._conf = torch.tensor([conf])

    @property
    def xyxy(self):
        return self._xyxy

    @property
    def conf(self):
        return self._conf


class SyntheticTarget:
    def __init__(self, width=1280, height=720, num_targets=3):
        self.width = width
        self.height = height
        self.num_targets = num_targets
        self.frame_count = 0
        self.targets = []
        self._init_targets()

    def _init_targets(self):
        self.targets = []
        for _ in range(self.num_targets):
            self.targets.append(self._create_target())

    def _create_target(self):
        w = random.randint(40, 80)
        h = random.randint(80, 160)
        x = random.randint(w, self.width - w)
        y = random.randint(h, self.height - h)
        vx = random.uniform(-2, 2)
        vy = random.uniform(-1, 1)
        color = (
            random.randint(100, 255),
            random.randint(100, 255),
            random.randint(100, 255),
        )
        return {"x": x, "y": y, "w": w, "h": h, "vx": vx, "vy": vy, "color": color}

    def _update_target(self, t):
        t["x"] += t["vx"]
        t["y"] += t["vy"]

        if t["x"] - t["w"] < 0 or t["x"] + t["w"] > self.width:
            t["vx"] *= -1
        if t["y"] - t["h"] < 0 or t["y"] + t["h"] > self.height:
            t["vy"] *= -1

        t["x"] = max(t["w"], min(self.width - t["w"], t["x"]))
        t["y"] = max(t["h"], min(self.height - t["h"], t["y"]))

    def get_boxes(self):
        boxes = []
        for t in self.targets:
            x1 = t["x"] - t["w"]
            y1 = t["y"] - t["h"]
            x2 = t["x"] + t["w"]
            y2 = t["y"] + t["h"]
            boxes.append(SyntheticBox(x1, y1, x2, y2, conf=0.85 + random.random() * 0.1))
        return boxes

    def generate_frame(self):
        self.frame_count += 1
        frame = np.full((self.height, self.width, 3), (35, 35, 45), dtype=np.uint8)

        grid_color = (50, 50, 60)
        for x in range(0, self.width, 80):
            cv2.line(frame, (x, 0), (x, self.height), grid_color, 1)
        for y in range(0, self.height, 80):
            cv2.line(frame, (0, y), (self.width, y), grid_color, 1)

        cx, cy = self.width // 2, self.height // 2
        cv2.line(frame, (cx - 15, cy), (cx + 15, cy), (0, 200, 0), 1)
        cv2.line(frame, (cx, cy - 15), (cx, cy + 15), (0, 200, 0), 1)

        for t in self.targets:
            self._update_target(t)
            self._draw_person(frame, t)

        return frame

    def _draw_person(self, frame, t):
        x, y, w, h = int(t["x"]), int(t["y"]), t["w"], t["h"]
        color = t["color"]

        head_r = w // 3
        cv2.circle(frame, (x, y - h // 2 + head_r), head_r, color, -1)

        body_top = y - h // 2 + head_r * 2
        body_bottom = y + h // 6
        cv2.rectangle(frame, (x - w // 3, body_top), (x + w // 3, body_bottom), color, -1)

        leg_top = body_bottom
        leg_bottom = y + h // 2
        cv2.line(frame, (x - w // 4, leg_top), (x - w // 4, leg_bottom), color, max(2, w // 8))
        cv2.line(frame, (x + w // 4, leg_top), (x + w // 4, leg_bottom), color, max(2, w // 8))

        arm_y = body_top + (body_bottom - body_top) // 3
        swing = int(math.sin(self.frame_count * 0.1 + hash(id(t))) * w // 4)
        cv2.line(frame, (x - w // 3, arm_y), (x - w // 2, arm_y + swing), color, max(2, w // 10))
        cv2.line(frame, (x + w // 3, arm_y), (x + w // 2, arm_y - swing), color, max(2, w // 10))
