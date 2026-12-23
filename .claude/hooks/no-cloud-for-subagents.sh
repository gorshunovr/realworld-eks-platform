#!/bin/bash
# PreToolUse hook. Subagents may not touch AWS, clusters or main; the coordinator may.
in=$(cat)
[ -z "$(jq -r '.agent_id // empty' <<<"$in")" ] && exit 0
cmd=$(jq -r '.tool_input.command // empty' <<<"$in")
deny='(^|[^[:alnum:]_./-])(aws|kubectl|argocd|eksctl)[[:space:]]|terraform[^|;&]*[[:space:]](apply|destroy|plan|import|state|refresh)|helm[^|;&]*[[:space:]](install|upgrade|uninstall|rollback)|git[^|;&]*[[:space:]]push|\.aws/|gh[[:space:]]+(pr[[:space:]]+merge|api|secret|variable)'
if grep -qE "$deny" <<<"$cmd"; then
  echo "Blocked: subagents don't touch AWS, clusters, secrets or remote branches. Report what you need to the coordinator." >&2
  exit 2
fi
