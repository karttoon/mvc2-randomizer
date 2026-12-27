"""HTTPS for every download the app makes.

Tries Windows' own certificate store first. If that fails certificate checks
(an outdated or broken store - e.g. an expired copy of a root certificate), it
retries once with the certificate list bundled with the app (certifi). Checks
are never switched off: a download either verifies or fails."""
import ssl
import urllib.error
import urllib.request

_ctx = None             # certifi context, once it was needed
fallback_used = False   # True once Windows' store failed and certifi worked


def _certifi_ctx():
    global _ctx
    if _ctx is None:
        import certifi
        _ctx = ssl.create_default_context(cafile=certifi.where())
    return _ctx


def _cert_failure(e):
    r = getattr(e, "reason", e)
    return isinstance(r, ssl.SSLCertVerificationError) or (
        isinstance(r, ssl.SSLError) and "CERTIFICATE_VERIFY_FAILED" in str(r))


def urlopen(req, timeout=None, context=None):
    """urllib.request.urlopen with the certifi retry. Once the retry was needed it
    is used straight away for the rest of the session."""
    if _ctx is not None and context is None:
        return urllib.request.urlopen(req, timeout=timeout, context=_ctx)
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=context)
    except (urllib.error.URLError, ssl.SSLError) as e:
        if isinstance(e, urllib.error.HTTPError) or not _cert_failure(e):
            raise
        try:
            ctx = _certifi_ctx()
        except Exception:
            raise e
        global fallback_used
        r = urllib.request.urlopen(req, timeout=timeout, context=ctx)
        fallback_used = True
        return r
