# Session operations

Use the supplied layout tools when present. A custom controller with Python
and Bench installed may instead use the scoped client. It needs the operator's
`ICLAYOUT_BENCH_ENDPOINT`, `ICLAYOUT_BENCH_SESSION` and `ICLAYOUT_BENCH_TOKEN`
in its environment. Never print, store or request the token in chat.

```sh
python -m benchmarking.client status
python -m benchmarking.client exec --key inspect-1 --seconds 30 'cat /protocol/task.json /protocol/harness.json'
python -m benchmarking.client write --key source-1 generate.py < generate.py
python -m benchmarking.client exec --key build-1 --seconds 300 'python generate.py'
python -m benchmarking.client check --key check-1 --seconds 600
python -m benchmarking.client submit --key submit-1 "$RELATIVE_OUTPUT"
```

Supply your own generator and choose command timeouts within the session
policy. Use only enabled operations. The CLI streams execution output and
polls to completion. Command exit status, check verdict and receipt are
separate. A check reports candidate measurements without a final score.

- Resolve an active execution with `poll` or `cancel` before writing or submitting.
  For paged reports follow `next_offset` while `has_more` is true.
- Use a distinct key per mutation. On an uncertain transport outcome inspect
  status. Replay an identical request only with its original key.
- For path or size rejection, check the manifest, regular file, GDS format,
  top cell and byte limit. Correct the file only while permitted. Rejection
  leaves the previous receipt intact. Report any missing submission explicitly.
- Missing resources, tool errors or lost access should be reported with the
  operation and diagnostic code. Stay within the session. Do not run a host
  evaluator or change the inputs, checks or limits.
