#!/bin/sh
# Prints the HF Jobs shell command: the harness + runner inlined as base64 tar.gz.
cd "$(dirname "$0")"
B=$(tar czf - --exclude=target --exclude=Cargo.lock harness run_ab.sh summarize.py | base64 -w0)
echo "mkdir -p /job && echo $B | base64 -d | tar xzf - -C /job && sh /job/run_ab.sh"
