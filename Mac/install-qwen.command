#!/bin/bash
set -eu
umask 077
echo "安装本机离线模型，首次需要约 1.3 GB 下载。"
dest="${1:-$HOME/Library/Application Support/LifeLogModels/Qwen3-1.7B-v1}"
mkdir -p "$dest"; cd "$dest"
fetch(){
 if [[ ! -f "$1" ]] || ! echo "$2  $1" | shasum -a 256 -c - >/dev/null; then
   curl -fL --progress-bar --retry 2 --connect-timeout 20 --max-time 1500 "$3" -o "$1.part"
   echo "$2  $1.part" | shasum -a 256 -c -
   mv "$1.part" "$1"
 fi
}
fetch llama.tar.gz 8823f4d9c70b8e69e51c86d361a7050bfa9a2b04d5ea2565f43e1757c8833a47 https://github.com/ggml-org/llama.cpp/releases/download/b13267/llama-b13267-bin-macos-arm64.tar.gz
mkdir -p bin
tar -xzf llama.tar.gz --strip-components=1 -C bin
fetch model.gguf 72c5c3cb38fa32d5256e2fe30d03e7a64c6c79e668ad84057e3bd66e250b24fb https://huggingface.co/bartowski/Qwen_Qwen3-1.7B-GGUF/resolve/dcb19155b962dbb6389f4691a982043a8e651022/Qwen_Qwen3-1.7B-Q4_K_M.gguf
echo "本地模型已通过校验。请在处理中心刷新。"
