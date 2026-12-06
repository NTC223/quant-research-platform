#!/bin/bash
pidof ganesha.nfsd >/dev/null || exit 1
timeout 3 bash -c '</dev/tcp/127.0.0.1/2049' 2>/dev/null || exit 1
exit 0
