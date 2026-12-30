#!/usr/bin/env bash
set -euo pipefail
dir="${RUNNER_TEMP:?}/pocket-model"
mkdir -p "$dir"
case "$(uname -s):$(uname -m)" in
  Linux:x86_64) asset=llama-b7048-bin-ubuntu-x64.zip; sha=0562672442537bd9471e70b7bd6624ed9a6196357215b62e6c0ba73b8482373f ;;
  Darwin:arm64) asset=llama-b7048-bin-macos-arm64.zip; sha=b17abfd8852f3ad0dd20de0ddfb372127c2088fab74b27946115c11ae49b2019 ;;
  Darwin:x86_64) asset=llama-b7048-bin-macos-x64.zip; sha=dc24e05b700ce74611a1f490894b17477b5fd3cf71fdab731440b550e4533acc ;;
  *) echo "Unsupported model test host"; exit 1 ;;
esac
curl -fL --retry 2 --max-time 180 "https://github.com/ggml-org/llama.cpp/releases/download/b7048/$asset" -o "$dir/llama.zip"
printf '%s  %s\n' "$sha" "$dir/llama.zip" | shasum -a 256 -c -
unzip -oq "$dir/llama.zip" -d "$dir"
if [[ "${PD_FIELD4_TEST:-}" == 1 ]]; then
  curl -fL --retry 2 --max-time 420 'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf' -o "$dir/model.gguf"
  printf '%s  %s\n' 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597 "$dir/model.gguf" | shasum -a 256 -c -
  echo "Verified Qwen3-4B-Instruct-2507 Q4_K_M" >&2
else
curl -fL --retry 2 --max-time 360 'https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/dd26da4/qwen2.5-1.5b-instruct-q4_k_m.gguf' -o "$dir/model.gguf"
printf '%s  %s\n' 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e "$dir/model.gguf" | shasum -a 256 -c -
fi
server=$(find "$dir" -type f -name llama-server | head -1)
test -x "$server"
export LD_LIBRARY_PATH="$(dirname "$server"):${LD_LIBRARY_PATH:-}"
# Only the cloud iOS smoke harness opts into eager loading. Keep inference
# on loopback and avoid spinning idle threads while XCTest owns the CPU.
ctx=4096
set -- --threads 4
if [[ "${PD_SIMULATOR_CPU:-}" == ios && "$(uname -s)" == Darwin ]]; then
  set -- --threads 2 --threads-batch 2 --no-mmap --poll 0 --poll-batch 0
  if [[ "${PD_FIELD4_TEST:-}" == 1 ]]; then
    # The bounded menu/description prompts are short. Keep the CPU cache
    # small while Xcode and the simulator compete for physical memory.
    ctx=1024
    set -- "$@" --batch-size 256 --ubatch-size 256 --cache-ram 0
  fi
fi
exec "$server" "$@" -m "$dir/model.gguf" --alias local-qwen --host 127.0.0.1 --port 8080 --ctx-size "$ctx" --n-gpu-layers 0 --parallel 1
