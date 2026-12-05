#!/bin/sh
set -eu

# The task runs in the workspace root and passes VS Code's relative file path.
source_file=$1
case "/$source_file/" in
    //*|*/../*) echo "Open a .cpp file inside the workspace." >&2; exit 1 ;;
esac
case "$source_file" in
    *.cpp) ;;
    *) echo "Open and save a .cpp file before building." >&2; exit 1 ;;
esac

filename=${source_file##*/}
name=${filename%.cpp}
output_dir="$PWD/out/cpp/$(dirname "./$source_file")/$name"
mkdir -p "$output_dir"
TMPDIR="$output_dir" exec xcrun clang++ -std=c++17 -Wall -Wextra -g -O0 \
    "$PWD/$source_file" -o "$output_dir/$name"
