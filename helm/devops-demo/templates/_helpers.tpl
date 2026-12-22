{{- define "demo.selector" -}}
app.kubernetes.io/name: {{ .Chart.Name | quote }}
app.kubernetes.io/instance: {{ .Release.Name | quote }}
{{- end -}}

{{- define "demo.image" -}}
{{- $image := .Values.image -}}
{{- if $image.digest -}}
  {{- if not (regexMatch "^sha256:[a-f0-9]{64}$" $image.digest) -}}
    {{- fail "image.digest must be sha256 with 64 lowercase hex digits" -}}
  {{- end -}}
  {{- printf "%s@%s" $image.repository $image.digest -}}
{{- else if or (ne $image.repository "devops-lab-v2-app") (ne $image.pullPolicy "Never") (eq $image.tag "latest") -}}
  {{- fail "Registry images require image.digest. Only local lab tags with Never are allowed" -}}
{{- else -}}
  {{- printf "%s:%s" $image.repository $image.tag -}}
{{- end -}}
{{- end -}}
