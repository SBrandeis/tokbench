#!/usr/bin/env python3
"""Print the commit SHA of hf-internal-testing/tokenizers-test-data at `main`, using $HF_TOKEN."""
import json
import os
import urllib.request

request = urllib.request.Request(
    "https://huggingface.co/api/datasets/hf-internal-testing/tokenizers-test-data/revision/main",
    headers={"Authorization": "Bearer " + os.environ["HF_TOKEN"]},
)
print(json.load(urllib.request.urlopen(request))["sha"])
