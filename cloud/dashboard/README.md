# XGO Duck Dashboard

<img src="../../docs/images/iotconnect-dashboard.png" width="700"/>

A web dashboard for driving an XGO Duck through /IOTCONNECT and watching its telemetry.

It has the same architecture as the
[iotc-arduino-ventuno-q-rover](https://github.com/avnet-iotconnect/iotc-arduino-ventuno-q-rover) dashboard.
One AWS Lambda serves the page and passes its /IOTCONNECT REST calls through.
Each person signs in with their own solution key, environment, email and password,
and the browser sends the solution key and environment with every request.

```
 browser (dashboard.html)
   |  fetch("api/dash/...") with the user's solution key/env/pf (headers) and bearer token
   v
 Lambda (lambda_function.py)
   v
 /IOTCONNECT REST API (login, device lookup, telemetry history, template-command)
```

## Panel Functions

| Panel | Source |
|---|---|
| Status | The newest telemetry message, polled every 3 seconds |
| Safety, Walk, Posture | `POST template-command/device/{guid}/send` with the commands in [docs/iotconnect.md](../../docs/iotconnect.md#9-commands) |
| Charts | `battery_v` and `tilt_deg` from every telemetry message of the last 10 minutes |
| Activity | Commands this browser sent, and each `cmd_result` the duck reports |
| "live" indicator | Live while the newest telemetry message is under 20 seconds old |

Values are checked against the duck's limits before a command is sent.
The page doesn't read command acknowledgements. The duck reports each outcome in its `cmd_result` telemetry field
instead, which the Activity log shows.

The Lambda's `/telemetry` route reads `GET Telemetry/attribute-history/device/{duid}/from/{from}/to/{to}`, which
returns each raw device message. The latest-value endpoint `GET Telemetry/device/{guid}` can return stale data
with recent timestamps, so it's only used for the live indicator when the 10-minute window is empty.

## Deployment

You'll need an AWS account and credentials. From this folder, run:

```bash
./deploy.sh
```

Then open the URL it prints and sign in.
Re-run `./deploy.sh` to update the deployment after a code change.

| Variable | Default | Use |
|---|---|---|
| `TEMPLATE_CODE` | `xgoduck` | Template code the device picker is limited to. Empty lists every device |
| `AWS_REGION` | `us-east-1` | Region for the Lambda and API |
| `FUNCTION_NAME` / `ROLE_NAME` / `API_NAME` | `xgoduck-dashboard-api` / `-lambda` / `xgoduck-dashboard` | Resource names |

`aws-deploy-policy.json` is the IAM policy the deploying user needs. It is not the Lambda's execution role.

To do the same steps by hand:

1. Create a Lambda execution role with the `AWSLambdaBasicExecutionRole` managed policy.
2. `zip -j lambda.zip lambda_function.py iotc_client.py dashboard.html`, then create a Python 3.12 function from it
   with handler `lambda_function.lambda_handler`.
3. Create an API Gateway HTTP API with a Lambda integration and a `$default` route, then open the invoke URL.

### Sign-In

Sign in with your /IOTCONNECT solution key, environment, email and password.
The environment is shown under **Settings → Key Vault** in the console.
The platform is fixed to `aws` in `dashboard.html`'s `PLATFORM` constant.

## Files

| File | Contents |
|---|---|
| `lambda_function.py` | The backend. Serves `dashboard.html` at `/`, plus `/api/dash/login`, `/bootstrap`, `/telemetry` and `/command` |
| `iotc_client.py` | /IOTCONNECT REST client, the same file as the rover and lvmcb dashboards |
| `dashboard.html` | The page |
| `aws-deploy-policy.json` | IAM policy for the deploying user |
| `deploy.sh` | Creates or updates the IAM role, Lambda and HTTP API |

`DashboardLambdaTest` in `tests/test_cloud.py` covers the telemetry parsing and routes.
