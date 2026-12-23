#!/usr/bin/env bash
# Usage (source it): with_incident_role <env> <command>...
# Runs the command with the credentials of rwp-<env>-incident-reader, which may read
# bundles/* and write runs/* and records/* of the incidents bucket. With
# INCIDENT_ROLE=trace-writer it takes rwp-<env>-trace-writer instead, which may only write
# runs/*: the one role a job that writes code can get. The credentials live
# only in the subshell. Needs ACCOUNT_ID, AWS_REGION and id-token: write.
with_incident_role() (
  env=$1
  shift
  token=$(curl -sSf -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
    "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=sts.amazonaws.com" | jq -r .value)
  creds=$(aws sts assume-role-with-web-identity --duration-seconds 900 \
    --role-arn "arn:aws:iam::$ACCOUNT_ID:role/rwp-$env-${INCIDENT_ROLE:-incident-reader}" \
    --role-session-name "agent-$GITHUB_RUN_ID" --web-identity-token "$token" --query Credentials --output json)
  AWS_ACCESS_KEY_ID=$(jq -r .AccessKeyId <<<"$creds")
  AWS_SECRET_ACCESS_KEY=$(jq -r .SecretAccessKey <<<"$creds")
  AWS_SESSION_TOKEN=$(jq -r .SessionToken <<<"$creds")
  export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
  "$@"
)
