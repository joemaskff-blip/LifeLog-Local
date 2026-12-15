set -eu
dir=runtime/onnxruntime-osx-arm64-1.32.0
mkdir -p SearchModel
cp runtime/{model.onnx,vocab.txt} "$dir"/{LICENSE,ThirdPartyNotices.txt,Privacy.md} SearchModel/
cp "$dir/lib/libonnxruntime.1.32.0.dylib" SearchModel/libonnxruntime.1.dylib
clang++ -std=c++17 -O2 -I"$dir/include" Source/Embed.cpp -L"$dir/lib" -lonnxruntime -Wl,-rpath,@executable_path -o SearchModel/Embed
codesign -s - -f SearchModel/Embed
