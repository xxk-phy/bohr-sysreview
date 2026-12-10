#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复现入口：读 /input/case.json，产物落 /app/output。

环境变量：
  SRV_CASE  默认 /input/case.json
  SRV_WORK  默认 /app/work
  SRV_OUT   默认 /app/output
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import srv_flow  # noqa: E402

case = os.environ.get("SRV_CASE", "/input/case.json")
work = os.environ.get("SRV_WORK", "/app/work")
out = os.environ.get("SRV_OUT", "/app/output")
os.makedirs(work, exist_ok=True)
os.makedirs(out, exist_ok=True)
result = srv_flow.run(case, work, out)
rep = srv_flow.validate(out, result)
print({"n_included": result["synthesis_summary"]["n_included"],
       "validation_passed": rep["passed"]})
