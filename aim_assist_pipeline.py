import os
import sys
import time
import math
import queue
import threading
import cv2
import numpy as np
import yaml
from ultralytics import YOLO
from human_mouse import HumanMouseMover
from virtual_esp32 import VirtualESP32
from weapon_detector import WeaponDetector, WEAPON_UNKNOWN
from click_listener import ClickListener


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

        self.virtual_mouse_x = None
        self.virtual_mouse_y = None

        self.weapon_detector = WeaponDetector(config=self.config)
        self.click_listener = None
        self.click_port = 9999
        self.aim_active = False
        self.weapon_type = WEAPON_UNKNOWN
        self.weapon_detect_interval = 5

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

    def start_click_listener(self, port=None):
        click_cfg = self.config.get("click_listener", {})
        actual_port = port or click_cfg.get("port", self.click_port)

        self.click_listener = ClickListener(port=actual_port)
        self.click_listener.start()
        return actual_port

    def stop_click_listener(self):
        if self.click_listener:
            self.click_listener.stop()
            self.click_listener = None

    def switch_preset(self, name):
        config_path = self.config.get("_config_path")
        if config_path:
            self.mover.load_config(config_path, preset=name)
            self.preset_name = name

    def reset_mouse_position(self):
        self.virtual_mouse_x = None
        self.virtual_mouse_y = None

    def _check_aim_active(self):
        weapon_ok = self.weapon_detector.should_follow(self.weapon_type)

        click_ok = True
        if self.click_listener and self.click_listener.is_connected():
            click_ok = self.click_listener.is_left_pressed()

        if not weapon_ok:
            return False

        return click_ok

    def process_frame(self, frame, frame_w, frame_h):
        self.frame_count += 1

        if self.skip_frames > 0 and self.frame_count % (self.skip_frames + 1) != 0:
            return frame, None, 0, 0

        if self.frame_count % self.weapon_detect_interval == 0:
            self.weapon_type = self.weapon_detector.detect(frame)

        self.aim_active = self._check_aim_active()

        results = self.model(frame, conf=self.confidence, iou=self.iou_threshold,
                             classes=self.target_classes, verbose=False)

        person_boxes = results[0].boxes
        person_count = len(person_boxes) if person_boxes is not None else 0

        target = self.locker.update(person_boxes, frame_w, frame_h)

        mouse_dx, mouse_dy = 0, 0
        if target is not None and self.aim_active:
            x1, y1, x2, y2 = target.xyxy[0].cpu().numpy().astype(int)
            target_cx = (x1 + x2) // 2
            target_cy = (y1 + y2) // 2

            if self.virtual_mouse_x is None:
                self.virtual_mouse_x = frame_w // 2
                self.virtual_mouse_y = frame_h // 2

            steps = self.mover.generate_move_steps(
                self.virtual_mouse_x, self.virtual_mouse_y, target_cx, target_cy,
                step_interval_ms=8
            )

            if steps:
                for step in steps:
                    if self.serial_out:
                        self.serial_out.send_move(step["dx"], step["dy"])

                mouse_dx = sum(s["dx"] for s in steps)
                mouse_dy = sum(s["dy"] for s in steps)
                self.virtual_mouse_x += mouse_dx
                self.virtual_mouse_y += mouse_dy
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

    def process_frame_synthetic(self, frame, frame_w, frame_h, boxes):
        self.frame_count += 1

        if self.skip_frames > 0 and self.frame_count % (self.skip_frames + 1) != 0:
            return frame, None, 0, 0

        self.aim_active = self._check_aim_active()

        person_count = len(boxes) if boxes else 0
        target = self.locker.update(boxes, frame_w, frame_h)

        mouse_dx, mouse_dy = 0, 0
        if target is not None and self.aim_active:
            x1, y1, x2, y2 = target.xyxy[0].cpu().numpy().astype(int)
            target_cx = (x1 + x2) // 2
            target_cy = (y1 + y2) // 2

            if self.virtual_mouse_x is None:
                self.virtual_mouse_x = frame_w // 2
                self.virtual_mouse_y = frame_h // 2

            steps = self.mover.generate_move_steps(
                self.virtual_mouse_x, self.virtual_mouse_y, target_cx, target_cy,
                step_interval_ms=8
            )

            if steps:
                for step in steps:
                    if self.serial_out:
                        self.serial_out.send_move(step["dx"], step["dy"])

                mouse_dx = sum(s["dx"] for s in steps)
                mouse_dy = sum(s["dy"] for s in steps)
                self.virtual_mouse_x += mouse_dx
                self.virtual_mouse_y += mouse_dy
                self.total_moves += len(steps)
                self.total_distance += math.hypot(mouse_dx, mouse_dy)

        annotated = frame.copy()
        if boxes:
            for box in boxes:
                bx1, by1, bx2, by2 = box.xyxy[0].cpu().numpy().astype(int)
                cv2.rectangle(annotated, (bx1, by1), (bx2, by2), (0, 255, 0), 2)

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

            if self.virtual_mouse_x is not None:
                vmx, vmy = int(self.virtual_mouse_x), int(self.virtual_mouse_y)
                cv2.arrowedLine(frame, (vmx, vmy),
                                (vmx + mouse_dx, vmy + mouse_dy),
                                (0, 255, 255), 2, tipLength=0.3)
                cv2.drawMarker(frame, (vmx, vmy), (255, 0, 255), cv2.MARKER_DIAMOND, 10, 2)
            else:
                cv2.arrowedLine(frame, (center_x, center_y),
                                (center_x + mouse_dx, center_y + mouse_dy),
                                (0, 255, 255), 2, tipLength=0.3)

        info = [
            f"FPS: {self.display_fps:.1f}",
            f"Persons: {person_count}",
            f"Preset: {self.preset_name}",
            f"Locked: {'YES' if target is not None else 'NO'}",
            f"Weapon: {self.weapon_type}",
            f"Aim: {'ACTIVE' if self.aim_active else 'PAUSED'}",
            f"Mouse: ({self.virtual_mouse_x:.0f}, {self.virtual_mouse_y:.0f})" if self.virtual_mouse_x is not None else "Mouse: center",
            f"Moves: {self.total_moves}",
            f"Dist: {self.total_distance:.0f}px",
        ]
        for i, line in enumerate(info):
            color = (0, 255, 0)
            if "PAUSED" in line:
                color = (0, 200, 200)
            elif "ACTIVE" in line:
                color = (0, 255, 0)
            cv2.putText(frame, line, (10, 25 + i * 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        if self.serial_out:
            cv2.putText(frame, "SERIAL: CONNECTED", (frame_w - 220, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        else:
            cv2.putText(frame, "SERIAL: SIMULATION", (frame_w - 220, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 200), 2)

        return frame


def run_with_ndi(pipeline):
    import NDIlib as ndi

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
    last_frame = None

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

                last_frame = frame_bgr.copy()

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
                pipeline.reset_mouse_position()
            elif key == ord("w"):
                from weapon_detector import WeaponROISelector
                selector = WeaponROISelector(pipeline.weapon_detector)
                cv2.destroyAllWindows()
                selector.select_roi(frame)
                print(f"武器 ROI 已设置: {pipeline.weapon_detector.roi}")
            elif key == ord("t"):
                tmpl = pipeline.weapon_detector.capture_template(frame, "gun")
                if tmpl is not None:
                    print(f"枪械模板已添加 (共 {len(pipeline.weapon_detector.gun_templates)} 个)")
                else:
                    print("请先用 'w' 设置 ROI 区域")
            elif key == ord("g"):
                tmpl = pipeline.weapon_detector.capture_template(frame, "grenade")
                if tmpl is not None:
                    print(f"投掷物模板已添加 (共 {len(pipeline.weapon_detector.grenade_templates)} 个)")
                else:
                    print("请先用 'w' 设置 ROI 区域")
            elif key == ord("a"):
                pipeline.aim_active = not pipeline.aim_active
                status = "手动开启" if pipeline.aim_active else "手动关闭"
                print(f"瞄准: {status}")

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
                if mode == 2:
                    boxes = synth.get_boxes()
                    display, target, dx, dy = pipeline.process_frame_synthetic(frame, frame_w, frame_h, boxes)
                else:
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
                pipeline.reset_mouse_position()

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

    pipeline.start_click_listener()

    print()
    print("按键:")
    print("  1/2/3/4 - 切换预设 (default/first_lock/tracking/flick_shot)")
    print("  p - 暂停/继续")
    print("  r - 重置锁定目标")
    print("  w - 选择武器图标 ROI 区域")
    print("  t - 截取当前 ROI 为枪械模板")
    print("  g - 截取当前 ROI 为投掷物模板")
    print("  a - 手动切换瞄准开关")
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
        pipeline.stop_click_listener()
        if esp32:
            esp32.stop()
            print("[虚拟串口] 已关闭")

    print(f"统计: 移动 {pipeline.total_moves} 次, 总距离 {pipeline.total_distance:.0f}px")


if __name__ == "__main__":
    main()
