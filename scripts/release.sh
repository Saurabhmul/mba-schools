#!/usr/bin/env bash
# Runs on every deploy, before the new instance serves traffic.
#
# Migrations only. There is deliberately no seeding here: acharya-ai seeds
# reference data (exams, chapters, topics) on every deploy because that data is
# part of the product. Nothing here is -- a tenant is created by a person, and a
# deploy that invented one would be a surprise.
set -euo pipefail

echo "[release] flask db upgrade"
flask db upgrade

echo "[release] done"
