# Third-party software in the Windows release

The Windows release of bf6-shorts bundles the programs and libraries below. bf6-shorts
itself is under the MIT License (see `LICENSE`). Each component keeps its own license.

## Programs in `tools/`

| Component | License | Source |
|---|---|---|
| FFmpeg 9.1 (Gyan.dev "full_build-shared" build) in `tools/ffmpeg/` | GPL v3; license text in `tools/ffmpeg/LICENSE.txt` | https://ffmpeg.org/download.html, build from https://www.gyan.dev/ffmpeg/builds/ and https://github.com/GyanD/codexffmpeg |
| Tesseract OCR 5.4.0 (UB-Mannheim Windows build) and its libraries in `tools/tesseract/` | Apache 2.0; license text in `tools/tesseract/LICENSE.txt` | https://github.com/tesseract-ocr/tesseract, build from https://github.com/UB-Mannheim/tesseract |

FFmpeg and Tesseract are separate programs that bf6-shorts runs; they are shipped unmodified.
The corresponding FFmpeg source code is available from the links above.

## Bundled in `bf6-shorts.exe` and `_internal/`

| Component | License | Source |
|---|---|---|
| Python 3.12 | PSF License | https://www.python.org |
| OpenCV (opencv-python), which includes its own LGPL FFmpeg build | Apache 2.0 (FFmpeg parts: LGPL 2.1) | https://github.com/opencv/opencv-python |
| NumPy | BSD 3-Clause | https://numpy.org |
| SciPy | BSD 3-Clause | https://scipy.org |
| PyYAML | MIT | https://github.com/yaml/pyyaml |
| RapidFuzz | MIT | https://github.com/rapidfuzz/RapidFuzz |
| Fonts for thumbnails and the texts on a short: Anton, Bangers, Bebas Neue, Montserrat, Open Sans, Oswald, Roboto | SIL Open Font License 1.1; license texts in `_internal/bf6/web/fonts/` | https://fontsource.org |
| PyInstaller bootloader | GPL 2.0 with an exception that allows distribution with any program | https://pyinstaller.org |

## Downloaded only when you enable subtitles, to `work/speech/`

| Component | License | Source |
|---|---|---|
| transcribe.cpp 0.6.0 (`transcribe-cpp`, `transcribe-cpp-native`) | MIT; license text in its folder | https://github.com/handy-computer/transcribe.cpp |
| Parakeet Ultra, a speech model by Moondream, further trained from NVIDIA's Parakeet; made smaller (8 bits) by handy-computer | CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/) | https://huggingface.co/moondream/parakeet-ultra, as https://huggingface.co/handy-computer/parakeet-ultra-gguf |

## Downloaded only when you switch on title ideas, to `work/titles/`

| Component | License | Source |
|---|---|---|
| llama.cpp b13735, with Vulkan | MIT | https://github.com/ggml-org/llama.cpp |
| LLVM OpenMP runtime, in the same download | Apache 2.0 with LLVM exceptions; license text in its folder | https://openmp.llvm.org |
| Gemma 4 12B, a language model by Google, in its own 4-bit version | Apache 2.0 | https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf |

## Downloaded only when you first remove voices, to `work/voices/`

| Component | License | Source |
|---|---|---|
| ONNX Runtime 1.24.4 (`onnxruntime-directml`; on Linux `onnxruntime`) | MIT; license text in its folder | https://github.com/microsoft/onnxruntime |
| DirectML, in the same download on Windows | Microsoft Software License Terms | https://www.nuget.org/packages/Microsoft.AI.DirectML |
| Bandit v2 by Karn N. Watcharasupat, Chih-Wei Wu and Iroro Orife, only its part for speech, converted to ONNX | CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/) | https://zenodo.org/records/12701995, as https://huggingface.co/gagni/bandit-v2-speech-onnx |

## YouTube's logo

`_internal/bf6/web/youtube-logo.png` is YouTube's own logo, made smaller, used under YouTube's
[branding guidelines](https://developers.google.com/youtube/terms/branding-guidelines). YouTube is a
trademark of Google LLC, which doesn't endorse bf6-shorts.

## Game images

bf6-shorts is an unofficial fan tool, not affiliated with or endorsed by Electronic Arts
Inc. or DICE. The weapon icons in `icons/` and the kill-feed images in `assets/` are captured
from Battlefield 6 and belong to Electronic Arts.
