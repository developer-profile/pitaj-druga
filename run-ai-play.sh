#!/bin/bash
#
#

LOG_FILE="ansible-$(date +%Y%m%dT%H%M%S).log"

export DRUG_BEARER_TOKEN="${DRUG_BEARER_TOKEN:?Set DRUG_BEARER_TOKEN env var before running}"
export ANSIBLE_FORCE_COLOR=true

ansible-playbook -i inventory.ini site.yml 2>&1 | tee "$LOG_FILE"

echo "Log saved to $LOG_FILE"
