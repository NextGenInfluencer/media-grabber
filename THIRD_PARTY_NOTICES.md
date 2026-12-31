# Third-Party Notices

Media Grabber is built on open-source software. This file lists the
components that ship with the Windows installer, the optional components the app can
install for you (always after showing a notice), and the separate programs it can talk
to. License texts that must travel with the files are included next to them
(`static/vendor/`, `static/fonts/`, `assets/NODE-LICENSE.txt`); every Python package
also keeps its own license inside `python_runtime/Lib/site-packages/<package>.dist-info/`.

Versions are the ones pinned in `requirements*.txt` for this release.

## Bundled with the installer

### Runtimes

| Component | License | Notes |
|---|---|---|
| Python 3.13 (embeddable distribution) | PSF License 2.0 | https://www.python.org/ |
| pip | MIT | Installed into the private runtime |
| Microsoft WebView2 loader 1.0.4402.50 | BSD-3-Clause | `assets/webview2/WebView2Loader.dll`, opens the app window. License: `assets/webview2/LICENSE.txt`. WebView2 itself is not included; it is part of Windows 11 and Microsoft Edge |
| Node.js | MIT (plus bundled third-party licenses) | `node_runtime/node.exe`, used by yt-dlp for YouTube. Full text: `assets/NODE-LICENSE.txt` |
| FFmpeg 9.0.2 "essentials" build (gyan.dev), shipped inside **imageio-ffmpeg** | **GPL-3.0-or-later** (built with `--enable-gpl --enable-version3`); the imageio-ffmpeg wrapper is BSD-2-Clause | Runs as a separate program. Source: https://ffmpeg.org/download.html and build scripts at https://www.gyan.dev/ffmpeg/builds/ |

### Python packages (core)

| Package | License |
|---|---|
| Flask, Werkzeug, Jinja2, MarkupSafe, itsdangerous, click | BSD-3-Clause |
| blinker | MIT |
| waitress | ZPL-2.1 |
| **yt-dlp**, yt-dlp-ejs | Unlicense (yt-dlp-ejs also includes MIT and ISC parts) |
| **gallery-dl** | **GPL-2.0-only** - runs as a separate process (`python -m gallery_dl`). Source: https://github.com/mikf/gallery-dl |
| mutagen (used by yt-dlp for metadata) | GPL-2.0-or-later. Source: https://github.com/quodlibet/mutagen |
| curl-cffi, cffi | MIT (curl-cffi bundles curl-impersonate / libcurl under MIT / curl license) |
| pycparser | BSD-3-Clause |
| shazamio | MIT |
| **shazamio-core** 2.0.0 | MIT by its own license file, but releases up to 2.0.0 contain code from [SongRec](https://github.com/marin-m/SongRec) under **GPL-3.0-or-later**, as its authors state. Also includes Rust libraries under MIT, MPL-2.0, Apache-2.0, BSD-3-Clause and Unicode-3.0, listed in its own notices. Source: https://github.com/shazamio/shazamio-core/tree/2.0.0 |
| opencv-python-headless (OpenCV) | Apache-2.0 |
| Pillow | MIT-CMU (HPND) |
| NumPy | BSD-3-Clause |
| imageio-ffmpeg | BSD-2-Clause (bundled FFmpeg: see above) |
| piexif | MIT |
| requests, aiohttp, frozenlist, multidict, propcache, yarl, aiosignal | Apache-2.0 (aiohttp also MIT) |
| urllib3, charset-normalizer, attrs, aiohttp-retry, annotated-types, pydantic, pydantic-core, typing-inspection, brotli | MIT |
| idna, Send2Trash, websockets | BSD-3-Clause |
| aiohappyeyeballs, typing-extensions | PSF-2.0 |
| certifi | MPL-2.0 |
| pycryptodomex | BSD-2-Clause / Public Domain |

### Models

| Component | License | Notes |
|---|---|---|
| YuNet face detector (`face_detection_yunet_2023mar.onnx`) | MIT, Copyright (c) 2020 Shiqi Yu | `assets/face_detection_yunet_2023mar.onnx`, finds faces for "Follow a face". License: `assets/YUNET-LICENSE.txt`. Source: https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet |
| SFace face recognizer (`face_recognition_sface_2021dec.onnx`) | Apache-2.0 | `assets/face_recognition_sface_2021dec.onnx`, tells one person from another when a layer follows a face. It runs on the PC only and nothing about a face is saved. License: `assets/SFACE-LICENSE.txt`. Source: https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface |

### Front-end assets

| Component | License | File |
|---|---|---|
| Font Awesome Free 6.7.2 | Icons CC BY 4.0, fonts SIL OFL 1.1, code MIT | `static/vendor/FONTAWESOME-LICENSE.txt` |
| Bangers, Black Han Sans, Lobster, Montserrat, Noto Sans KR, Oswald, Roboto fonts | SIL Open Font License 1.1 | `static/fonts/*-OFL.txt` |
| TikTok Sans, Geom, Geologica, Commissioner, Moderustic, Sofia Sans Extra Condensed, Playpen Sans, Comic Relief, Do Hyeon, Jua, Bagel Fat One fonts, from [google/fonts](https://github.com/google/fonts). The variable ones are shipped as one fixed weight each, and four small Greek-only files are made from Geom, Sofia Sans Extra Condensed, Playpen Sans and Comic Relief (`tools/make_caption_fonts.py`) | SIL Open Font License 1.1 | `static/fonts/*-OFL.txt` |
| Noto Sans SC, from [notofonts/noto-cjk](https://github.com/notofonts/noto-cjk), and ZCOOL QingKe HuangYou, ZCOOL KuaiLe, Ma Shan Zheng, Long Cang, Dela Gothic One, M PLUS Rounded 1c, Mochiy Pop One, Reggae One, Yusei Magic, from [google/fonts](https://github.com/google/fonts). Not in the app: it downloads the unchanged file when one is picked (`font_downloads.py`) | SIL Open Font License 1.1 | In the folder of each font there |

## Optional: AI Engine Pack (installed only after you accept the notice)

The app shows the exact package list, approximate download size, source and license
before installing (`ai_packs.json`). Nothing in the pack is downloaded silently.

| Package | License |
|---|---|
| openai-whisper | MIT |
| stable-ts | MIT |
| PyTorch, torchvision, torchaudio | BSD-3-Clause. The CUDA build brings NVIDIA CUDA and cuDNN runtime libraries as packages of their own, under NVIDIA's own licenses (such as the NVIDIA CUDA Toolkit EULA) |
| ONNX Runtime (CPU, DirectML, CUDA builds) | MIT (the CUDA build uses the NVIDIA libraries that come with PyTorch) |
| onnx | Apache-2.0 |
| SciPy | BSD-3-Clause |
| numba, llvmlite | BSD-2-Clause (llvmlite bundles LLVM: Apache-2.0 with LLVM exception) |
| llama-cpp-python (includes llama.cpp) | MIT |
| psutil | BSD-3-Clause |
| PyYAML (GPU pack) | MIT |
| packaging (GPU pack) | Apache-2.0 or BSD-2-Clause |
| audio-separator, julius, pydub, rotary-embedding-torch, six, platformdirs, narwhals (GPU pack; vocal isolation) | MIT |
| librosa, resampy (GPU pack; vocal isolation) | ISC |
| soxr (GPU pack; vocal isolation) | LGPL-2.1-or-later (includes libsoxr under LGPL-2.1-or-later and PFFFT under a BSD-style license). Source: https://github.com/dofuuz/python-soxr |
| scikit-learn, joblib, soundfile, pooch, decorator, threadpoolctl, cloudpickle (GPU pack; vocal isolation) | BSD-3-Clause (soundfile bundles libsndfile under LGPL-2.1-or-later) |
| onnx2torch, ml-collections, absl-py (GPU pack; vocal isolation) | Apache-2.0 |
| beartype, einops, audioread, samplerate (GPU pack; vocal isolation) | MIT / BSD-2-Clause |
| audioop-lts, standard-aifc, standard-sunau, standard-chunk (GPU pack; Python 3.13 audio shims) | PSF-2.0 |

## Separate programs the app can use

These run as their own processes. The app starts them or talks to them over a local
connection; it does not link to them.

| Program | License | Notes |
|---|---|---|
| Ollama | MIT | Uses an existing install or, with your consent, the official portable build |
| ComfyUI | GPL-3.0 | No longer used. Versions up to 5.3 could install it; the app only offers to remove it |
| Real-ESRGAN ncnn Vulkan (`realesrgan-ncnn-vulkan.exe`) | MIT, Copyright (c) 2021 Xintao Wang | Optional download for "Sharper (AI)" upscaling in Media Tools, from the official Real-ESRGAN release v0.2.5.0 (https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0). Built on ncnn (BSD-3-Clause, Tencent). The download also holds Microsoft's `vcomp140.dll` runtime. The app keeps the program, that runtime file and one network description (`realesrgan-x4plus.param`, Real-ESRGAN, BSD-3-Clause, Copyright (c) 2021 Xintao Wang) and deletes the rest of the download |

## Models

AI models are **not** part of the installer or of the AI Engine Pack. Each model is a
separate download, and the app shows its source, size and license **before** you
download it. Models with a non-commercial license carry a "Personal / non-commercial use
only" badge and must be accepted explicitly.

The app no longer offers any model with a non-commercial license. Versions up to 5.3
offered these, and copies may still be on your PC (verify the current terms on each model card):

| Model | License |
|---|---|
| InsightFace `inswapper_128` (face swap) and `buffalo_l` (face analysis) | Non-commercial research use only |
| FLUX.1 Kontext [dev] | FLUX.1 [dev] Non-Commercial License |
| CodeFormer (face restoration) | S-Lab License 1.0 (non-commercial) |

Current models, such as Whisper (MIT), Cohere Transcribe 2 (Apache-2.0), Qwen3 (Apache-2.0), Gemma 4 (Apache-2.0), TranslateGemma (Gemma Terms of Use),
show their license in the app in the same way.

Cohere Transcribe 2 brings its own libraries, downloaded with it from PyPI: transformers, tokenizers, huggingface_hub and safetensors
(Apache-2.0), regex (Apache-2.0 and CNRI-Python), httpx2 (BSD-3-Clause and MIT), httpcore2 (BSD-3-Clause), anyio, h11, filelock and truststore (MIT).

"Sharper (AI)" upscaling uses **4xNomosWebPhoto** (ESRGAN) by Philip Hofmann, licensed under
CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Source:
https://github.com/Phhofm/models/releases/tag/4xNomosWebPhoto_esrgan. The app downloads the
author's weights file unchanged and runs it with the network description that Real-ESRGAN
brings for its own model of the same shape.

"Remove the background" uses **BiRefNet lite** by Peng Zheng and others, licensed under MIT
(https://github.com/ZhengPeng7/BiRefNet/blob/main/LICENSE, Copyright (c) 2024 ZhengPeng; full text: `assets/BIREFNET-LICENSE.txt`). Only when you ask for it, the app downloads
the model unchanged: from https://huggingface.co/ZhengPeng7/BiRefNet_lite for NVIDIA cards, and the ONNX file from
https://huggingface.co/onnx-community/BiRefNet_lite-ONNX for other PCs. `ai_core/birefnet_lite.py` is a shorter version of their code
that only runs the model. It has the model's backbone in it, **Swin Transformer** by Microsoft Corporation, MIT licence
(https://github.com/microsoft/Swin-Transformer/blob/main/LICENSE, Copyright (c) Microsoft Corporation; full text: `assets/SWIN-LICENSE.txt`).

"Behind the person" uses **Robust Video Matting** by Shanchuan Lin, Linjie Yang, Imran Saleemi and Soumyadip Sengupta (2021),
licensed under GPL-3.0 (https://github.com/PeterL1n/RobustVideoMatting/blob/master/LICENSE). The app downloads the ONNX files
`rvm_mobilenetv3_fp16.onnx` and `rvm_mobilenetv3_fp32.onnx` from the releases page of that project unchanged, and only when you ask
for them. They are not part of the installer. The source is at https://github.com/PeterL1n/RobustVideoMatting.

## Sound effects

The sounds in `assets/sounds` are short parts of recordings that their makers gave to everybody (CC0 1.0,
https://creativecommons.org/publicdomain/zero/1.0/): from BigSoundBank (https://bigsoundbank.com/licenses.html) and from the
Sunset Editorial sound library that the USC School of Cinematic Arts put on the Internet Archive. They were cut, made about
equally loud and saved as MP3. CC0 asks for no credit. We name them with thanks.

| In the app | Recording | By | Source |
| --- | --- | --- | --- |
| Whoosh | Whoosh #8 | Joseph SARDIN | https://bigsoundbank.com/s1801.html |
| Pop | Comedy cartoon cork pop | Sunset Editorial and the USC School of Cinematic Arts | https://archive.org/details/SSE_Library_CARTOON |
| Click | Raspberry Mouse, Single Click | Joseph SARDIN | https://bigsoundbank.com/s1735.html |
| Ding | Counter Bell #3 | Joseph SARDIN | https://bigsoundbank.com/s2531.html |
| Idea | Idea #1 | Joseph SARDIN | https://bigsoundbank.com/s1398.html |
| Chimes | Chimes "Dream" #1 | Joseph SARDIN | https://bigsoundbank.com/s2079.html |
| Coins | Coins #1 | Joseph SARDIN | https://bigsoundbank.com/s0193.html |
| Boom | Heavy sharp explosion with reverb | Sunset Editorial and the USC School of Cinematic Arts | https://archive.org/details/SSE_Library_EXPLOSIONS |
| Drum | Bass tom, #2 | Joseph SARDIN | https://bigsoundbank.com/s2339.html |
| Drum roll | Drum roll 3 S | Joseph SARDIN | https://bigsoundbank.com/s2406.html |
| Cymbal | Cymbale 16" #1 | Joseph SARDIN | https://bigsoundbank.com/s2311.html |
| Gong | Gong, strong #2 | Joseph SARDIN | https://bigsoundbank.com/s1484.html |
| Camera | Triggering camera | DenisChardonnet | https://bigsoundbank.com/s0307.html |
| Typing | Slow Keyboard | Joseph SARDIN | https://bigsoundbank.com/s1733.html |
| Heartbeat | Heart Beat | not named | https://bigsoundbank.com/s0218.html |
| Record scratch | Vinyl Scratch #5 | Joseph SARDIN | https://bigsoundbank.com/s2862.html |
| Laser | Laser zaps | Sunset Editorial and the USC School of Cinematic Arts | https://archive.org/details/SSE_Library_SCIFI |
| Broken glass | Glass Burst | Joseph SARDIN | https://bigsoundbank.com/s0148.html |
| Splash | Splash, Big #1 | Joseph SARDIN | https://bigsoundbank.com/s1519.html |
| Air horn | Pneumatic horn, double #2 | Joseph SARDIN | https://bigsoundbank.com/s1831.html |
| Party horn | Party Horn #4 | Joseph SARDIN | https://bigsoundbank.com/s1556.html |
| Old car horn | Oogah horn #3 | Joseph SARDIN | https://bigsoundbank.com/s2542.html |
| Joke drums | Battery joke #3 | Joseph SARDIN | https://bigsoundbank.com/s2410.html |
| Crickets | Field cricket | Joseph SARDIN | https://bigsoundbank.com/s1020.html |
| Boing | Boing cartoon #5 | Joseph SARDIN | https://bigsoundbank.com/s2281.html |
| Buzzer | Buzzer #4 | Joseph SARDIN | https://bigsoundbank.com/s1586.html |
| Punch | Punch #4 | Joseph SARDIN | https://bigsoundbank.com/s2459.html |
| Slap | Slaps | Joseph SARDIN | https://bigsoundbank.com/s0597.html |
| Fart | Flatulence #3 | DenisChardonnet | https://bigsoundbank.com/s0241.html |
| Burp | Burp #3 | Joseph SARDIN | https://bigsoundbank.com/s1709.html |
| Evil laugh | Delirious laughter #5 | Joseph SARDIN | https://bigsoundbank.com/s2095.html |
| Applause | Applause #1 | Dorian CLAIR | https://bigsoundbank.com/s2363.html |
| Cheering | Shouts and Applauses of Teens #1 | DenisChardonnet | https://bigsoundbank.com/s0236.html |
| Cat | Meow cat #5 | Joseph SARDIN | https://bigsoundbank.com/s1893.html |
| Goat | Bleating Goat #1 | DenisChardonnet | https://bigsoundbank.com/s0279.html |
| Dog | Barking Dog #2 | Joseph SARDIN | https://bigsoundbank.com/s2954.html |
| Rooster | Song of a Rooster | Joseph SARDIN | https://bigsoundbank.com/s0474.html |

## Online services

Downloads use the public websites you choose (YouTube, TikTok, Instagram and others);
song recognition uses Shazam. Your use of these services is governed by their terms;
see [docs/RESPONSIBLE_USE.md](docs/RESPONSIBLE_USE.md).
