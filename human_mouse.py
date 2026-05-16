import math
import random
import time
import numpy as np


class HumanMouseMover:
    def __init__(self, seed=None, preset=None, config_path=None):
        self.rng = random.Random(seed)

        self.reaction_delay_ms = (150, 300)
        self.move_speed_range = (800, 2000)
        self.jitter_amplitude = 1.5
        self.jitter_frequency = 0.3
        self.overshoot_chance = 0.25
        self.overshoot_range = (3, 12)
        self.correction_delay_ms = (50, 150)
        self.micro_pause_chance = 0.1
        self.micro_pause_ms = (20, 80)

        if config_path:
            self.load_config(config_path, preset)

    def set_params(self, **kwargs):
        for key, value in kwargs.items():
            if hasattr(self, key):
                if isinstance(getattr(self, key), tuple) and isinstance(value, list):
                    value = tuple(value)
                setattr(self, key, value)

    def load_config(self, config_path, preset=None):
        import yaml

        with open(config_path, "r") as f:
            config = yaml.safe_load(f)

        if preset is None:
            preset = config.get("default", "default")

        presets = config.get("presets", {})
        if preset in presets:
            self.load_preset(presets[preset])
        else:
            available = list(presets.keys())
            raise ValueError(f"预设 '{preset}' 不存在，可用预设: {available}")

    def load_preset(self, preset_dict):
        for key, value in preset_dict.items():
            if hasattr(self, key):
                if isinstance(getattr(self, key), tuple) and isinstance(value, list):
                    value = tuple(value)
                setattr(self, key, value)

    def generate_trajectory(self, start_x, start_y, end_x, end_y):
        dx = end_x - start_x
        dy = end_y - start_y
        distance = math.hypot(dx, dy)

        if distance < 2:
            return [(start_x, start_y, 0)]

        segments = []

        reaction_delay = self.rng.uniform(*self.reaction_delay_ms) / 1000.0
        segments.append((start_x, start_y, reaction_delay))

        if self.rng.random() < self.overshoot_chance and distance > 30:
            overshoot_dist = self.rng.uniform(*self.overshoot_range)
            angle = math.atan2(dy, dx)
            over_x = end_x + math.cos(angle) * overshoot_dist
            over_y = end_y + math.sin(angle) * overshoot_dist

            main_points = self._generate_main_points(start_x, start_y, over_x, over_y, distance + overshoot_dist)
            main_traj = self._bezier_trajectory(main_points, distance + overshoot_dist)

            speed = self.rng.uniform(*self.move_speed_range)
            main_timed = self._apply_timing(main_traj, speed, time_offset=reaction_delay)

            correction_delay = self.rng.uniform(*self.correction_delay_ms) / 1000.0
            if main_timed:
                last_x, last_y, last_t = main_timed[-1]
                main_timed.append((last_x, last_y, last_t + correction_delay))

            corr_points = self._generate_correction_points(over_x, over_y, end_x, end_y)
            corr_traj = self._bezier_trajectory(corr_points, overshoot_dist)
            corr_speed = speed * 0.6
            corr_timed = self._apply_timing(corr_traj, corr_speed, time_offset=main_timed[-1][2] if main_timed else reaction_delay)

            segments.extend(main_timed)
            segments.extend(corr_timed)
        else:
            main_points = self._generate_main_points(start_x, start_y, end_x, end_y, distance)
            main_traj = self._bezier_trajectory(main_points, distance)
            speed = self.rng.uniform(*self.move_speed_range)
            main_timed = self._apply_timing(main_traj, speed, time_offset=reaction_delay)
            segments.extend(main_timed)

        result = [segments[0]]
        for i in range(1, len(segments)):
            x, y, t = segments[i]
            prev_x, prev_y, prev_t = result[-1]

            jitter_x = self.rng.gauss(0, self.jitter_amplitude)
            jitter_y = self.rng.gauss(0, self.jitter_amplitude)

            if self.rng.random() < self.micro_pause_chance:
                pause = self.rng.uniform(*self.micro_pause_ms) / 1000.0
                t += pause

            result.append((x + jitter_x, y + jitter_y, t))

        return result

    def _generate_main_points(self, sx, sy, ex, ey, distance):
        dx = ex - sx
        dy = ey - sy
        angle = math.atan2(dy, dx)

        num_ctrl = max(2, min(4, int(distance / 100)))
        points = [(sx, sy)]

        for i in range(1, num_ctrl + 1):
            t = i / (num_ctrl + 1)

            base_x = sx + dx * t
            base_y = sy + dy * t

            perp_angle = angle + math.pi / 2
            offset = self.rng.gauss(0, distance * 0.08)

            ctrl_x = base_x + math.cos(perp_angle) * offset
            ctrl_y = base_y + math.sin(perp_angle) * offset

            points.append((ctrl_x, ctrl_y))

        points.append((ex, ey))
        return points

    def _generate_correction_points(self, sx, sy, ex, ey):
        dx = ex - sx
        dy = ey - sy
        distance = math.hypot(dx, dy)
        angle = math.atan2(dy, dx)

        mid_x = (sx + ex) / 2
        mid_y = (sy + ey) / 2

        perp_angle = angle + math.pi / 2
        offset = self.rng.gauss(0, distance * 0.15)

        ctrl_x = mid_x + math.cos(perp_angle) * offset
        ctrl_y = mid_y + math.sin(perp_angle) * offset

        return [(sx, sy), (ctrl_x, ctrl_y), (ex, ey)]

    def _bezier_trajectory(self, control_points, distance):
        n = control_points[0]
        if len(control_points) == 2:
            n = np.array(control_points[0])
            end = np.array(control_points[1])
            num_points = max(10, int(distance / 2))
            t = np.linspace(0, 1, num_points)
            trajectory = n[np.newaxis, :] + t[:, np.newaxis] * (end - n)[np.newaxis, :]
            return [(p[0], p[1]) for p in trajectory]

        num_points = max(20, int(distance / 1.5))
        t_values = np.linspace(0, 1, num_points)
        points = np.array(control_points)

        trajectory = []
        for t in t_values:
            point = self._de_casteljau(points, t)
            trajectory.append((point[0], point[1]))

        return trajectory

    def _de_casteljau(self, points, t):
        points = points.copy().astype(float)
        n = len(points)
        for r in range(1, n):
            for i in range(n - r):
                points[i] = (1 - t) * points[i] + t * points[i + 1]
        return points[0]

    def _apply_timing(self, trajectory, speed, time_offset=0.0):
        if not trajectory:
            return []

        total_distance = 0.0
        for i in range(1, len(trajectory)):
            dx = trajectory[i][0] - trajectory[i - 1][0]
            dy = trajectory[i][1] - trajectory[i - 1][1]
            total_distance += math.hypot(dx, dy)

        if total_distance < 1:
            return [(trajectory[0][0], trajectory[0][1], time_offset)]

        total_time = total_distance / speed

        cum_dist = [0.0]
        for i in range(1, len(trajectory)):
            dx = trajectory[i][0] - trajectory[i - 1][0]
            dy = trajectory[i][1] - trajectory[i - 1][1]
            cum_dist.append(cum_dist[-1] + math.hypot(dx, dy))

        timed = []
        for i, (x, y) in enumerate(trajectory):
            progress = cum_dist[i] / total_distance
            t = self._ease_curve(progress) * total_time + time_offset
            timed.append((x, y, t))

        return timed

    def _ease_curve(self, t):
        if t < 0.5:
            return 4 * t * t * t
        else:
            p = -2 * t + 2
            return 1 - p * p * p / 2

    def generate_move_steps(self, start_x, start_y, end_x, end_y, step_interval_ms=8):
        trajectory = self.generate_trajectory(start_x, start_y, end_x, end_y)

        if len(trajectory) < 2:
            return []

        step_interval = step_interval_ms / 1000.0
        steps = []

        first_x, first_y, first_t = trajectory[0]
        steps.append({"dx": 0, "dy": 0, "delay_ms": int(first_t * 1000), "x": first_x, "y": first_y})

        prev_x = first_x
        prev_y = first_y
        prev_t = first_t

        for i in range(1, len(trajectory)):
            x, y, t = trajectory[i]

            if t - prev_t >= step_interval or i == len(trajectory) - 1:
                dx = x - prev_x
                dy = y - prev_y

                if abs(dx) < 0.5 and abs(dy) < 0.5:
                    continue

                delay_ms = max(1, int((t - prev_t) * 1000))

                steps.append({
                    "dx": int(round(dx)),
                    "dy": int(round(dy)),
                    "delay_ms": delay_ms,
                    "x": x,
                    "y": y,
                })

                prev_x = x
                prev_y = y
                prev_t = t

        return steps

    def move_to_target(self, current_cx, current_cy, target_cx, target_cy,
                       frame_w, frame_h, screen_w, screen_h):
        dx_pixel = target_cx - current_cx
        dy_pixel = target_cy - current_cy

        scale_x = screen_w / frame_w
        scale_y = screen_h / frame_h

        screen_dx = dx_pixel * scale_x
        screen_dy = dy_pixel * scale_y

        start_x = screen_w / 2
        start_y = screen_h / 2
        end_x = start_x + screen_dx
        end_y = start_y + screen_dy

        return self.generate_move_steps(start_x, start_y, end_x, end_y)
