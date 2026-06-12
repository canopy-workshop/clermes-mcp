# Local demo

This walks through a hermetic demo against the stub dispatcher. No real worker fleet required.

## 1. Stand up a sandbox `CLERMES_HOME`

```bash
export CLERMES_HOME=/tmp/clermes-demo
rm -rf "$CLERMES_HOME"
mkdir -p "$CLERMES_HOME"/{done,disputes,announcing,halt,locks,assigned,logs,workers,registry}
cat > "$CLERMES_HOME/registry/fleet.json" <<'JSON'
{
  "workers": {
    "alpha": {"workdir": "/tmp/wa", "tmux_session": "stub-alpha"},
    "beta":  {"workdir": "/tmp/wb", "tmux_session": "stub-beta"}
  }
}
JSON
cp examples/stub-clermes "$CLERMES_HOME/clermes"
chmod +x "$CLERMES_HOME/clermes"
```

## 2. Verify the environment

```bash
clermes-mcp doctor
```

Every line should print `OK`.

## 3. Inspect the tool schemas

```bash
clermes-mcp tools | jq '.[].name'
```

## 4. Run the server

In one shell:

```bash
clermes-mcp serve --transport http
```

In another shell, hit a read tool with any MCP client. With `curl` and a manual MCP envelope it is messy; the easier path is to wire it into a coordinator (Hermes or otherwise) and call `list_workers` from there.

## 5. Simulate a worker completion

```bash
cat > "$CLERMES_HOME/done/2026-01-01-0000-demo.json" <<'JSON'
{"task_id":"2026-01-01-0000-demo","worker":"alpha","status":"done","result":"hello world"}
JSON
```

Then call `read_result(task_id="2026-01-01-0000-demo")` through your MCP client. The done file lands as the result.
