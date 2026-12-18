{{- define "svc.labels" -}}
app: {{ .Values.name }}
app.kubernetes.io/name: {{ .Values.name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}
{{- define "svc.selector" -}}
app: {{ .Values.name }}
{{- end }}
{{- define "orders.env" -}}
- name: DB_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ required "secrets.existingSecret is required" .Values.secrets.existingSecret }}
      key: {{ .Values.secrets.dbPasswordKey }}
- name: DATABASE_URL
  value: postgresql+asyncpg://{{ .Values.database.user }}:$(DB_PASSWORD)@{{ required "database.host is required" .Values.database.host }}:{{ .Values.database.port }}/{{ .Values.database.name }}
{{- end }}
