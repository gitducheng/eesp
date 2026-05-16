import os
import sys
import time
import math
import queue
import threading
import cv2
import numpy as np
import yaml
import NDIlib as ndi
from ultralytics import YOLO
from human_mouse import HumanMouseMover
from virtual_esp32 import VirtualESP32


class TargetLocker:
    def __init__(self):
        self.locked_id = None
        self.locked_box = None
        self.lock_duration = 0.0
        self.sticky_frames = 0
        self.max_sticky_frames = 15
        self.iou_threshold = 0.3

    def update(self, boxes, frame_w, frame_h):
        if boxes is None or len(boxes) == 0:
            self.sticky_frames += 1
            if self.sticky_frames > self.max_sticky_frames:
                self.locked_id = None
                self.locked_box = None
            return self.locked_box

        self.sticky_frames = 0

        if self.locked_box is not None:
            best_iou = 0
            best_idx = -1
            for i, box in enumerate(boxes):
                iou = self._calc_iou(self.locked_box, box)
                if iou > best_iou:
                    best_iou = iou
                    best_idx = i

            if best_iou > self.iou_threshold:
                self.locked_box = boxes[best_idx]
                return self.locked_box

        self.locked_id = None
        self.locked_box = self._select_best(boxes, frame_w, frame_h)
        return self.locked_box

    def _select_best(self, boxes, frame_w, frame_h):
        center_x, center_y = frame_w // 2, frame_h // 2
        best_box = None
        best_score = -1

        for box in boxes:
            x1, y1, x2, y2 = box.xyxy[0].cpu().numpy().astype(int)
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            area = (x2 - x1) * (y2 - y1)
            dist = math.hypot(cx - center_x, cy - center_y)

            score = area * 0.3 / max(dist, 1) * 0.7

            if box.conf is not None:
                score *= float(box.conf[0])

            if score > best_score:
                best_score = score
                best_box = box

        return best_box

    def _calc_iou(self, box_a, box_b):
        a = box_a.xyxy[0].cpu().numpy()
        b = box_b.xyxy[0].cpu().numpy()

        x1 = max(a[0], b[0])
        y1 = max(a[1], b[1])
        x2 = min(a[2], b[2])
        y2 = min(a[3], b[3])

        inter = max(0, x2 - x1) * max(0, y2 - y1)
        area_a = (a[2] - a[0]) * (a[3] - a[1])
        area_b = (b[2] - b[0]) * (b[3] - b[1])
        union = area_a + area_b - inter

        return inter / union if union > 0 else 0

    def reset(self):
        self.locked_id = None
        self.locked_box = None
        self.sticky_frames = 0


class SerialOutput:
    def __init__(self, port=None, baud_rate=115200):
        self.port = port
        self.baud_rate = baud_rate
        self.serial = None
        self.command_queue = queue.Queue()
        self.running = False
        self.thread = None
        self.commands_sent = 0

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
        if self.serial:
            self.serial.close()

    def send_move(self, dx, dy):
        self.command_queue.put(("M", dx, dy))

    def send_click(self, button=1):
        self.command_queue.put(("C", button))

    def send_release(self):
        self.command_queue.put(("R",))

    def _worker(self):
        if self.port:
            try:
                import serial as pyserial
                self.serial = pyserial.Serial(self.port, self.baud_rate, timeout=0.1)
                time.sleep(2)
            except Exception as e:
                print(f"[串口] 连接失败: {e}")
                self.serial = None

        while self.running:
            try:
                cmd = self.command_queue.get(timeout=0.05)
                self._execute(cmd)
            except queue.Empty:
                continue

    def _execute(self, cmd):
        self.commands_sent += 1

        if cmd[0] == "M":
            _, dx, dy = cmd
            dx = max(-127, min(127, int(dx)))
            dy = max(-127, min(127, int(dy)))
            msg = f"M{dx},{dy}\n"

            if self.serial:
                try:
                    self.serial.write(msg.encode())
                    self.serial.flush()
                except Exception:
                    pass

        elif cmd[0] == "C":
            msg = f"C{cmd[1]}\n"
            if self.serial:
                try:
                    self.serial.write(msg.encode())
                except Exception:
                    pass

        elif cmd[0] == "R":
            if self.serial:
                try:
                    self.serial.write(b"R\n")
                except Exception:
                    pass


class AimAssistPipeline:
    def __init__(self, config_path=None):
        self.config = self._load_config(config_path)

        game_cfg = self.config.get("game", {})
        self.screen_w = game_cfg.get("screen_width", 1920)
        self.screen_h = game_cfg.get("screen_height", 1080)

        det_cfg = self.config.get("detection", {})
        model_path = det_cfg.get("model_path", "yolov8n.pt")
        self.confidence = det_cfg.get("confidence", 0.5)
        self.iou_threshold = det_cfg.get("iou_threshold", 0.45)
        self.target_classes = det_cfg.get("target_classes", [0])
        self.skip_frames = det_cfg.get("skip_frames", 0)

        self.model = YOLO(model_path)
        self.mover = HumanMouseMover(preset="default", config_path=config_path)
        self.locker = TargetLocker()
        self.serial_out = None

        self.frame_count = 0
        self.fps_time = time.time()
        self.display_fps = 0.0
        self.paused = False
        self.preset_name = "default"

        self.total_moves = 0
        self.total_distance = 0.0

    def _load_config(self, config_path):
        if config_path and os.path.exists(config_path):
            with open(config_path, "r") as f:
                return yaml.safe_load(f)
        return {}

    def start_serial(self, port=None):
        serial_cfg = self.config.get("serial", {})
        baud = serial_cfg.get("baud_rate", 115200)
        actual_port = port or serial_cfg.get("port", "auto")

        if actual_port == "auto":
            actual_port = None

        self.serial_out = SerialOutput(port=actual_port, baud_rate=baud)
        self.serial_out.start()
        return actual_port

    def switch_preset(self, name):
        config_path = self.config.get("_config_path")
        if config_path:
            self.mover.load_config(config_path, preset=name)
            self.preset_name = name

    def process_frame(self, frame, frame_w, frame_h):
        self.frame_count += 1

        if self.skip_frames > 0 and self.frame_count % (self.skip_frames + 1) != 0:
            return frame, None, 0, 0

        results = self.model(frame, conf=self.confidence, iou=self.iou_threshold,
                             classes=self.target_classes, verbose=False)

        person_boxes = results[0].boxes
        person_count = len(person_boxes) if person_boxes is not None else 0

        target = self.locker.update(person_boxes, frame_w, frame_h)

        mouse_dx, mouse_dy = 0, 0
        if target is not None:
            x1, y1, x2, y2 = target.xyxy[0].cpu().numpy().astype(int)
            target_cx = (x1 + x2) // 2
            target_cy = (y1 + y2) // 2

            center_x, center_y = frame_w // 2, frame_h // 2

            steps = self.mover.generate_move_steps(
                center_x, center_y, target_cx, target_cy,
                step_interval_ms=8
            )

            if steps:
                for step in steps:
                    if self.serial_out:
                        self.serial_out.send_move(step["dx"], step["dy"])

                last_step = steps[-1]
                mouse_dx = sum(s["dx"] for s in steps)
                mouse_dy = sum(s["dy"] for s in steps)
                self.total_moves += len(steps)
                self.total_distance += math.hypot(mouse_dx, mouse_dy)

        annotated = results[0].plot()
        annotated = self._draw_hud(annotated, target, mouse_dx, mouse_dy,
                                    person_count, frame_w, frame_h)

        elapsed = time.time() - self.fps_time
        if elapsed >= 1.0:
            self.display_fps = self.frame_count / elapsed
            self.frame_count = 0
            self.fps_time = time.time()

        return annotated, target, mouse_dx, mouse_dy

    def _draw_hud(self, frame, target, mouse_dx, mouse_dy, person_count, frame_w, frame_h):
        center_x, center_y = frame_w // 2, frame_h // 2

        cv2.line(frame, (center_x - 20, center_y), (center_x + 20, center_y), (0, 255, 0), 1)
        cv2.line(frame, (center_x, center_y - 20), (center_x, center_y + 20), (0, 255, 0), 1)

        if target is not None:
            x1, y1, x2, y2 = target.xyxy[0].cpu().numpy().astype(int)
            tcx, tcy = (x1 + x2) // 2, (y1 + y2) // 2

            color = (0, 255, 0) if self.locker.sticky_frames == 0 else (0, 200, 200)
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
            cv2.drawMarker(frame, (tcx, tcy), (0, 0, 255), cv2.MARKER_CROSS, 20, 2)

            cv2.arrowedLine(frame, (center_x, center_y),
                            (center_x + mouse_dx, center_y + mouse_dy),
                            (0, 255, 255), 2, tipLength=0.3)

        info = [
            f"FPS: {self.display_fps:.1f}",
            f"Persons: {person_count}",
            f"Preset: {self.preset_name}",
            f"Locked: {'YES' if target is not None else 'NO'}",
            f"Moves: {self.total_moves}",
            f"Dist: {self.total_distance:.0f}px",
        ]
        for i, line in enumerate(info):
            cv2.putText(frame, line, (10, 25 + i * 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

        if self.serial_out:
            cv2.putText(frame, "SERIAL: CONNECTED", (frame_w - 220, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        else:
            cv2.putText(frame, "SERIAL: SIMULATION", (frame_w - 220, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 200), 2)

        return frame


def run_with_ndi(pipeline):
    if not ndi.initialize():
        print("NDI 初始化失败")
        return

    ndi_find = ndi.find_create_v2()
    print("等待发现 NDI 源...")

    for attempt in range(6):
        print(f"  第 {attempt + 1}/6 次...")
        ndi.find_wait_for_sources(ndi_find, 5000)
        sources = ndi.find_get_current_sources(ndi_find)
        if sources:
            break

    if not sources:
        print("未找到 NDI 源")
        ndi.find_destroy(ndi_find)
        ndi.destroy()
        return

    print(f"找到 {len(sources)} 个 NDI 源:")
    for i, src in enumerate(sources):
        print(f"  {i}: {src.ndi_name}")

    chosen = sources[0]
    recv_desc = ndi.RecvCreateV3()
    recv_desc.source_to_connect_to = chosen
    recv_desc.color_format = ndi.RECV_COLOR_FORMAT_BGRX_BGRA
    recv_desc.bandwidth = ndi.RECV_BANDWIDTH_HIGHEST
    ndi_recv = ndi.recv_create_v3(recv_desc)

    print(f"已连接: {chosen.ndi_name}")

    try:
        while True:
            t, v, a, m = ndi.recv_capture_v2(ndi_recv, 5000)

            if t == ndi.FRAME_TYPE_VIDEO:
                frame = v.data
                frame_h, frame_w = frame.shape[:2]
                frame_bgr = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

                if not pipeline.paused:
                    display, target, dx, dy = pipeline.process_frame(frame_bgr, frame_w, frame_h)
                else:
                    display = frame_bgr.copy()
                    cv2.putText(display, "PAUSED", (10, 25),
                                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)

                cv2.imshow("Aim Assist Pipeline", display)
                ndi.recv_free_video_v2(ndi_recv, v)

            elif t == ndi.FRAME_TYPE_AUDIO:
                ndi.recv_free_audio_v2(ndi_recv, a)
            elif t == ndi.FRAME_TYPE_METADATA:
                ndi.recv_free_metadata(ndi_recv, m)
            elif t == ndi.FRAME_TYPE_ERROR:
                break

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("p"):
                pipeline.paused = not pipeline.paused
            elif key == ord("1"):
                pipeline.switch_preset("default")
                print("切换预设: default")
            elif key == ord("2"):
                pipeline.switch_preset("first_lock")
                print("切换预设: first_lock")
            elif key == ord("3"):
                pipeline.switch_preset("tracking")
                print("切换预设: tracking")
            elif key == ord("4"):
                pipeline.switch_preset("flick_shot")
                print("切换预设: flick_shot")
            elif key == ord("r"):
                pipeline.locker.reset()
                print("重置锁定")

    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        ndi.recv_destroy(ndi_recv)
        ndi.find_destroy(ndi_find)
        ndi.destroy()


def run_with_local(pipeline, mode=2):
    if mode == 1:
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("无法打开摄像头")
            return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        print("摄像头模式 (1280x720)")
    elif mode == 2:
        from ndi_yolo_local_test import SyntheticTarget
        synth = SyntheticTarget(1280, 720)
        cap = None
        print("合成视频模式 (1280x720)")
    elif mode == 3:
        path = input("视频文件路径: ").strip()
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            print(f"无法打开: {path}")
            return
        print(f"视频模式")
    else:
        return

    try:
        while True:
            if mode in (1, 3):
                ret, frame = cap.read()
                if not ret:
                    if mode == 3:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        continue
                    break
            else:
                frame = synth.generate_frame()

            frame_h, frame_w = frame.shape[:2]

            if not pipeline.paused:
                display, target, dx, dy = pipeline.process_frame(frame, frame_w, frame_h)
            else:
                display = frame.copy()
                cv2.putText(display, "PAUSED", (10, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)

            cv2.imshow("Aim Assist Pipeline", display)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("p"):
                pipeline.paused = not pipeline.paused
            elif key == ord("1"):
                pipeline.switch_preset("default")
            elif key == ord("2"):
                pipeline.switch_preset("first_lock")
            elif key == ord("3"):
                pipeline.switch_preset("tracking")
            elif key == ord("4"):
                pipeline.switch_preset("flick_shot")
            elif key == ord("r"):
                pipeline.locker.reset()

    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        if cap:
            cap.release()


def main():
    print("=" * 55)
    print("   端到端集成: NDI → YOLO → 锁定 → 拟人化 → 串口")
    print("=" * 55)
    print()

    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.yaml")

    pipeline = AimAssistPipeline(config_path=config_path)

    print("输入模式:")
    print("  1 - NDI 接收")
    print("  2 - 合成视频 (本地测试)")
    print("  3 - 摄像头")
    print("  4 - 视频文件")
    print()

    if len(sys.argv) > 1:
        mode = int(sys.argv[1])
    else:
        mode = int(input("选择 (1/2/3/4): ").strip())

    use_virtual_serial = mode == 2
    esp32 = None

    if use_virtual_serial:
        print()
        print("[虚拟串口] 启动 ESP32-S3 模拟器...")
        esp32 = VirtualESP32()
        port = esp32.start()
        print(f"[虚拟串口] 端口: {port}")
        time.sleep(0.5)
        pipeline.start_serial(port=port)
    else:
        pipeline.start_serial()

    print()
    print("按键:")
    print("  1/2/3/4 - 切换预设 (default/first_lock/tracking/flick_shot)")
    print("  p - 暂停/继续")
    print("  r - 重置锁定目标")
    print("  q - 退出")
    print()

    try:
        if mode == 1:
            run_with_ndi(pipeline)
        elif mode in (2, 3, 4):
            run_with_local(pipeline, mode)
    finally:
        if pipeline.serial_out:
            pipeline.serial_out.stop()
            print(f"[串口] 已发送 {pipeline.serial_out.commands_sent} 条命令")
        if esp32:
            esp32.stop()
            print("[虚拟串口] 已关闭")

    print(f"统计: 移动 {pipeline.total_moves} 次, 总距离 {pipeline.total_distance:.0f}px")


if __name__ == "__main__":
    main()
