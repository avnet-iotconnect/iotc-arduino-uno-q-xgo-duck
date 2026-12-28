# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# -----------------------------------------------------------------------------
# XGO-Duck dashboard - API Lambda.
#
# Same shape as the iotc-arduino-ventuno-q-rover and iotc-mchp-dspic33ck-lvmcb
# dashboards: one Lambda behind an
# HTTP API serves the static page AND proxies /IOTCONNECT REST calls for it.
# Two modes:
#  - Portal mode (PORTAL_SECRET_ID set, see portal.py): locked to OUR /IOTCONNECT
#    account. The solution key/env come from Secrets Manager, and people sign up
#    for their own entity in it, then add and remove their ducks.
#  - Otherwise it holds no /IOTCONNECT secret of its own: the browser's login form
#    collects the solution key/environment along with the user's own
#    email/password, and resends the solution key/environment with every
#    request, so one shared deployment works for anyone with their own account.
#
# Routes (HTTP API, payload v2):
#   GET  /                           redirects to the page on GitHub Pages (PAGE_URL),
#                                     which calls these routes cross-origin (CORS)
#   GET  /api/dash/config            {portal, signupCode, captcha}: which sign-in form to show; captcha is the Turnstile site key or ""
#   POST /api/dash/login             {email,password[,solutionKey,env,pf]} -> {token}
#   POST /api/dash/signup            portal: {firstName,lastName,email,company,password,tz[,code][,captcha]}
#                                     -> {token, entity}
#   GET  /api/dash/me                portal: who is signed in, and whether they can add ducks
#   POST /api/dash/device/add        portal: {uniqueId,displayName,certificate} -> {guid, config}
#   POST /api/dash/device/remove     portal: {uniqueId}
#   GET  /api/dash/device/config?uniqueId=   portal: the duck's iotcDeviceConfig.json again
#   GET  /api/dash/bootstrap         devices + their command GUIDs
#   GET  /api/dash/telemetry?guid=&duid=   newest duck telemetry message, its age
#                                     (the "live" indicator), the last 10 minutes
#                                     of battery/tilt/ToF for the charts, and the
#                                     newest snapshot's link if the history has one
#   POST /api/dash/command           {deviceGuid,commandGuid,value[,cmdId]} -> send. With cmdId, the value
#                                     gets the delivery tag "#<cmdId>@<now, Unix ms>" (see
#                                     python/cloud_commands.split_tag); the page re-sends the same cmdId
#                                     until the duck's telemetry shows it
#   POST /api/dash/video             {uniqueId, action: "start"|"stop"}. start asks /IOTCONNECT to start the duck's
#                                     WebRTC stream and returns what a browser viewer needs: {channelARN,
#                                     wssEndpoint, region, credentials, iceServers}. The credentials are
#                                     temporary, from /IOTCONNECT, and only let a viewer join that channel
# Outside portal mode, every route past /login also needs the X-Iotc-Solution-Key/
# X-Iotc-Env/X-Iotc-Pf headers (see api() in dashboard.html).
# -----------------------------------------------------------------------------
import base64
import datetime
import json
import os
import re
import time
import traceback
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from iotc_client import Client, IoTConnectError
import portal

# Code of the template imported from cloud/templates/xgoduck-template.json.
# The code is the same in every account, unlike the template's GUID.
# Only devices on this template are listed. Set it to "" to list every device.
TEMPLATE_CODE = os.environ.get("TEMPLATE_CODE", "xgoduck")
# Where GET / sends browsers: the page, published from cloud/dashboard/ by .github/workflows/pages.yml.
PAGE_URL = os.environ.get("PAGE_URL", "https://duck.app.iotconnect.io/")

# discover() returns the same URLs for as long as a (solution key, env, pf)
# is valid, so it's cached per warm Lambda instance instead of being repeated
# on every request (which drew throttling errors in the lvmcb dashboard).
_discovery_cache = {}

# Every duck telemetry message carries all of its fields together (see
# python/cloud_telemetry.py); "posture" marks a message as one.
TELEMETRY_MARKER = "posture"
# cmd/cmd_result let the page find each command's confirmation, even when a newer one followed it.
HISTORY_FIELDS = ("battery_v", "tilt_deg", "tof_mm", "cmd", "cmd_result")
CMD_ID_RE = re.compile(r"^[A-Za-z0-9]{6,16}$")
HISTORY_LOOKBACK_MIN = 10
API_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"  # what /Telemetry/attribute-history expects
TEMPLATE_LOOKUP_WORKERS = 8


def iotc_client(solution_key, env, pf, user_token=None):
    if portal.enabled():
        return portal.client(user_token)  # our account, whatever the browser sent
    if not (solution_key and env):
        raise IoTConnectError("missing solution key or environment")
    pf = pf or "aws"
    c = Client(solution_key=solution_key, env=env, pf=pf)
    cache_key = (solution_key, env, pf)
    if cache_key in _discovery_cache:
        c.urls = _discovery_cache[cache_key]
    else:
        c.discover()
        _discovery_cache[cache_key] = c.urls
    if user_token:
        c.token = user_token
    return c


def duck_template_guids(c):
    if portal.enabled():
        return {portal.duck_template_guid()}
    tpls = c.templates().get("data", [])
    guids = {t.get("guid") for t in tpls if (t.get("code") or "").lower() == TEMPLATE_CODE.lower()}
    if not guids:
        print("no template with code %r among %d templates (fields: %s)" % (
            TEMPLATE_CODE, len(tpls), sorted(tpls[0]) if tpls else []))
    return guids


def template_commands(c, tpl):
    try:
        cmds = c._req("GET", c.urls["deviceBaseUrl"] + "/template-command/%s/lookup" % tpl)
    except IoTConnectError as e:
        # A template with no commands returns an empty body, which lands here too.
        print("template-command lookup failed for %s: %s" % (tpl, e))
        return {}
    return {x.get("command"): x.get("guid") for x in cmds.get("data", []) if x.get("command")}


def telemetry_base(c):
    return c.urls.get("telemetryBaseUrl") or c.urls["deviceBaseUrl"].replace("device", "telemetry")


def resp(code, body, ctype="application/json", headers=None):
    return {"statusCode": code,
            "headers": {"Content-Type": ctype,
                        # No cookies: the page sends its token in Authorization, so "*" exposes nothing.
                        "Access-Control-Allow-Origin": "*",
                        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                        **(headers or {}),
                        "Access-Control-Allow-Headers":
                            "Content-Type, Authorization, X-Iotc-Solution-Key, X-Iotc-Env, X-Iotc-Pf"},
            "body": body if isinstance(body, str) else json.dumps(body)}


def age_seconds(timestamp):
    try:
        t0 = datetime.datetime.strptime(timestamp[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None
    return (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds()


def telemetry_window(c, guid, duid):
    # /Telemetry/device/{guid} only returns the latest value per attribute, and
    # the lvmcb dashboard caught it serving whole stale snapshots with fresh-looking
    # timestamps. The attribute-history endpoint returns each raw device message
    # as {"dTime": ..., "attr": {...}}, so its newest one is trustworthy. URL and
    # date format per Avnet's iotc-python-rest-api reference client.
    now = datetime.datetime.now(datetime.timezone.utc)
    from_str = (now - datetime.timedelta(minutes=HISTORY_LOOKBACK_MIN)).strftime(API_DATETIME_FORMAT)
    path = "/Telemetry/attribute-history/device/%s/from/%s/to/%s" % (
        urllib.parse.quote(duid, safe=""), urllib.parse.quote(from_str, safe=""),
        urllib.parse.quote(now.strftime(API_DATETIME_FORMAT), safe=""))
    feed = feed_of(c._req("GET", telemetry_base(c) + path))
    snapshot = snapshot_link(feed)
    messages = sorted(((item.get("dTime") or "", item["attr"]) for item in feed
                       if isinstance(item.get("attr"), dict) and TELEMETRY_MARKER in item["attr"]),
                      key=lambda m: m[0])
    if messages:
        stamp, latest = messages[-1]
        history = [dict({k: attr.get(k) for k in HISTORY_FIELDS}, t=t) for t, attr in messages]
        return stamp, latest, history, snapshot
    # Nothing in the history window: fall back to the latest-value endpoint for the age only.
    rows = c._req("GET", telemetry_base(c) + "/Telemetry/device/" + guid).get("data", [])
    return max((r.get("deviceUpdatedDate") or "" for r in rows), default="") or None, None, [], snapshot


def feed_of(raw):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        data = raw.get("data")
        for candidate in (raw.get("feed"), data.get("feed") if isinstance(data, dict) else None, data):
            if isinstance(candidate, list):
                return candidate
    return []


def snapshot_link(feed):
    """Newest file-upload record with a full https link, if the history includes those records.

    A snapshot (python/cloud_process.py) goes to Telemetry Files as {"url": ..., "cf": "snapshot"}.
    Whether attribute-history returns that record, and with a signed link, isn't documented,
    so the page falls back to pointing at the portal's Telemetry Files tab.
    """
    links = sorted((item.get("dTime") or "", item["attr"]["url"]) for item in feed
                   if isinstance(item.get("attr"), dict) and isinstance(item["attr"].get("url"), str)
                   and item["attr"]["url"].startswith("https://"))
    return links[-1][1] if links else None


def json_body(body_raw):
    try:
        b = json.loads(body_raw or "{}")
    except ValueError:
        raise portal.PortalError(400, "bad json")
    if not isinstance(b, dict):
        raise portal.PortalError(400, "bad json")
    return b


# Any Unique ID /IOTCONNECT accepts; portal ownership is checked separately.
VIDEO_UID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def video(c, token, b, src="?"):
    duid, action = (b.get("uniqueId") or "").strip(), b.get("action")
    if not VIDEO_UID_RE.match(duid) or action not in ("start", "stop"):
        raise portal.PortalError(400, "uniqueId and action (start or stop) are required")
    if portal.enabled():
        # A site sign-up streams through the admin login, after checking the duck is its own; any other login
        # streams with its own access.
        detail, api = portal.device_access(c, token, duid)
        if action == "start" and detail.get("supportStream") is False:
            # Otherwise /IOTCONNECT still hands out a channel and the viewer waits for a duck that never answers.
            raise portal.PortalError(409, "This duck was created without live video. Remove it and add it "
                                          "again under a new Unique ID to turn live video on.")
    else:
        api = c
    print("video %s from %s: %s" % (action, src, duid))
    if action == "stop":
        api.video_stream(duid, "stop")
        return {"stopped": True}
    d = api.start_video(duid)
    creds = d.get("viewerCredentials") or {}
    if not (d.get("channelARN") and d.get("wssEndpoint") and creds.get("accessKeyId")):
        raise portal.PortalError(409, "This duck has no live video channel. It must be created with WebRTC "
                                      "as its stream resource.")
    region = d["channelARN"].split(":")[3] if d["channelARN"].count(":") >= 5 else ""
    ice = [{"urls": s.get("uris") or [], "username": s.get("username") or "", "credential": s.get("password") or ""}
           for s in d.get("iceServers") or [] if s.get("uris")]
    return {"channelARN": d["channelARN"], "wssEndpoint": d["wssEndpoint"], "region": region,
            "credentials": {k: creds.get(k) for k in ("accessKeyId", "secretAccessKey", "sessionToken", "expiration")},
            "iceServers": ice}


def dash(event, path, headers, body_raw):
    token = headers.get("authorization", "")
    token = token[7:] if token.lower().startswith("bearer ") else ""
    solution_key = headers.get("x-iotc-solution-key", "")
    env = headers.get("x-iotc-env", "")
    pf = headers.get("x-iotc-pf", "")
    qs = event.get("queryStringParameters") or {}
    src = ((event.get("requestContext") or {}).get("http") or {}).get("sourceIp", "?")

    if path.endswith("/dash/config"):
        return resp(200, {"portal": portal.enabled(), "signupCode": bool(portal.SIGNUP_CODE),
                          "captcha": portal.TURNSTILE_SITE_KEY if portal.enabled() else ""})

    if path.endswith("/signup"):
        if not portal.enabled():
            return resp(404, {"error": "sign-up isn't available on this server"})
        return resp(200, portal.signup(json_body(body_raw), src))

    if path.endswith("/login"):
        b = json_body(body_raw)
        email, password = (b.get("email") or "").strip(), b.get("password") or ""
        solution_key, env = (b.get("solutionKey") or "").strip(), (b.get("env") or "").strip()
        pf = (b.get("pf") or "aws").strip()
        if not email or not password:
            return resp(400, {"error": "email and password are required"})
        if not portal.enabled() and (not solution_key or not env):
            return resp(400, {"error": "solution key and environment are required"})
        try:
            data = iotc_client(solution_key, env, pf).login(email, password)
        except IoTConnectError:
            return resp(401, {"error": "Sign-in failed - check your email and password." if portal.enabled()
                              else "Sign-in failed - check your /IOTCONNECT solution key, "
                                   "environment, email and password."})
        return resp(200, {"token": data.get("access_token") or data.get("accessToken")})

    if not token:
        return resp(401, {"error": "not signed in"})
    if not portal.enabled() and (not solution_key or not env):
        return resp(401, {"error": "missing solution key or environment - please sign in again"})

    if ("/device/" in path or path.endswith("/me")) and not portal.enabled():
        return resp(404, {"error": "device management isn't available on this server"})

    c = iotc_client(solution_key, env, pf, token)
    if "/device/" in path or path.endswith("/me"):
        if path.endswith("/me"):
            return resp(200, portal.me(c, token))
        if path.endswith("/device/add"):
            return resp(200, portal.add_device(c, token, json_body(body_raw)))
        if path.endswith("/device/remove"):
            return resp(200, portal.remove_device(c, token, json_body(body_raw)))
        if path.endswith("/device/config"):
            return resp(200, portal.get_device_config(c, token, qs.get("uniqueId")))
        return resp(404, {"error": "unknown route"})
    if path.endswith("/bootstrap"):
        devs = c.devices().get("data", [])
        if TEMPLATE_CODE:
            duck_tpls = duck_template_guids(c)
            devs = [d for d in devs if d.get("deviceTemplateGuid") in duck_tpls]
        devs.sort(key=lambda d: (d.get("uniqueId") or "").lower())
        tpls = {d.get("deviceTemplateGuid") for d in devs if d.get("deviceTemplateGuid")}
        # In portal mode the template's commands are read with the admin login:
        # the "User" role sign-ups get may not be allowed to read templates.
        meta = portal.admin() if portal.enabled() else c
        with ThreadPoolExecutor(max_workers=TEMPLATE_LOOKUP_WORKERS) as pool:
            cmds_by_tpl = dict(zip(tpls, pool.map(lambda t: template_commands(meta, t), tpls)))
        return resp(200, {"devices": [{"guid": d["guid"], "uniqueId": d["uniqueId"],
                                       "templateGuid": d.get("deviceTemplateGuid")} for d in devs],
                          "commandsByTemplate": cmds_by_tpl})

    if path.endswith("/telemetry"):
        guid, duid = qs.get("guid") or "", qs.get("duid") or ""
        if not guid or not duid:
            return resp(400, {"error": "guid and duid are required"})
        stamp, latest, history, snapshot = telemetry_window(c, guid, duid)
        return resp(200, {"age_s": age_seconds(stamp) if stamp else None, "time": stamp,
                          "latest": latest, "history": history, "snapshot_url": snapshot})

    if path.endswith("/video"):
        return resp(200, video(c, token, json_body(body_raw), src))

    if path.endswith("/command"):
        b = json_body(body_raw)
        value = str(b.get("value") or "")
        cmd_id = b.get("cmdId")
        if cmd_id is not None:
            if not isinstance(cmd_id, str) or not CMD_ID_RE.match(cmd_id):
                return resp(400, {"error": "cmdId must be 6-16 letters and digits"})
            # Stamped here, not in the browser, so a wrong PC clock can't make the duck expire it.
            value = ("%s #%s@%d" % (value, cmd_id, int(time.time() * 1000))).strip()
        b["value"] = value
        print("dashboard command from %s: device=%s cmd=%s value=%r" % (
            src, (b.get("deviceGuid") or "")[-8:], (b.get("commandGuid") or "")[-8:], (b.get("value") or "")[:60]))
        c._req("POST", c.urls["deviceBaseUrl"] + "/template-command/device/%s/send" % b["deviceGuid"],
               body={"commandGuid": b["commandGuid"], "parameterValue": b.get("value", ""), "gatewayGuid": ""})
        # "tagged" tells the page this backend added the tag, so re-sending is safe.
        return resp(200, {"sent": True, "tagged": cmd_id is not None})

    return resp(404, {"error": "unknown route"})


def lambda_handler(event, context):
    http = (event.get("requestContext") or {}).get("http") or {}
    method, path = http.get("method", ""), http.get("path", "")

    if method == "OPTIONS":
        return resp(200, "")
    if method == "GET" and path in ("/", "/dashboard", "/dashboard.html"):
        # The page moved to GitHub Pages; keep old bookmarks working.
        return resp(302, "", "text/plain", {"Location": PAGE_URL})
    if "/api/dash/" in path:
        hdrs = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        body = event.get("body") or ""
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode("utf-8", "replace")
        try:
            return dash(event, path, hdrs, body)
        except portal.PortalError as e:
            return resp(e.status, {"error": e.message})
        except IoTConnectError as e:
            return resp(502, {"error": str(e)[:300]})
        except KeyError as e:
            return resp(400, {"error": "missing field: %s" % e})
        except Exception as e:  # noqa: BLE001 - a short error in the browser beats API Gateway's bare 500
            traceback.print_exc()
            return resp(500, {"error": "%s: %s" % (type(e).__name__, str(e)[:300])})
    return resp(404, {"error": "not found"})
