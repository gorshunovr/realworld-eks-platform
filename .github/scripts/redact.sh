#!/usr/bin/env bash
# Filter for Terraform output in public logs: hides ARNs, account IDs, IP addresses and AWS host names.
exec sed -u -E \
  -e 's#arn:aws[a-z-]*:[^ "]*#<arn>#g' \
  -e 's#[A-Za-z0-9._-]+\.amazonaws\.com#<aws-host>#g' \
  -e 's#[0-9]{12}#<number>#g' \
  -e 's#([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?#<ip>#g' \
  -e 's#([0-9a-fA-F]{1,4}:){3,}[0-9a-fA-F:]*(/[0-9]{1,3})?#<ip>#g'
