# Helm example manifests

`auth-demo.json` is a **CI bootstrap** credential file so the `test-helm`
job can mount a valid `auth.json` and start Ralph. The password is not
published: only a bcrypt hash of a discarded random secret is stored.

Do **not** copy this file into a real deployment. Create users with:

```bash
ralph auth \
    --write-to-disk \
    --username YOUR_USER \
    --password YOUR_PASSWORD \
    --scope statements/write \
    --scope statements/read \
    --agent-ifi-mbox mailto:you@example.com
```

then:

```bash
kubectl create secret generic ralph-auth-secret \
    --from-file=auth.json=auth.json
```
