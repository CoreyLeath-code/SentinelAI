# Historical Kubernetes manifests (retired)

For repository history only. These examples are **not deployable or supported**. They predate the private core chart, contain mutable or placeholder images, public LoadBalancer services, and incomplete or malformed configuration. Do not apply them. The original file contents below are retained for auditing; see [private Helm staging guide](../../kubernetes-staging.md) for the current deployment path.

## deployment.yaml

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: sentinelai
spec:
  replicas: 1
  selector:
    matchLabels:
      app: sentinelai
  template:
    metadata:
      labels:
        app: sentinelai
    spec:
      containers:
        - name: sentinelai
          image: yourdockerhub/sentinelai:latest
          ports:
            - containerPort: 8000
          resources:
            limits:
              nvidia.com/gpu: 1
              cpu: "2"
              memory: "4Gi"
          env:
            - name: CUDA_VISIBLE_DEVICES
              value: "0"
```

## service.yaml

```yaml
apiVersion: v1
kind: Service
metadata:
  name: sentinelai-service
spec:
  type: LoadBalancer
  selector:
    app: sentinelai
  ports:
    - port: 80
      targetPort: 8000
```

## hpa.yaml

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: sentinelai-hpa
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: sentinelai
  minReplicas: 1
  maxReplicas: 4
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
```

## backend-deployment.yaml

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: sentinelai-backend
  namespace: sentinelai
spec:
  replicas: 1
  selector:
    matchLabels:
      app: sentinelai-backend
  template:
    metadata:
      labels:
        app: sentinelai-backend
    spec:
      containers:
        - name: backend
          image: trojan3877/sentinelai-backend:latest
          ports:
            - containerPort: 8000
          resources:
            limits:
              nvidia.com/gpu: 1
          env:
            - name: MODEL_NAME
              value: "llama3"
```

## backend-service.yaml

```yaml
apiVersion: v1
kind: Service
metadata:
  name: sentinelai-backend
  namespace: sentinelai
spec:
  selector:
    app: sentinelai-backend
  ports:
    - protocol: TCP
      port: 8000
      targetPort: 8000
  type: ClusterIP
```

## frontend-deployment.yaml

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: sentinelai-frontend
  namespace: sentinelai
spec:
  replicas: 1
  selector:
    matchLabels:
      app: sentinelai-frontend
  template:
    metadata:
      labels:
        app: sentinelai-frontend
    spec:
      containers:
        - name: frontend
          image: trojan3877/sentinelai-frontend:latest
          ports:
            - containerPort: 3000
          env:
            - name: NEXT_PUBLIC_API_URL
              value: "http://sentinelai-backend:8000"
```

## frontend-service.yaml

```yaml
apiVersion: v1
kind: Service
metadata:
  name: sentinelai-frontend
  namespace: sentinelai
spec:
  selector:
    app: sentinelai-frontend
  ports:
    - port: 80
      targetPort: 3000
  type: LoadBalancer

spec:
  nodeSelector:
    nvidia.com/gpu.present: "true"
```

## namespace.yaml

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: sentinelai
```

## sentinelai-backend-servicemonitor.yaml

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: sentinelai-backend
  namespace: sentinelai
spec:
  selector:
    matchLabels:
      app: sentinelai-backend
  endpoints:
    - port: http
      path: /metrics
```
