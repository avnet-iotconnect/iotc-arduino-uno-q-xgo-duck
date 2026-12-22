# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# -----------------------------------------------------------------------------
# Minimal IOTCONNECT REST API client - copy of the same file used by the rover dashboard (iotc-arduino-ventuno-q-rover) and
# the nxp-frdm-imx-95 "cockpit" portal (iotc-python-lite-sdk-demos repo). The auth
# flow is kept identical rather than re-derived so this dashboard's Lambda inherits
# the same already-verified implementation. The portal write methods at the end are
# taken from that portal's client and lambda_function.py.
#
# Auth flow (verified against awspocauth 2026-07-28, in the sibling repo):
#   1. GET  {auth}/Auth/basic-token          header Solution-Key  -> basic token
#   2. POST {auth}/Auth/login                Authorization: Basic <basic-token>,
#      body {username, password, solutionKey}                    -> bearer token
#   3. All other calls: Authorization: Bearer <access_token>
#
# Secrets (solution key, portal admin login) come from AWS Secrets Manager -
# never from this repo. See dashboard/README.md.
# -----------------------------------------------------------------------------
import json
import os
import urllib.parse
import urllib.request

DISCOVERY = "https://discovery.iotconnect.io/api/uisdk/solutionkey/{key}/env/{env}?pf={pf}"


class IoTConnectError(RuntimeError):
    pass


class Client:
    def __init__(self, solution_key=None, env=None, pf=None):
        self.solution_key = solution_key or os.environ["IOTC_SOLUTION_KEY"]
        self.env = env or os.environ.get("IOTC_ENV", "poc")
        self.pf = pf or os.environ.get("IOTC_PF", "aws")
        self.urls = {}
        self.token = None

    # -- plumbing -------------------------------------------------------------
    def _req(self, method, url, body=None, headers=None, timeout=30):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        if self.token and "Authorization" not in (headers or {}):
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise IoTConnectError("%s %s -> HTTP %s: %s" % (
                method, url, e.code, e.read().decode("utf-8", "replace")[:400]))
        if not payload.strip():
            return {}  # DELETE and some lookups answer with an empty body
        try:
            return json.loads(payload)
        except ValueError:
            raise IoTConnectError("%s %s -> non-JSON response: %s" % (method, url, payload[:200]))

    def discover(self):
        url = DISCOVERY.format(key=urllib.parse.quote(self.solution_key), env=self.env, pf=self.pf)
        out = self._req("GET", url)
        data = out.get("data") or {}
        if not data.get("authBaseUrl"):
            raise IoTConnectError("discovery failed: %s" % json.dumps(out)[:300])
        self.urls = data
        return data

    # -- auth -----------------------------------------------------------------
    def login(self, username, password):
        if not self.urls:
            self.discover()
        auth = self.urls["authBaseUrl"]
        basic = self._req("GET", auth + "/Auth/basic-token",
                          headers={"Solution-Key": self.solution_key})
        basic_token = basic.get("data")
        if not basic_token:
            raise IoTConnectError("basic-token failed: %s" % json.dumps(basic)[:300])
        out = self._req("POST", auth + "/Auth/login",
                        body={"username": username, "password": password,
                              "solutionKey": self.solution_key},
                        headers={"Authorization": "Basic " + basic_token,
                                 "Solution-Key": self.solution_key})
        data = out.get("data") or out  # login returns the token at top level
        self.token = data.get("access_token") or data.get("accessToken")
        if not self.token:
            raise IoTConnectError("login failed: %s" % json.dumps(out)[:300])
        return data

    # -- lookups ----------------------------------------------------------
    def entities(self):
        return self._req("GET", self.urls["entityBaseUrl"] + "/Entity/lookup")

    def roles(self):
        return self._req("GET", self.urls["entityBaseUrl"] + "/Role/lookup")

    def templates(self):
        return self._req("GET", self.urls["deviceBaseUrl"] + "/device-template/lookup")

    def devices(self):
        return self._req("GET", self.urls["deviceBaseUrl"] + "/Device/lookup")

    # -- portal writes (XGO-Duck app sign-up and device management) -----------
    # The entity, user and device payloads are the ones the i.MX95 portal
    # (iotc-python-lite-sdk-demos, nxp-frdm-imx-95/genai-flow-demo/portal)
    # verified against AWS UAT on 2026-07-30 and 2026-08-31.
    DEFAULT_TZ = "C41A0E73-E62B-4275-B236-19E894B80381"  # (UTC-06:00) Central America

    def timezones(self):
        return self._req("GET", self.urls["dashboardBaseUrl"] + "/master/timezone")

    def create_entity(self, name, parent_guid):
        return self._req("POST", self.urls["entityBaseUrl"] + "/Entity",
                         body={"name": name, "parentEntityGuid": parent_guid})

    def delete_entity(self, guid):
        return self._req("DELETE", self.urls["entityBaseUrl"] + "/Entity/" + guid)

    def create_user(self, email, first, last, role_guid, entity_guid, timezone_guid=None, password=None):
        # userId is the login (the email). isActive MUST be the integer 1, and
        # timezoneGuid is mandatory. password + confirmPassword are UNDOCUMENTED,
        # but the platform honors them and the user can log in at once, so no
        # invitation email is sent when a password is given.
        body = {"userId": email, "email": email, "firstName": first, "lastName": last,
                "roleGuid": role_guid, "entityGuid": entity_guid, "isActive": 1,
                "sendInvitationEmail": password is None,
                "timezoneGuid": timezone_guid or self.DEFAULT_TZ}
        if password is not None:
            body["password"] = body["confirmPassword"] = password
        return self._req("POST", self.urls["entityBaseUrl"] + "/User", body=body)

    def create_device(self, duid, name, template_guid, entity_guid, certificate=None, extra=None):
        body = {"uniqueId": duid, "displayName": name,
                "deviceTemplateGuid": template_guid, "entityGuid": entity_guid}
        if certificate:
            body["certificateText"] = certificate
        body.update(extra or {})
        return self._req("POST", self.urls["deviceBaseUrl"] + "/Device", body=body)

    def device_by_unique_id(self, duid):
        out = self._req("GET", self.urls["deviceBaseUrl"] + "/Device/uniqueId/" + urllib.parse.quote(duid, safe=""))
        data = out.get("data", out)
        return data[0] if isinstance(data, list) and data else data

    def delete_device(self, guid):
        return self._req("DELETE", self.urls["deviceBaseUrl"] + "/Device/" + guid)

    # -- live video (device API v2.1) -------------------------------------------
    def start_video(self, duid):
        """Starts the device's WebRTC stream, like the console's Start: /IOTCONNECT sends the device a
        start-stream message. Returns the viewer details: {channelARN, wssEndpoint, httpsEndpoint,
        viewerCredentials, iceServers}. GET client-streaming-url returns the same details but doesn't
        start the device (verified 2026-12-22), so it's only used when the stream is already running."""
        try:
            out = self.video_stream(duid, "start")
        except IoTConnectError as e:
            # Already streaming (another viewer, or the console): just fetch the viewer details.
            if "AlreadyStarted" not in str(e):
                raise
            out = {}
        details = (out.get("data") or {}).get("webRtcDetails")
        if details:
            return details
        q = urllib.parse.urlencode({"uniqueId": duid, "isWebRTC": "true"})
        out = self._req("GET", self.urls["deviceBaseUrl"] + "/Device/client-streaming-url?" + q)
        return (out.get("data") or {}).get("webRtcChannelDetailsResponse") or {}

    def video_stream(self, duid, action):
        """action "start" or "stop"."""
        return self._req("PUT", self.urls["deviceBaseUrl"] + "/Device/video-stream",
                         body={"uniqueId": duid, "action": action, "isWebRTC": True})
