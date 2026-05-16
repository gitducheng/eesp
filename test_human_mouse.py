import sys
import math
import time
import cv2
import numpy as np
from human_mouse import HumanMouseMover


SCREEN_W, SCREEN_H = 1920, 1080
CANVAS_SCALE = 0.5
CANVAS_W, CANVAS_H = int(SCREEN_W * CANVAS_SCALE), int(SCREEN_H * CANVAS_SCALE)


def draw_trajectory(canvas, trajectory, color, label=""):
    if len(trajectory) < 2:
        return

    pts = []
    for x, y, t in trajectory:
        cx = int(x * CANVAS_SCALE)
        cy = int(y * CANVAS_SCALE)
        pts.append((cx, cy))

    for i in range(1, len(pts)):
        progress = i / len(pts)
        thickness = max(1, int(1 + progress * 2))
        cv2.line(canvas, pts[i - 1], pts[i], color, thickness, cv2.LINE_AA)

    if pts:
        cv2.circle(canvas, pts[0], 5, (0, 255, 0), -1)
        cv2.circle(canvas, pts[-1], 5, (0, 0, 255), -1)

    if label and pts:
        cv2.putText(canvas, label, (pts[0][0] + 10, pts[0][1] - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)


def draw_steps(canvas, steps, color):
    if not steps:
        return

    cx, cy = CANVAS_W // 2, CANVAS_H // 2
    cv2.circle(canvas, (cx, cy), 4, (0, 255, 0), -1)

    for i, step in enumerate(steps):
        nx = cx + int(step["dx"] * CANVAS_SCALE)
        ny = cy + int(step["dy"] * CANVAS_SCALE)

        progress = i / max(1, len(steps) - 1)
        alpha = int(100 + 155 * progress)
        c = tuple(int(v * alpha / 255) for v in color)

        cv2.line(canvas, (cx, cy), (nx, ny), c, 1, cv2.LINE_AA)
        cx, cy = nx, ny

    cv2.circle(canvas, (cx, cy), 4, (0, 0, 255), -1)


def draw_crosshair(canvas):
    cx, cy = CANVAS_W // 2, CANVAS_H // 2
    cv2.line(canvas, (cx - 15, cy), (cx + 15, cy), (0, 255, 0), 1)
    cv2.line(canvas, (cx, cy - 15), (cx, cy + 15), (0, 255, 0), 1)


def draw_speed_chart(canvas, trajectory, x_offset, y_offset, chart_w, chart_h):
    if len(trajectory) < 3:
        return

    speeds = []
    for i in range(1, len(trajectory)):
        x0, y0, t0 = trajectory[i - 1]
        x1, y1, t1 = trajectory[i]
        dt = t1 - t0
        if dt > 0:
            dist = math.hypot(x1 - x0, y1 - y0)
            speeds.append(dist / dt)
        else:
            speeds.append(0)

    if not speeds:
        return

    max_speed = max(speeds) if speeds else 1
    if max_speed == 0:
        max_speed = 1

    cv2.rectangle(canvas, (x_offset, y_offset), (x_offset + chart_w, y_offset + chart_h), (40, 40, 40), -1)
    cv2.rectangle(canvas, (x_offset, y_offset), (x_offset + chart_w, y_offset + chart_h), (80, 80, 80), 1)

    cv2.putText(canvas, "Speed (px/s)", (x_offset + 5, y_offset - 5),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 150, 150), 1)

    for i in range(1, len(speeds)):
        x1 = x_offset + int((i - 1) / len(speeds) * chart_w)
        x2 = x_offset + int(i / len(speeds) * chart_w)
        y1 = y_offset + chart_h - int(speeds[i - 1] / max_speed * chart_h)
        y2 = y_offset + chart_h - int(speeds[i] / max_speed * chart_h)
        cv2.line(canvas, (x1, y1), (x2, y2), (0, 200, 255), 1, cv2.LINE_AA)

    cv2.putText(canvas, f"Max: {max_speed:.0f}", (x_offset + chart_w - 80, y_offset + 15),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 200, 255), 1)


def test_single_trajectory(mover):
    canvas = np.full((CANVAS_H + 150, CANVAS_W, 3), (20, 20, 20), dtype=np.uint8)

    start_x, start_y = SCREEN_W // 2, SCREEN_H // 2
    end_x = start_x + np.random.randint(-600, 600)
    end_y = start_y + np.random.randint(-400, 400)

    trajectory = mover.generate_trajectory(start_x, start_y, end_x, end_y)
    steps = mover.generate_move_steps(start_x, start_y, end_x, end_y)

    draw_trajectory(canvas[:CANVAS_H, :], trajectory, (0, 200, 255), "Bezier")

    total_time = trajectory[-1][2] - trajectory[0][2] if len(trajectory) > 1 else 0
    distance = math.hypot(end_x - start_x, end_y - start_y)

    info_lines = [
        f"Distance: {distance:.0f}px",
        f"Time: {total_time * 1000:.0f}ms",
        f"Steps: {len(steps)}",
        f"Overshoot: {'Yes' if any(s['dx'] != 0 for s in steps[-3:]) else 'No'}",
    ]
    for i, line in enumerate(info_lines):
        cv2.putText(canvas, line, (10, CANVAS_H + 25 + i * 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)

    draw_speed_chart(canvas, trajectory, CANVAS_W - 310, CANVAS_H + 15, 300, 100)

    cv2.imshow("Human Mouse Trajectory", canvas)


def test_comparison(mover):
    canvas = np.full((CANVAS_H + 80, CANVAS_W, 3), (20, 20, 20), dtype=np.uint8)

    start_x, start_y = SCREEN_W // 2, SCREEN_H // 2
    end_x, end_y = start_x + 400, start_y - 250

    trajectory = mover.generate_trajectory(start_x, start_y, end_x, end_y)

    draw_crosshair(canvas[:CANVAS_H, :])
    draw_trajectory(canvas[:CANVAS_H, :], trajectory, (0, 200, 255), "Human-like")

    straight_x = [start_x + (end_x - start_x) * t for t in np.linspace(0, 1, 50)]
    straight_y = [start_y + (end_y - start_y) * t for t in np.linspace(0, 1, 50)]
    straight_traj = list(zip(straight_x, straight_y, np.linspace(0, 1, 50)))
    draw_trajectory(canvas[:CANVAS_H, :], straight_traj, (80, 80, 80), "Linear")

    cv2.putText(canvas, "Blue=Human-like  Gray=Linear", (10, CANVAS_H + 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)

    draw_speed_chart(canvas, trajectory, CANVAS_W - 310, CANVAS_H + 15, 300, 60)

    cv2.imshow("Human Mouse Trajectory", canvas)


def test_overshoot(mover):
    mover.set_params(overshoot_chance=0.8, overshoot_range=(8, 20))

    canvas = np.full((CANVAS_H + 80, CANVAS_W, 3), (20, 20, 20), dtype=np.uint8)

    start_x, start_y = SCREEN_W // 2, SCREEN_H // 2
    end_x, end_y = start_x + 500, start_y - 300

    trajectory = mover.generate_trajectory(start_x, start_y, end_x, end_y)

    draw_crosshair(canvas[:CANVAS_H, :])
    draw_trajectory(canvas[:CANVAS_H, :], trajectory, (0, 200, 255))

    target_cx = int(end_x * CANVAS_SCALE)
    target_cy = int(end_y * CANVAS_SCALE)
    cv2.drawMarker(canvas[:CANVAS_H, :], (target_cx, target_cy), (0, 0, 255), cv2.MARKER_CROSS, 15, 2)

    cv2.putText(canvas, "Overshoot test (80% chance)", (10, CANVAS_H + 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)

    draw_speed_chart(canvas, trajectory, CANVAS_W - 310, CANVAS_H + 15, 300, 60)

    cv2.imshow("Human Mouse Trajectory", canvas)

    mover.set_params(overshoot_chance=0.25, overshoot_range=(3, 12))


def test_multi_target(mover):
    canvas = np.full((CANVAS_H + 80, CANVAS_W, 3), (20, 20, 20), dtype=np.uint8)

    targets = [
        (SCREEN_W // 2 + 300, SCREEN_H // 2 - 200),
        (SCREEN_W // 2 - 400, SCREEN_H // 2 + 100),
        (SCREEN_W // 2 + 100, SCREEN_H // 2 + 300),
        (SCREEN_W // 2 - 200, SCREEN_H // 2 - 350),
    ]

    draw_crosshair(canvas[:CANVAS_H, :])

    colors = [(0, 200, 255), (255, 200, 0), (0, 255, 200), (255, 100, 100)]
    current_x, current_y = SCREEN_W // 2, SCREEN_H // 2

    for i, (tx, ty) in enumerate(targets):
        trajectory = mover.generate_trajectory(current_x, current_y, tx, ty)
        draw_trajectory(canvas[:CANVAS_H, :], trajectory, colors[i], f"Move {i + 1}")
        current_x, current_y = tx, ty

    cv2.putText(canvas, "Multi-target sequence", (10, CANVAS_H + 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)

    cv2.imshow("Human Mouse Trajectory", canvas)


def main():
    print("=" * 50)
    print("  拟人化鼠标轨迹 - 可视化测试")
    print("=" * 50)
    print()

    mover = HumanMouseMover(seed=42)

    print("按键说明:")
    print("  1 - 单次轨迹（随机目标）")
    print("  2 - 对比模式（人类 vs 直线）")
    print("  3 - 过冲测试（80% 过冲概率）")
    print("  4 - 多目标连续移动")
    print("  r - 重新生成（当前模式）")
    print("  q - 退出")
    print()

    mode = "1"
    test_single_trajectory(mover)

    while True:
        key = cv2.waitKey(0) & 0xFF

        if key == ord("q"):
            break
        elif key == ord("1"):
            mode = "1"
            mover = HumanMouseMover()
            test_single_trajectory(mover)
        elif key == ord("2"):
            mode = "2"
            mover = HumanMouseMover()
            test_comparison(mover)
        elif key == ord("3"):
            mode = "3"
            mover = HumanMouseMover()
            test_overshoot(mover)
        elif key == ord("4"):
            mode = "4"
            mover = HumanMouseMover()
            test_multi_target(mover)
        elif key == ord("r"):
            mover = HumanMouseMover()
            if mode == "1":
                test_single_trajectory(mover)
            elif mode == "2":
                test_comparison(mover)
            elif mode == "3":
                test_overshoot(mover)
            elif mode == "4":
                test_multi_target(mover)

    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
