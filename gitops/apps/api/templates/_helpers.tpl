{{- define "api.image" -}}
{{ required "accountId" .Values.cluster.accountId }}.dkr.ecr.{{ .Values.cluster.region }}.amazonaws.com/rwp/api@{{ required "image.digest" .Values.image.digest }}
{{- end }}

{{- define "api.securityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities: {drop: [ALL]}
{{- end }}

{{- define "api.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: {{ . }}
runAsGroup: {{ . }}
fsGroup: {{ . }}
seccompProfile: {type: RuntimeDefault}
{{- end }}

{{/* env entries from a Secret: (list secretName (dict "ENV_NAME" "key")) */}}
{{- define "api.secretEnv" -}}
{{- $secret := index . 0 }}
{{- range $name, $key := index . 1 }}
- name: {{ $name }}
  valueFrom: {secretKeyRef: {name: {{ $secret }}, key: {{ $key }}}}
{{- end }}
{{- end }}
