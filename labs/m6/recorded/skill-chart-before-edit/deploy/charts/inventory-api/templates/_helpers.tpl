{{- define "inventory-api.name" -}}{{ .Release.Name }}-inventory-api{{- end -}}
{{- define "inventory-api.selectorLabels" -}}
app: inventory-api
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}
