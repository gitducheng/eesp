import os
import sys
import time
import json
import cv2
import numpy as np
import NDIlib as ndi


class DataCollector:
    def __init__(self, output_dir="./datasets/raw"):
        self.output_dir = output_dir
        self.auto_interval = 30
        self.scene_name = "default"
        self.frame_count = 0
        self.saved_count = 0
        self.manual_count = 0
        self.recording = False
        self.scenes = {}

        os.makedirs(output_dir, exist_ok=True)

    def set_scene(self, name):
        self.scene_name = name
        scene_dir = os.path.join(self.output_dir, name)
        os.makedirs(scene_dir, exist_ok=True)

        if name not in self.scenes:
            self.scenes[name] = {"auto": 0, "manual": 0}

        print(f"[场景] 切换到: {name}")

    def save_frame(self, frame, mode="auto"):
        timestamp = int(time.time() * 1000)

        if mode == "auto":
            self.scenes[self.scene_name]["auto"] += 1
            idx = self.scenes[self.scene_name]["auto"]
            filename = f"{self.scene_name}_auto_{idx:05d}.jpg"
        else:
            self.scenes[self.scene_name]["manual"] += 1
            idx = self.scenes[self.scene_name]["manual"]
            filename = f"{self.scene_name}_manual_{idx:05d}.jpg"

        filepath = os.path.join(self.output_dir, self.scene_name, filename)
        cv2.imwrite(filepath, frame, [cv2.IMWRITE_JPEG_QUALITY, 95])

        self.saved_count += 1
        if mode == "manual":
            self.manual_count += 1

        return filepath

    def should_auto_save(self):
        if not self.recording:
            return False
        if self.frame_count % self.auto_interval == 0:
            return True
        return False

    def get_stats(self):
        return {
            "total_frames": self.frame_count,
            "total_saved": self.saved_count,
            "manual_saved": self.manual_count,
            "auto_interval": self.auto_interval,
            "recording": self.recording,
            "current_scene": self.scene_name,
            "scenes": dict(self.scenes),
        }

    def save_metadata(self):
        meta_path = os.path.join(self.output_dir, "metadata.json")
        with open(meta_path, "w") as f:
            json.dump(self.get_stats(), f, indent=2, ensure_ascii=False)


SCENES_HELP = """
场景快捷键:
  F1 - general    (通用场景)
  F2 - close      (近距离战斗)
  F3 - mid        (中距离战斗)
  F4 - far        (远距离战斗)
  F5 - indoor     (室内场景)
  F6 - outdoor    (室外场景)
"""

SCENE_MAP = {
    1: "general",
    2: "close",
    3: "mid",
    4: "far",
    5: "indoor",
    6: "outdoor",
}


def run_ndi_collector(collector):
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

    fps_time = time.time()
    fps_count = 0
    display_fps = 0.0

    try:
        while True:
            t, v, a, m = ndi.recv_capture_v2(ndi_recv, 5000)

            if t == ndi.FRAME_TYPE_VIDEO:
                frame = v.data
                frame_h, frame_w = frame.shape[:2]
                frame_bgr = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

                collector.frame_count += 1

                if collector.should_auto_save():
                    path = collector.save_frame(frame_bgr, mode="auto")

                display = frame_bgr.copy()
                draw_overlay(display, collector, display_fps, frame_w, frame_h)

                cv2.imshow("Data Collector", display)
                ndi.recv_free_video_v2(ndi_recv, v)

                fps_count += 1
                elapsed = time.time() - fps_time
                if elapsed >= 1.0:
                    display_fps = fps_count / elapsed
                    fps_count = 0
                    fps_time = time.time()

            elif t == ndi.FRAME_TYPE_AUDIO:
                ndi.recv_free_audio_v2(ndi_recv, a)
            elif t == ndi.FRAME_TYPE_METADATA:
                ndi.recv_free_metadata(ndi_recv, m)
            elif t == ndi.FRAME_TYPE_ERROR:
                break

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break
            elif key == ord("s"):
                path = collector.save_frame(frame_bgr, mode="manual")
                print(f"[手动] 已保存: {path}")
            elif key == ord("r"):
                collector.recording = not collector.recording
                status = "开始录制" if collector.recording else "暂停录制"
                print(f"[录制] {status}")
            elif key == ord("+") or key == ord("="):
                collector.auto_interval = max(5, collector.auto_interval - 5)
                print(f"[设置] 自动抽帧间隔: 每 {collector.auto_interval} 帧")
            elif key == ord("-"):
                collector.auto_interval = min(300, collector.auto_interval + 5)
                print(f"[设置] 自动抽帧间隔: 每 {collector.auto_interval} 帧")
            elif key in (1, 2, 3, 4, 5, 6):
                scene_name = SCENE_MAP.get(key)
                if scene_name:
                    collector.set_scene(scene_name)

    except KeyboardInterrupt:
        pass
    finally:
        collector.save_metadata()
        cv2.destroyAllWindows()
        ndi.recv_destroy(ndi_recv)
        ndi.find_destroy(ndi_find)
        ndi.destroy()


def run_local_collector(collector, mode=2):
    if mode == 2:
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("无法打开摄像头，使用合成测试帧")
            cap = None
        else:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            print("摄像头模式 (1280x720)")
    elif mode == 3:
        path = input("视频文件路径: ").strip()
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            print(f"无法打开: {path}")
            return
        print("视频文件模式")
    else:
        return

    fps_time = time.time()
    fps_count = 0
    display_fps = 0.0

    try:
        while True:
            if cap is not None:
                ret, frame_bgr = cap.read()
                if not ret:
                    break
            else:
                frame_bgr = np.full((720, 1280, 3), (40, 40, 40), dtype=np.uint8)
                cv2.putText(frame_bgr, f"Test Frame {collector.frame_count}", (500, 360),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (200, 200, 200), 2)

            frame_h, frame_w = frame_bgr.shape[:2]
            collector.frame_count += 1

            if collector.should_auto_save():
                path = collector.save_frame(frame_bgr, mode="auto")

            display = frame_bgr.copy()
            draw_overlay(display, collector, display_fps, frame_w, frame_h)

            cv2.imshow("Data Collector", display)

            fps_count += 1
            elapsed = time.time() - fps_time
            if elapsed >= 1.0:
                display_fps = fps_count / elapsed
                fps_count = 0
                fps_time = time.time()

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break
            elif key == ord("s"):
                path = collector.save_frame(frame_bgr, mode="manual")
                print(f"[手动] 已保存: {path}")
            elif key == ord("r"):
                collector.recording = not collector.recording
                status = "开始录制" if collector.recording else "暂停录制"
                print(f"[录制] {status}")
            elif key == ord("+") or key == ord("="):
                collector.auto_interval = max(5, collector.auto_interval - 5)
                print(f"[设置] 自动抽帧间隔: 每 {collector.auto_interval} 帧")
            elif key == ord("-"):
                collector.auto_interval = min(300, collector.auto_interval + 5)
                print(f"[设置] 自动抽帧间隔: 每 {collector.auto_interval} 帧")

    except KeyboardInterrupt:
        pass
    finally:
        collector.save_metadata()
        cv2.destroyAllWindows()
        if cap:
            cap.release()


def draw_overlay(frame, collector, fps, frame_w, frame_h):
    rec_color = (0, 0, 255) if collector.recording else (100, 100, 100)
    cv2.circle(frame, (frame_w - 30, 30), 10, rec_color, -1)

    if collector.recording and collector.frame_count % 30 < 15:
        cv2.circle(frame, (frame_w - 30, 30), 12, (0, 0, 255), 2)

    lines = [
        f"FPS: {fps:.1f}",
        f"Scene: {collector.scene_name}",
        f"Interval: {collector.auto_interval} frames",
        f"Saved: {collector.saved_count} (Manual: {collector.manual_count})",
        f"REC: {'ON' if collector.recording else 'OFF'}",
    ]

    for i, line in enumerate(lines):
        color = (0, 255, 0) if "ON" in line else (200, 200, 200)
        cv2.putText(frame, line, (10, 25 + i * 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

    help_text = "[R]REC [S]Save [+/-]Interval [Q]Quit"
    cv2.putText(frame, help_text, (10, frame_h - 15),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (150, 150, 150), 1)


def main():
    print("=" * 55)
    print("   NDI 数据采集工具 - 游戏素材录制")
    print("=" * 55)
    print()

    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "raw")

    if len(sys.argv) > 2:
        output_dir = sys.argv[2]

    collector = DataCollector(output_dir=output_dir)
    collector.set_scene("general")

    print(f"输出目录: {output_dir}")
    print()
    print("输入模式:")
    print("  1 - NDI 接收 (游戏电脑)")
    print("  2 - 摄像头")
    print("  3 - 视频文件")
    print()

    if len(sys.argv) > 1:
        mode = int(sys.argv[1])
    else:
        mode = int(input("选择 (1/2/3): ").strip())

    print()
    print("按键说明:")
    print("  r - 开始/暂停自动录制")
    print("  s - 手动截取当前帧")
    print("  + / - - 调整自动抽帧间隔 (当前: 每30帧)")
    print("  q - 退出并保存元数据")
    print()
    print(SCENES_HELP)

    if mode == 1:
        run_ndi_collector(collector)
    elif mode in (2, 3):
        run_local_collector(collector, mode)

    stats = collector.get_stats()
    print()
    print("=" * 55)
    print("  采集完成 - 统计")
    print("=" * 55)
    print(f"  总帧数:   {stats['total_frames']}")
    print(f"  保存图片: {stats['total_saved']}")
    print(f"  手动截取: {stats['manual_saved']}")
    print(f"  场景分布:")
    for scene, counts in stats.get("scenes", {}).items():
        total = counts["auto"] + counts["manual"]
        print(f"    {scene}: {total} 张 (自动 {counts['auto']}, 手动 {counts['manual']})")
    print()
    print(f"  数据目录: {output_dir}")
    print()
    print("下一步:")
    print("  1. 用 Roboflow (https://roboflow.com) 上传图片并标注")
    print("  2. 导出为 YOLO 格式")
    print("  3. 在 3060 Ti 上训练: python train_model.py")


if __name__ == "__main__":
    main()
