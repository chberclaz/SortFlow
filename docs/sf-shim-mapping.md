# SortFlow `sf_*` Legacy Shim Mapping

Phase 1 documents the flag-level translation from Control-M utilities to modern
`sf` commands. Lightweight wrapper binaries (`sf_dispatch`, `sf_inject`, …) will
land with the Go CLI in a later phase; the Python translator
(`sortflow.cli.translate_ctm_cli`) is the verification-backed reference today.

| Control-M Utility | SortFlow Wrapper | Equivalent Modern `sf` Command |
| :--- | :--- | :--- |
| `ctmorder` | `sf_dispatch` | `sf dispatch` |
| `ctmcreate` | `sf_inject` | `sf inject` |
| `ctmpsm` | `sf_psm` | `sf status` / `sf hold` / `sf release` / `sf rerun` / `sf bypass` / `sf kill` |
| `ctmcontb` | `sf_sig` | `sf signal add` / `sf signal rm` / `sf signal list` |
| `ctmvar` | `sf_var` | `sf var set` / `sf var get` / `sf var rm` |
| `ctmfw` | `sf_watch` | `sf watch` |
| `ctmping` | `sf_ping` | `sf runner ping` |
| `ctmshout` | `sf_beacon` | `sf beacon send` |
| `ctmdefine` | `sf_def` | `sf deploy` |

## Flag examples (verified by TS-02)

```text
ctmorder -FOLDER FIN_DAILY -NAME INGEST -ODATE 2026-12-03 -FORCE
→ sf dispatch --line FIN_DAILY --parcel INGEST --bdate 2026-12-03 --force

ctmcreate -JOBNAME FIX_01 -NODEID srv-02 -OWNER svc_app -CMDLINE /bin/fix.sh -INCOND S1 -OUTCOND S2
→ sf inject --name FIX_01 --runner srv-02 --cmd /bin/fix.sh --run-as svc_app --wait-signal S1 --emit-signal S2

ctmvar -ACTION SET -VAR %%\FIN\CUTOFF -VAREXPR 1800
→ sf var set CUTOFF 1800 --pool FIN

ctmfw -FILE /in/data.csv -MINSIZE 512 -MONINT 10
→ sf watch --path /in/data.csv --min-size 512 --stable-for 10
```

## Global `sf` flags (forward-looking)

| Flag | Env | Notes |
| :--- | :--- | :--- |
| `--hub-url` | `SF_HUB_URL` | Target Hub endpoint |
| `--token` | `SF_TOKEN` | Bearer auth |
| `--bdate` | `SF_BDATE` | Logical batch date `YYYY-MM-DD` |
| `--output` / `-o` | — | `table\|json\|yaml` |
| `--idempotency-key` | — | Deduplicate POST mutations |
