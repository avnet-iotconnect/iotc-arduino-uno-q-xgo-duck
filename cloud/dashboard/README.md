# XGO-Duck /IOTCONNECT Solution

<img src="../../docs/images/iotconnect-dashboard.png" width="700"/>

A website for onboarding XGO-Ducks to /IOTCONNECT and driving them: a product page, sign-up and log-in, **My ducks**
(add a duck from its certificate, download its configuration, remove it), and a dashboard with live telemetry and
every command.

It has the same architecture as the
[iotc-arduino-ventuno-q-rover](https://github.com/avnet-iotconnect/iotc-arduino-ventuno-q-rover) dashboard.
The page is published with GitHub Pages at [https://duck.app.iotconnect.io/](https://duck.app.iotconnect.io/).
An AWS Lambda behind an HTTP API passes its /IOTCONNECT REST calls through.

The backend runs in one of two modes:

- **Portal mode** (Avnet's deployment): locked to Avnet's /IOTCONNECT account, with sign-up and device onboarding.
  People sign in with just an email and password. See [Portal Mode](#portal-mode).
- **Bring-your-own-account mode** (the default for your own deployment): the page shows only the dashboard. Each
  person signs in with their own solution key, environment, email and password, and the browser sends the solution
  key and environment with every request.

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
| Safety, Walk, Posture, Camera, Speaker | `POST template-command/device/{guid}/send` with the commands in [docs/iotconnect.md](../../docs/iotconnect.md#8-commands) |
| Camera and Speaker states | The A/V fields of the newest telemetry message |
| Live video | `POST /api/dash/video`, then a WebRTC viewer in the browser. See below |
| Newest snapshot | Its file name from the `snapshot` field. If the telemetry history includes the file-upload record with a full https link, the image itself |
| Charts | `battery_v` and `tilt_deg` from every telemetry message of the last 10 minutes |
| Activity | Commands this browser sent, and each `cmd_result` the duck reports |
| "live" indicator | Live while the newest telemetry message is under 20 seconds old |

Values are checked against the duck's limits before a command is sent.
The page doesn't read command acknowledgements. The duck reports each outcome in its `cmd_result` telemetry field
instead, which the Activity log shows.

/IOTCONNECT sometimes delivers a command seconds late, or only when the next command is sent. So for a duck whose
`version` telemetry says "tagged commands", the page gives each command an id, and the backend adds the tag
`#<id>@<send time>` to it. The page re-sends a command with the same id every 3 seconds, up to 4 sends in all, until the
duck's `cmd` telemetry shows that id, and logs it if the duck never confirms it. The duck runs only the first copy
that arrives, and skips one that arrives more than 5 seconds after it was sent (python/cloud_process.py).
The page re-sends only when the backend's reply says it added the tag, so an older backend can't make the duck run a
command twice. Commands from the /IOTCONNECT console have no tag and run as before.

The Lambda's `/telemetry` route reads `GET Telemetry/attribute-history/device/{duid}/from/{from}/to/{to}`, which
returns each raw device message. The latest-value endpoint `GET Telemetry/device/{guid}` can return stale data
with recent timestamps, so it's only used for the live indicator when the 10-minute window is empty.

Snapshots go to the device's Telemetry Files, not telemetry. The /IOTCONNECT REST API used here has no documented
call for reading those files, so the page shows the image only if attribute-history happens to return the file-upload
record with a full https link. Otherwise it names the file and points to the console's **Telemetry Files** tab.

### Live Video

**Start video** calls the backend's `POST /api/dash/video` with `action: "start"`. The backend calls
`PUT /api/v2.1/Device/video-stream` with `{uniqueId, action: "start", isWebRTC: true}`, which makes /IOTCONNECT send the
duck a start-stream message, like the console's **Start**. The reply holds the Kinesis Video Streams signaling channel,
its endpoints, temporary viewer credentials and TURN servers. If the stream is already running, `start` answers
409 `VideoStreamAlreadyStarted`, and the backend fetches the same details with
`GET /api/v2.1/Device/client-streaming-url?uniqueId=&isWebRTC=true` instead. That call alone doesn't start the duck.

The page joins the channel as a **viewer** with Amazon's
[KVS WebRTC browser SDK](https://github.com/awslabs/amazon-kinesis-video-streams-webrtc-sdk-js) (2.9.0, loaded from
unpkg with a Subresource Integrity hash), and the duck (`python/cloud_video.py`) answers as the **master**. The duck
needs a few seconds to start its camera and join, and an offer sent before that is lost, so the page offers again every
8 seconds for up to a minute.

**Stop video**, switching ducks, signing out or closing the page sends `action: "stop"`
(`PUT .../video-stream` with `action: "stop"`). That stops the stream for every viewer.

In portal mode, for a person who signed up on the site, the backend checks that the duck is in their own entity, then
makes both calls with the admin login. Any other /IOTCONNECT login makes them with its own token. The viewer
credentials come from /IOTCONNECT and only allow joining that duck's channel.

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

Re-run it after changing `lambda_function.py` or `iotc_client.py`. `PORTAL_SECRET_ID= ./deploy.sh` deploys without
portal mode, even with `portal.env` present. It prints the API's URL. If that isn't the page's
`API_BASE`, update `API_BASE` and push. The backend's own address redirects to the page.
The Lambda allows calls from any origin (CORS). The page sends its token in a header, not a cookie, so this shares no
session with other sites.

| Variable | Default | Use |
|---|---|---|
| `TEMPLATE_CODE` | `xgoduck` | Template code the device picker is limited to. Empty lists every device |
| `AWS_REGION` | `us-east-1` | Region for the Lambda and API |
| `FUNCTION_NAME` / `ROLE_NAME` / `API_NAME` | `xgoduck-dashboard-api` / `-lambda` / `xgoduck-dashboard` | Resource names |
| `PAGE_URL` | `https://duck.app.iotconnect.io/` | Where the API's own address redirects |

`aws-deploy-policy.json` is the IAM policy the deploying user needs. It is not the Lambda's execution role.

To do the same steps by hand:

1. Create a Lambda execution role with the `AWSLambdaBasicExecutionRole` managed policy.
2. `zip -j lambda.zip lambda_function.py iotc_client.py portal.py`, then create a Python 3.12 function from it
   with handler `lambda_function.lambda_handler`.
3. Create an API Gateway HTTP API with a Lambda integration and a `$default` route, and set the page's `API_BASE`
   to its invoke URL.

### Sign-In

Sign in with your /IOTCONNECT solution key, environment, email and password.
The environment is shown under **Settings → Key Vault** in the console.
The platform is fixed to `aws` in `dashboard.html`'s `PLATFORM` constant.

In portal mode only the email and password are used.

## Portal Mode

Portal mode locks the backend to one /IOTCONNECT account and lets people sign up in it, like the
[i.MX95 onboarding portal](https://github.com/avnet-iotconnect/iotc-python-lite-sdk-demos/tree/main/nxp-frdm-imx-95/genai-flow-demo/portal).
`deploy.sh` turns it on when `portal.env` (or the environment) sets `PORTAL_SECRET_ID`.

| Route | What it does |
|---|---|
| `GET /api/dash/config` | Tells the page whether portal mode is on, whether sign-up needs a code, and the CAPTCHA site key |
| `POST /api/dash/signup` | Creates an entity under `PORTAL_PARENT` and a user with `USER_ROLE` in it, with the chosen password, then signs them in |
| `GET /api/dash/me` | The signed-in person's email, entity, and whether they signed up on this site (`siteAccount`) |
| `POST /api/dash/device/add` | Creates a duck in the person's entity from its Unique ID and the certificate `iotconnect.sh cert` printed, and returns its `iotcDeviceConfig.json` |
| `POST /api/dash/device/remove` | Deletes one of the person's ducks, or any duck a non-sign-up login can reach |
| `GET /api/dash/device/config?uniqueId=` | The duck's `iotcDeviceConfig.json` again |

The solution key and an admin login are in a Secrets Manager secret,
`{solution_key, admin_user, admin_pass, env, pf, turnstile_secret}`.
They are never in the repo, the page, or the Lambda's environment variables.
`deploy.sh` gives the Lambda's role read access to that one secret.

Guardrails:

- Everything the admin login creates is under `PORTAL_PARENT`. For a person whose own entity is directly under it (a
  sign-up), adding, removing and streaming ducks go through the admin login, only for ducks in that entity, with at
  most `MAX_DEVICES_PER_USER` ducks (default 3).
- Any other /IOTCONNECT login, such as the solution's admins, adds, removes and streams ducks with its own token, with
  no per-account limit, so its /IOTCONNECT role and entity decide which ducks it can reach. Each such use logs a
  `console-account` line without the email.
- Devices, telemetry and commands use the person's own token, so /IOTCONNECT itself limits them to their entity.
  Only the template's command list is read with the admin login.
- With `TURNSTILE_SITE_KEY` set, sign-up needs a solved [Cloudflare Turnstile](https://developers.cloudflare.com/turnstile/)
  CAPTCHA. The Lambda checks each token with Cloudflare, using `turnstile_secret`, before it creates anything.
- Sign-up needs `SIGNUP_CODE` when it's set, and stops at `MAX_SIGNUPS` entities (default 500).
  Each person can have `MAX_DEVICES_PER_USER` ducks (default 3).
- The duck's private key never leaves the duck. Only its certificate is sent.
- Each sign-up is logged as a JSON `signup` line in the Lambda's CloudWatch Logs, without the password.

### CAPTCHA Setup

1. In the [Cloudflare dashboard](https://dash.cloudflare.com/) (a free account is enough), open **Turnstile**, choose
   **Add widget**, add the page's hostname (`duck.app.iotconnect.io`, plus `avnet-iotconnect.github.io`), and choose
   **Managed** mode.
2. Add the secret key to the portal secret as `turnstile_secret`, without printing the secret:
   ```sh
   read -rs TS && aws secretsmanager get-secret-value --secret-id xgoduck-portal/iotconnect \
     --query SecretString --output text |
     TS="$TS" python3 -c 'import json,os,sys; d=json.load(sys.stdin); d["turnstile_secret"]=os.environ["TS"]; print(json.dumps(d))' |
     aws secretsmanager put-secret-value --secret-id xgoduck-portal/iotconnect --secret-string file:///dev/stdin >/dev/null
   ```
3. Put the site key, which is public, in `portal.env` as `TURNSTILE_SITE_KEY=...`, then run `./deploy.sh`.

The password is sent as `password`/`confirmPassword` on `POST /User`. This is undocumented, but the i.MX95 portal
verified that the user can log in at once and gets no invitation email.

## Files

| File | Contents |
|---|---|
| `lambda_function.py` | The backend: `/api/dash/login`, `/bootstrap`, `/telemetry` and `/command`. `/` redirects to the page |
| `iotc_client.py` | /IOTCONNECT REST client, the same auth flow as the rover and lvmcb dashboards, plus the i.MX95 portal's entity, user and device calls |
| `portal.py` | Portal mode: the secret, sign-up and device management |
| `portal.env` | Avnet's portal settings for `deploy.sh`: the secret's name and the entity, role and template GUIDs |
| `dashboard.html` | The page, published by GitHub Pages |
| `aws-deploy-policy.json` | IAM policy for the deploying user |
| `deploy.sh` | Creates or updates the backend: IAM role, Lambda and HTTP API |

`DashboardLambdaTest` in `tests/test_cloud.py` covers the telemetry parsing and routes, and
`tests/test_dashboard_lambda.py` covers portal mode.
