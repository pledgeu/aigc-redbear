# Face landmark model

MediaPipe Face Landmarker (float16) from Google AI Edge. Used locally in the browser to locate facial features for the character studio preview. Images are not sent to Google.

- Guide: https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker
- Model: https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task
- Runtime: @mediapipe/tasks-vision 0.10.32 (Apache-2.0), bundled through Vite; no runtime CDN dependency.

## Body preview

MediaPipe Pose Landmarker Lite (float16), loaded only when body preview is requested. Joint visibility checks gate the local body-width/waist/limb warps. Images stay in the browser during detection.

- Guide: https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker
- Model: https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task

## Editor cutout

The local preview uses Google MediaPipe Selfie Segmenter (float16, version 1) to separate a person from the background before framing or retouching. Original image bytes remain the reference for generation.

- Model: https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite
