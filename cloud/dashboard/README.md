# XGO-Duck Dashboard

<img src="../../docs/images/iotconnect-dashboard.png" width="700"/>

A web dashboard for driving an XGO-Duck through /IOTCONNECT and watching its telemetry.

It has the same architecture as the
[iotc-arduino-ventuno-q-rover](https://github.com/avnet-iotconnect/iotc-arduino-ventuno-q-rover) dashboard.
The page is published with GitHub Pages at [https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/](https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/).
An AWS Lambda behind an HTTP API passes its /IOTCONNECT REST calls through.
Each person signs in with their own solution key, environment, email and password,
and the browser sends the solution key and environment with every request.

```
 browser (dashboard.html)
   |  fetch(API_BASE + "api/dash/...") with the user's solution key/env/pf (headers) and bearer token
   v
 Lambda (lambda_function.py)
   v
 /IOTCONNECT REST API (login, device lookup, telemetry history, template-command)
```

## Panel Functions

| Panel | Source |
|---|---|
| Status | The newest telemetry message, polled every 3 seconds |
| Safety, Walk, Posture, Camera, Speaker | `POST template-command/device/{guid}/send` with the commands in [docs/iotconnect.md](../../docs/iotconnect.md#10-commands) |
| Camera and Speaker states | The A/V fields of the newest telemetry message |
| Newest snapshot | Its file name from the `snapshot` field. If the telemetry history includes the file-upload record with a full https link, the image itself |
| Charts | `battery_v` and `tilt_deg` from every telemetry message of the last 10 minutes |
| Activity | Commands this browser sent, and each `cmd_result` the duck reports |
| "live" indicator | Live while the newest telemetry message is under 20 seconds old |

Values are checked against the duck's limits before a command is sent.
The page doesn't read command acknowledgements. The duck reports each outcome in its `cmd_result` telemetry field
instead, which the Activity log shows.

The Lambda's `/telemetry` route reads `GET Telemetry/attribute-history/device/{duid}/from/{from}/to/{to}`, which
returns each raw device message. The latest-value endpoint `GET Telemetry/device/{guid}` can return stale data
with recent timestamps, so it's only used for the live indicator when the 10-minute window is empty.

Snapshots go to the device's Telemetry Files, not telemetry. The /IOTCONNECT REST API used here has no documented
call for reading those files, so the page shows the image only if attribute-history happens to return the file-upload
record with a full https link. Otherwise it names the file and points to the console's **Telemetry Files** tab.
Live video plays in the console's video stream view, not on this page.

## Deployment

The page and the backend are deployed separately.

**Page.** `.github/workflows/pages.yml` publishes `dashboard.html` to GitHub Pages on each push to `main` that changes
it. One-time setup in the repository: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
The page calls the backend at the `API_BASE` constant near the top of its script. It is fixed in the page, not taken
from the link, so a crafted link can't send the sign-in form to another server.

**Backend.** You'll need an AWS account and credentials. From this folder, run:

```bash
./deploy.sh
```

Re-run it after changing `lambda_function.py` or `iotc_client.py`. It prints the API's URL. If that isn't the page's
`API_BASE`, update `API_BASE` and push. The backend's own address redirects to the page.
The Lambda allows calls from any origin (CORS). The page sends its token in a header, not a cookie, so this shares no
session with other sites.

| Variable | Default | Use |
|---|---|---|
| `TEMPLATE_CODE` | `xgoduck` | Template code the device picker is limited to. Empty lists every device |
| `AWS_REGION` | `us-east-1` | Region for the Lambda and API |
| `FUNCTION_NAME` / `ROLE_NAME` / `API_NAME` | `xgoduck-dashboard-api` / `-lambda` / `xgoduck-dashboard` | Resource names |
| `PAGE_URL` | `https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/` | Where the API's own address redirects |

`aws-deploy-policy.json` is the IAM policy the deploying user needs. It is not the Lambda's execution role.

To do the same steps by hand:

1. Create a Lambda execution role with the `AWSLambdaBasicExecutionRole` managed policy.
2. `zip -j lambda.zip lambda_function.py iotc_client.py`, then create a Python 3.12 function from it
   with handler `lambda_function.lambda_handler`.
3. Create an API Gateway HTTP API with a Lambda integration and a `$default` route, and set the page's `API_BASE`
   to its invoke URL.

### Sign-In

Sign in with your /IOTCONNECT solution key, environment, email and password.
The environment is shown under **Settings → Key Vault** in the console.
The platform is fixed to `aws` in `dashboard.html`'s `PLATFORM` constant.

## Files

| File | Contents |
|---|---|
| `lambda_function.py` | The backend: `/api/dash/login`, `/bootstrap`, `/telemetry` and `/command`. `/` redirects to the page |
| `iotc_client.py` | /IOTCONNECT REST client, the same file as the rover and lvmcb dashboards |
| `dashboard.html` | The page, published by GitHub Pages |
| `aws-deploy-policy.json` | IAM policy for the deploying user |
| `deploy.sh` | Creates or updates the backend: IAM role, Lambda and HTTP API |

`DashboardLambdaTest` in `tests/test_cloud.py` covers the telemetry parsing and routes.
