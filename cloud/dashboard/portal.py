# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# -----------------------------------------------------------------------------
# XGO-Duck app - portal mode: sign-up and device management in OUR /IOTCONNECT
# account, after the i.MX95 onboarding portal (iotc-python-lite-sdk-demos,
# nxp-frdm-imx-95/genai-flow-demo/portal).
#
# Portal mode is on when PORTAL_SECRET_ID names a Secrets Manager secret holding
# {solution_key, admin_user, admin_pass, env, pf}. Then:
#   - every request uses that solution key/env, whatever the browser sends;
#   - sign-up creates an entity under PORTAL_PARENT and a user (USER_ROLE) in it,
#     with the password the person chose, and signs them in;
#   - adding/removing a duck runs with the admin login, but only for a person
#     whose own entity sits directly under PORTAL_PARENT, and only in that entity.
# Reads (devices, telemetry) and commands keep using the person's own token, so
# /IOTCONNECT itself limits them to their own entity.
#
# The admin login and solution key live only in Secrets Manager; nothing secret
# is in this repo or in the Lambda's environment variables.
# -----------------------------------------------------------------------------
import base64
import datetime
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from iotc_client import Client, IoTConnectError

SECRET_ID = os.environ.get("PORTAL_SECRET_ID", "")
PORTAL_PARENT = os.environ.get("PORTAL_PARENT", "").upper()  # XGO-Duck-Portal entity
USER_ROLE = os.environ.get("USER_ROLE", "")                   # role given to sign-ups
TEMPLATE_GUID = os.environ.get("TEMPLATE_GUID", "")           # xgoduck template; looked up by code if empty
SIGNUP_CODE = os.environ.get("SIGNUP_CODE", "")               # if set, sign-up requires it
# Cloudflare Turnstile CAPTCHA. The site key is public and shown to the browser; the
# secret key is "turnstile_secret" in the PORTAL_SECRET_ID secret. With a site key set,
# sign-up requires a solved CAPTCHA, checked with Cloudflare before anything is created.
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
MAX_SIGNUPS = int(os.environ.get("MAX_SIGNUPS", "500"))       # cap on entities under PORTAL_PARENT
MAX_DEVICES = int(os.environ.get("MAX_DEVICES_PER_USER", "3"))
# Extra POST /Device fields. Ducks stream live video over WebRTC (2), the console's "Stream Resource".
# Both fields must be integers: /IOTCONNECT silently ignores the string "2" and creates the device without
# video (supportStream false), which is how the first portal ducks were made.
DEVICE_EXTRA = json.loads(os.environ.get("DEVICE_EXTRA", '{"videoStreamResource": 2, "videoStreamType": 2}'))
DISCOVERY_HOST = {"aws": "https://awsdiscovery.iotconnect.io", "az": "https://discovery.iotconnect.io"}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_RE = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{8,64}$")
UNIQUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{2,39}$")
PASSWORD_RULE = "Password must be 8-64 characters with an upper-case letter, a lower-case letter and a digit."
ADMIN_TOKEN_MARGIN_S = 300


class PortalError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def enabled():
    return bool(SECRET_ID)


# --- credentials and clients --------------------------------------------------
_creds = None
_urls = None
_admin = None
_admin_expires = 0.0


def creds():
    global _creds
    if _creds is None:
        import boto3  # in the Lambda runtime; imported here so tests need no AWS SDK
        sm = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION", "us-east-1"))
        _creds = json.loads(sm.get_secret_value(SecretId=SECRET_ID)["SecretString"])
    return _creds


def client(user_token=None):
    """A client for our account; discovery is cached per warm Lambda instance."""
    global _urls
    cr = creds()
    c = Client(solution_key=cr["solution_key"], env=cr.get("env", "poc"), pf=cr.get("pf", "aws"))
    if _urls is None:
        _urls = c.discover()
    c.urls = _urls
    c.token = user_token
    return c


def admin():
    global _admin, _admin_expires
    if _admin is None or time.time() > _admin_expires:
        c = client()
        out = c.login(creds()["admin_user"], creds()["admin_pass"])
        _admin = c
        _admin_expires = time.time() + float(out.get("expires_in") or 3600) - ADMIN_TOKEN_MARGIN_S
    return _admin


def token_user(token):
    """The 'user' claim of an /IOTCONNECT bearer token: id, userId, entityGuid, roleName...

    The signature isn't checked here. Callers first make a request with the token,
    which /IOTCONNECT rejects unless the token is genuine and unexpired.
    """
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part)).get("user") or {}
    except (IndexError, ValueError, AttributeError):
        return {}


def data_of(out):
    d = out.get("data", out) if isinstance(out, dict) else out
    return d if isinstance(d, list) else [d] if d else []


def duck_template_guid():
    if TEMPLATE_GUID:
        return TEMPLATE_GUID
    code = os.environ.get("TEMPLATE_CODE", "xgoduck").lower()
    for t in data_of(admin().templates()):
        if (t.get("code") or "").lower() == code:
            return t["guid"]
    raise PortalError(500, "The duck device template isn't set up in this account.")


# --- sign-up ------------------------------------------------------------------
def slug(s, maxlen):
    return re.sub(r"[^A-Za-z0-9]", "", s or "")[:maxlen]


def entity_name_for(first, last, company, taken):
    base = (slug(company, 14) + slug(last or first, 10)) if slug(company, 14) else slug(first + last, 24)
    base = base or "DuckUser"
    name, n = base, 1
    while name.lower() in taken:
        n += 1
        name = "%s%d" % (base, n)
    return name


# Timezone resolution copied from the i.MX95 portal: /IOTCONNECT users need one of
# ITS timezone GUIDs (Windows-style names); the page sends the browser's IANA zone.
_IANA_KEYWORD = {
    "America/Chicago": "Central Time", "America/New_York": "Eastern Time",
    "America/Denver": "Mountain Time", "America/Phoenix": "Arizona",
    "America/Los_Angeles": "Pacific Time", "America/Anchorage": "Alaska",
    "Pacific/Honolulu": "Hawaii", "Asia/Shanghai": "Beijing",
    "Asia/Calcutta": "Kolkata", "Asia/Kolkata": "Kolkata",
}
_tz_cache = None


def resolve_timezone_guid(c, iana):
    global _tz_cache
    if _tz_cache is None:
        _tz_cache = data_of(c.timezones())
    zones = _tz_cache

    def find(pred):
        return next((z for z in zones if pred(("%s %s" % (z.get("utcName", ""), z.get("name", ""))).lower())), None)

    hit = None
    if iana:
        kw = _IANA_KEYWORD.get(iana)
        if kw:
            hit = find(lambda s: kw.lower() in s)
        if hit is None and "/" in iana:
            city = iana.rsplit("/", 1)[1].replace("_", " ").lower()
            hit = find(lambda s: city in s)
        if hit is None:
            try:
                from zoneinfo import ZoneInfo
                off = datetime.datetime(2026, 1, 15, tzinfo=ZoneInfo(iana)).utcoffset()
                total = abs(int(off.total_seconds()))
                if total == 0:
                    hit = find(lambda s: "(utc)" in s or "(utc+00:00)" in s)
                else:
                    tag = "(utc%s%02d:%02d)" % ("+" if off >= datetime.timedelta(0) else "-",
                                               total // 3600, (total % 3600) // 60)
                    hit = find(lambda s: tag in s)
            except Exception:  # noqa: BLE001 - unknown zone: fall through to the default
                pass
    if hit is None:
        hit = find(lambda s: "central time" in s)
    return (hit or {}).get("guid")


def verify_captcha(token, source_ip="?"):
    """Raise PortalError unless Cloudflare confirms this Turnstile token. A token works once."""
    if not TURNSTILE_SITE_KEY:
        return
    if not isinstance(token, str) or not token or len(token) > 2048:
        raise PortalError(400, "Complete the CAPTCHA, then try again.")
    secret = creds().get("turnstile_secret")
    if not secret:
        raise PortalError(503, "Sign-up isn't configured on this server.")
    form = {"secret": secret, "response": token}
    if source_ip and source_ip != "?":
        form["remoteip"] = source_ip
    req = urllib.request.Request(TURNSTILE_VERIFY_URL, data=urllib.parse.urlencode(form).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            out = json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        print("captcha: verification request failed: %s" % e)
        raise PortalError(503, "Couldn't check the CAPTCHA. Please try again.")
    if not out.get("success"):
        print("captcha: rejected from %s: %s" % (source_ip, out.get("error-codes")))
        raise PortalError(403, "The CAPTCHA check failed. Please try again.")


def signup(b, source_ip="?"):
    first, last = (b.get("firstName") or "").strip()[:40], (b.get("lastName") or "").strip()[:40]
    email, company = (b.get("email") or "").strip()[:120], (b.get("company") or "").strip()[:80]
    password = b.get("password") or ""
    if not first or not last:
        raise PortalError(400, "First and last name are required.")
    if not EMAIL_RE.match(email):
        raise PortalError(400, "Enter a valid email address.")
    if not PASSWORD_RE.match(password):
        raise PortalError(400, PASSWORD_RULE)
    if SIGNUP_CODE and (b.get("code") or "").strip() != SIGNUP_CODE:
        raise PortalError(403, "That sign-up code isn't valid.")
    if not (PORTAL_PARENT and USER_ROLE):
        raise PortalError(503, "Sign-up isn't configured on this server.")
    verify_captcha(b.get("captcha"), source_ip)

    a = admin()
    entities = data_of(a.entities())
    if sum(1 for e in entities if (e.get("parentEntityGuid") or "").upper() == PORTAL_PARENT) >= MAX_SIGNUPS:
        raise PortalError(503, "Sign-up is closed for now. Please try again later.")
    name = entity_name_for(first, last, company, {(e.get("name") or "").lower() for e in entities})

    out = a.create_entity(name, PORTAL_PARENT)
    entity_guid = data_of(out)[0]["entityGuid"]
    try:
        a.create_user(email, first, last, USER_ROLE, entity_guid,
                      timezone_guid=resolve_timezone_guid(a, (b.get("tz") or "")[:64]), password=password)
    except IoTConnectError as e:
        try:
            a.delete_entity(entity_guid)
        except IoTConnectError as cleanup:
            print("signup cleanup: couldn't delete entity %s: %s" % (entity_guid, cleanup))
        if re.search(r"already|exist|duplicate", str(e), re.I):
            raise PortalError(409, "An account with this email already exists. Log in instead.")
        raise
    # The lead: who signed up, kept in CloudWatch Logs and on the /IOTCONNECT user.
    print(json.dumps({"event": "signup", "email": email, "first": first, "last": last,
                      "company": company, "entity": name, "ip": source_ip}))
    try:
        login = client().login(email, password)
    except IoTConnectError as e:
        print("signup: login right after creating %s failed: %s" % (email, e))
        return {"entity": name, "token": None}
    return {"entity": name, "token": login.get("access_token") or login.get("accessToken")}


# --- the signed-in person -----------------------------------------------------
def me(user_client, token):
    """Who is signed in, and whether they can add ducks here. Validates the token."""
    global _admin
    user_client.devices()  # rejected unless the token is genuine and current
    u = token_user(token)
    wanted = (u.get("entityGuid") or "").upper()

    def lookup():
        entities = data_of(admin().entities())
        return entities, next((e for e in entities if (e.get("guid") or "").upper() == wanted), {})

    entities, entity = lookup()
    if wanted and not entity:
        # A signed-in account's entity always exists, so a miss means the admin lookup came back short. Retry once
        # with a fresh admin login rather than tell a sign-up its account wasn't made here.
        _admin = None
        entities, entity = lookup()
    site = (entity.get("parentEntityGuid") or "").upper() == PORTAL_PARENT != ""
    if not site:
        # Logged so it can be explained later which way an account was treated; no email or name.
        print(json.dumps({"event": "console-account", "entityGuid": wanted, "entityFound": bool(entity),
                          "parentEntityGuid": entity.get("parentEntityGuid"), "entitiesListed": len(entities)}))
    # Every account can manage ducks here. A sign-up made on this site acts through the admin login, limited to its
    # own entity; any other /IOTCONNECT login (an admin, for example) acts with its own access, so /IOTCONNECT's
    # permissions decide what it may do.
    return {"email": u.get("userId"), "role": u.get("roleName"), "entity": entity.get("name"),
            "entityGuid": u.get("entityGuid"), "siteAccount": site, "canManageDevices": True}


def device_access(user_client, token, unique_id):
    """(device detail, client to act on it with) for a duck the signed-in person may manage."""
    info = me(user_client, token)
    if info["siteAccount"]:
        a = admin()
        detail = a.device_by_unique_id(unique_id) if unique_id else {}
        if not detail or (detail.get("entityGuid") or "").upper() != (info["entityGuid"] or "").upper():
            raise PortalError(404, "No such duck in your account.")
        return detail, a
    try:
        detail = user_client.device_by_unique_id(unique_id) if unique_id else {}
    except IoTConnectError:
        detail = {}
    if not detail:
        raise PortalError(404, "No such duck in your account.")
    return detail, user_client


def device_config(detail):
    cr = creds()
    pf = cr.get("pf", "aws")
    return {"ver": "2.1", "pf": pf, "cpid": detail.get("cpId"), "env": cr.get("env", "poc"),
            "uid": detail.get("uniqueId"), "did": detail.get("clientId") or detail.get("uniqueId"),
            "at": detail.get("deviceTemplateAuthType") or detail.get("authType"),
            "disc": DISCOVERY_HOST.get(pf, DISCOVERY_HOST["aws"])}


def add_device(user_client, token, b):
    duid = (b.get("uniqueId") or "").strip()
    name = (b.get("displayName") or "").strip()[:60] or duid
    cert = (b.get("certificate") or "").strip()
    if not UNIQUE_ID_RE.match(duid):
        raise PortalError(400, "The Unique ID must be 3-40 letters, numbers and hyphens, "
                               "and the same one you gave iotconnect.sh cert on the duck.")
    if not (cert.startswith("-----BEGIN CERTIFICATE-----") and cert.endswith("-----END CERTIFICATE-----")):
        raise PortalError(400, "Paste the whole certificate the duck printed, "
                               "from -----BEGIN CERTIFICATE----- to -----END CERTIFICATE-----.")
    info = me(user_client, token)
    entity_guid = info["entityGuid"]
    if info["siteAccount"]:
        if len(data_of(user_client.devices())) >= MAX_DEVICES:
            raise PortalError(409, "This account already has %d devices. Remove one to add another." % MAX_DEVICES)
        a = admin()
    else:
        a = user_client  # its own access, so no per-account limit; /IOTCONNECT may still refuse
    try:
        a.create_device(duid, name, duck_template_guid(), entity_guid, certificate=cert, extra=DEVICE_EXTRA)
    except IoTConnectError as e:
        if re.search(r"already|exist|duplicate", str(e), re.I):
            raise PortalError(409, "That Unique ID is taken. Choose another, and run iotconnect.sh cert "
                                   "on the duck again with it.")
        raise
    detail = a.device_by_unique_id(duid)
    print(json.dumps({"event": "device-add", "email": token_user(token).get("userId"), "uniqueId": duid}))
    return {"guid": detail.get("guid"), "uniqueId": duid, "config": device_config(detail)}


def remove_device(user_client, token, b):
    detail, api = device_access(user_client, token, (b.get("uniqueId") or "").strip())
    api.delete_device(detail["guid"])
    print(json.dumps({"event": "device-remove", "email": token_user(token).get("userId"),
                      "uniqueId": detail.get("uniqueId")}))
    return {"removed": detail.get("uniqueId")}


def get_device_config(user_client, token, unique_id):
    return device_config(device_access(user_client, token, (unique_id or "").strip())[0])
