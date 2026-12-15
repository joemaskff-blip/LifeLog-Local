#!/bin/bash
set -eu
umask 077
get(){
 if [[ -f "$1" ]] && echo "$2  $1" | shasum -a 256 -c - >/dev/null; then return; fi
 curl -fsSL --proto '=https' --retry 2 --connect-timeout 20 --max-time 500 "$3" -o "$1.part"
 echo "$2  $1.part" | shasum -a 256 -c -
 mv "$1.part" "$1"
}
get ort.tgz 8ddca23f532b9d4fbb279ba9b08dab6c0ac94fdc9aec2eb44a1db7049216c043 https://github.com/microsoft/onnxruntime/releases/download/v1.32.0/onnxruntime-osx-arm64-1.32.0.tgz
tar xzf ort.tgz
base=https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781
get vocab.txt 45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c "$base/vocab.txt"
shasum -a 256 vocab.txt
get model.onnx 69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a "$base/onnx/model.onnx"
