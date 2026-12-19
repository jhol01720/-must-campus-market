#!/bin/sh
# Run from the repository root. All downloads are pinned and content-checked.
set -eu
folder=.tools/detector
mkdir -p "$folder"
if [ ! -x "$folder/bin/python" ]; then python3.12 -m venv "$folder"; fi
if [ "$(uname -s)" = Linux ]; then
    "$folder/bin/python" -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.7.1 torchvision==0.22.1
fi
"$folder/bin/python" -m pip install -r scripts/detection-requirements.txt
fetch() {
    dest="$folder/$1"
    expected=$2
    url=$3
    "$folder/bin/python" - "$dest" "$expected" "$url" <<'PY'
import sys
from pathlib import Path
from scripts.market_download import download
download(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
PY
}
rev=030495aea3300a8b54c0ec37ec7fe1dd7e63c619
upstream=https://raw.githubusercontent.com/WisconsinAIVision/UniversalFakeDetect/$rev
github=https://api.github.com/repos/WisconsinAIVision/UniversalFakeDetect/contents
fetch_detector() {
    fetch "$1" "$2" "$github/$3?ref=$rev" || fetch "$1" "$2" "$upstream/$3"
}
clip_hash=b8cca3fd41ae0c99ba7e8951adf17d267cdb84cd88be6f7c2e0eca1737a03836
fetch ViT-L-14.pt "$clip_hash" "https://openaipublic.blob.core.windows.net/clip/models/$clip_hash/ViT-L-14.pt" ||
    fetch ViT-L-14.pt "$clip_hash" "https://openaipublic.azureedge.net/clip/models/$clip_hash/ViT-L-14.pt"
fetch_detector model.py c071d011e92226f1ca0a6f7c5098d8d7d08eadc7d6db125a81b52fc234b1ec59 models/clip/model.py
fetch_detector fc_weights.pth 477100745713bcc957beb2b40859536859b6483fd6301b3b9293151b194c7847 pretrained_weights/fc_weights.pth
if [ "${1:-}" = "--samples" ]; then
    hf=https://huggingface.co/datasets/huggingface/documentation-images/resolve/8550d93c7a5542f1bfd8a50982d96c1e515148f0/diffusers
    fetch sdxl.png e073c8191b03635372961f219ef5ca3ad7d60b65eb2a71a7dbd1a3a28f86b4fe "$hf/sdxl-text2img.png"
    fetch rocket.mp4 226f93b78be911384f693c71a45cd86f0c0fd45e3598a1fe9cfda9e0d6ac33b8 "$hf/svd/rocket_generated.mp4"
    fetch flower.mp4 0cd83d944a6ca7822b4a8306cecc60a36e859b041f6702c6a1ad9ead78924451 https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4
    fetch phone-keyboard.jpg a7680ace2d8df14a7c18dcf61f21dec1cbc8399180b8017a5de12a84c04566dc https://upload.wikimedia.org/wikipedia/commons/6/6f/Apple_Adjustable_Keyboard_With_Key_Switch_Exposed.jpg
fi

# Classroom-only candidate for the second prospective comparison (CC BY-NC 3.0).
if [ "${1:-}" = "--generation" ]; then
    "$folder/bin/python" -m pip install onnxruntime==1.22.1
    mkdir -p "$folder/organika"
    fetch organika/model.onnx 966487e0b8e43d35c803e7e6b794fb7164b1d9e23329388773a55f2b2bd4d1e4 https://huggingface.co/Organika/sdxl-detector/resolve/b37fede8562cb72b89ec201c0987f96ba21b518a/onnx/model.onnx
fi
