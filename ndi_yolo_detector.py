import time
import cv2
import numpy as np
import NDIlib as ndi
from ultralytics import YOLO

PERSON_CLASS_ID = 0
PERSON_CLASS_NAME = "person"

model = YOLO("yolov8n.pt")

if not ndi.initialize():
    print("NDI 初始化失败")
    exit()

MAX_FIND_RETRIES = 6
FIND_WAIT_MS = 5000

ndi_find = ndi.find_create_v2()
sources = []

for attempt in range(1, MAX_FIND_RETRIES + 1):
    print(f"等待发现 NDI 源... (第 {attempt}/{MAX_FIND_RETRIES} 次)")
    ndi.find_wait_for_sources(ndi_find, FIND_WAIT_MS)
    sources = ndi.find_get_current_sources(ndi_find)
    if sources:
        break

if not sources:
    print(f"经过 {MAX_FIND_RETRIES} 次尝试仍未找到 NDI 源，请检查发送端是否开启")
    ndi.find_destroy(ndi_find)
    ndi.destroy()
    exit()

print(f"找到 {len(sources)} 个 NDI 源:")
for i, src in enumerate(sources):
    print(f"  {i}: {src.ndi_name}")

chosen_source = sources[0]
recv_create_desc = ndi.RecvCreateV3()
recv_create_desc.source_to_connect_to = chosen_source
recv_create_desc.color_format = ndi.RECV_COLOR_FORMAT_BGRX_BGRA
recv_create_desc.bandwidth = ndi.RECV_BANDWIDTH_HIGHEST
ndi_recv = ndi.recv_create_v3(recv_create_desc)

print(f"已连接到源: {chosen_source.ndi_name}")
print("按 'q' 退出, 'f' 切换全屏, 'p' 暂停/继续")

frame_count = 0
fps_time = time.time()
display_fps = 0.0
paused = False

try:
    while True:
        t, v, a, m = ndi.recv_capture_v2(ndi_recv, 5000)

        if t == ndi.FRAME_TYPE_VIDEO:
            frame = v.data

            if not paused:
                frame_bgr = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

                results = model(frame_bgr, conf=0.5, iou=0.45, classes=[PERSON_CLASS_ID], verbose=False)

                annotated = results[0].plot()

                person_boxes = results[0].boxes
                person_count = len(person_boxes) if person_boxes is not None else 0

                info_lines = [
                    f"FPS: {display_fps:.1f}",
                    f"Persons: {person_count}",
                    f"Resolution: {v.xres}x{v.yres}",
                ]
                for i, line in enumerate(info_lines):
                    cv2.putText(
                        annotated, line, (10, 30 + i * 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2
                    )

                if person_count > 0:
                    for box in person_boxes:
                        x1, y1, x2, y2 = box.xyxy[0].cpu().numpy().astype(int)
                        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                        cv2.drawMarker(annotated, (cx, cy), (0, 0, 255), cv2.MARKER_CROSS, 20, 2)

                display_frame = annotated
            else:
                display_frame = frame[:, :, :3].copy() if frame.ndim == 3 else frame.copy()
                cv2.putText(display_frame, "PAUSED", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)

            cv2.imshow("NDI + YOLOv8", display_frame)
            ndi.recv_free_video_v2(ndi_recv, v)

            frame_count += 1
            elapsed = time.time() - fps_time
            if elapsed >= 1.0:
                display_fps = frame_count / elapsed
                frame_count = 0
                fps_time = time.time()
                print(f"FPS: {display_fps:.1f} | Persons: {person_count if not paused else '-'}")

        elif t == ndi.FRAME_TYPE_AUDIO:
            ndi.recv_free_audio_v2(ndi_recv, a)
        elif t == ndi.FRAME_TYPE_METADATA:
            ndi.recv_free_metadata(ndi_recv, m)
        elif t == ndi.FRAME_TYPE_ERROR:
            print("接收错误")
            break

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        elif key == ord("f"):
            fullscreen = cv2.getWindowProperty("NDI + YOLOv8", cv2.WND_PROP_FULLSCREEN)
            cv2.setWindowProperty("NDI + YOLOv8", cv2.WND_PROP_FULLSCREEN, 0 if fullscreen else cv2.WINDOW_FULLSCREEN)
        elif key == ord("p"):
            paused = not paused

except KeyboardInterrupt:
    print("\n用户中断")

finally:
    cv2.destroyAllWindows()
    ndi.recv_destroy(ndi_recv)
    ndi.find_destroy(ndi_find)
    ndi.destroy()
    print("资源已清理，程序退出")
