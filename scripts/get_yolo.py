#!/usr/bin/env python3

from ultralytics import YOLO

# Use YOLO11n or YOLOv8n (Nano is ideal for Cortex-A53)
model = YOLO("yolo11n.pt")  # or "yolov8n.pt"

# Option A: Standard FP32 / FP16 TFLite model
model.export(format="tflite")#, imgsz=320)

# Option B: INT8 Quantized (Highly recommended for Cortex-A53 CPU performance)
# INT8 uses calibration data (automatically downloads a sample subset of COCO)
model.export(format="tflite", int8=True)#, imgsz=320)
