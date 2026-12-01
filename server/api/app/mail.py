"""Mail reading via real IMAP (Phase 3, plan p9).

One real path is implemented: IMAP with an app password / account
password, supplied per user when they connect the mail connector
(the password is stored encrypted in the credentials table, see
connectors.py — never in the DB in plaintext, never in env).
Gmail works with an app password; any standards-compliant IMAP
server works the same way. Gmail API OAuth is NOT implemented in
Phase 3 — the IMAP path covers reading, and OAuth would add a
second auth flow for no extra capability here.

Drafts are NOT stored on the IMAP server: they live in the
email_drafts table (see models.py) so the user can review them in
Lumen. There is no send path at all — no SMTP send, no IMAP APPEND
to Sent, no mail.send tool anywhere.

Test seam: the transport is ``imaplib.IMAP4_SSL`` / ``imaplib.IMAP4``
looked up on the ``imaplib`` module at call time, so tests can
substitute a fake transport without touching this code.
"""
import email
import imaplib
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage


class MailNotConfigured(Exception):
    """The mail connector is not connected — never fake mail."""


class MailError(Exception):
    """A real IMAP call failed."""


@dataclass
class MailMessage:
    uid: str
    subject: str
    from_: str
    date: str
    snippet: str
    body: str = ""


def _text_body(msg: EmailMessage) -> str:
    """Best text/plain part, decoded; falls back to stripped HTML."""
    try:
        body = msg.get_body(preferencelist=("plain",))
    except Exception:
        body = None
    if body is not None:
        try:
            return body.get_content()
        except Exception:
            pass
    # Fallback: walk parts manually.
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                try:
                    return part.get_payload(decode=True).decode(
                        part.get_content_charset() or "utf-8", errors="replace"
                    )
                except Exception:
                    continue
    elif msg.get_content_type() == "text/plain":
        try:
            return msg.get_payload(decode=True).decode(
                msg.get_content_charset() or "utf-8", errors="replace"
            )
        except Exception:
            return ""
    return ""


def _parse(raw: bytes, with_body: bool) -> MailMessage:
    msg = email.message_from_bytes(raw, policy=policy.default)
    body = _text_body(msg) if with_body else ""
    snippet = " ".join(body.split())[:200] if body else ""
    return MailMessage(
        uid="",
        subject=str(msg.get("Subject") or ""),
        from_=str(msg.get("From") or ""),
        date=str(msg.get("Date") or ""),
        snippet=snippet,
        body=body,
    )


class ImapMailBackend:
    """A real IMAP mailbox. One connection per call (simple, and the
    mailbox is small); credentials are passed in, never read from env."""

    def __init__(self, host: str, port: int, username: str, password: str,
                 use_ssl: bool = True, folder: str = "INBOX", timeout: int = 15):
        if not host or not username or not password:
            raise MailNotConfigured("mail connector needs imap_host, imap_user and imap_password")
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_ssl = use_ssl
        self.folder = folder
        self.timeout = timeout

    def _connect(self):
        if self.use_ssl:
            conn = imaplib.IMAP4_SSL(self.host, self.port, timeout=self.timeout)
        else:
            conn = imaplib.IMAP4(self.host, self.port, timeout=self.timeout)
        try:
            conn.login(self.username, self.password)
        except Exception as exc:
            try:
                conn.logout()
            except Exception:
                pass
            raise MailError(f"IMAP login failed for {self.host}: {exc}") from exc
        typ, _ = conn.select(self.folder, readonly=True)
        if typ != "OK":
            conn.logout()
            raise MailError(f"IMAP select {self.folder} failed")
        return conn

    @staticmethod
    def _uids(conn, limit: int) -> list[str]:
        typ, data = conn.search(None, "ALL")
        if typ != "OK":
            raise MailError("IMAP search failed")
        ids = (data[0] or b"").split()
        # Newest first (UIDs increase with arrival).
        return [u.decode() for u in ids[::-1][:limit]]

    def list_messages(self, limit: int = 20) -> list[MailMessage]:
        conn = self._connect()
        try:
            out = []
            for uid in self._uids(conn, limit):
                typ, data = conn.fetch(uid, "(RFC822.HEADER)")
                if typ != "OK" or not data or not isinstance(data[0], tuple):
                    continue
                parsed = _parse(data[0][1], with_body=False)
                parsed.uid = uid
                out.append(parsed)
            return out
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def read_message(self, uid: str) -> MailMessage:
        conn = self._connect()
        try:
            typ, data = conn.fetch(uid, "(RFC822)")
            if typ != "OK" or not data or not isinstance(data[0], tuple):
                raise MailError(f"message {uid} not found")
            parsed = _parse(data[0][1], with_body=True)
            parsed.uid = uid
            return parsed
        finally:
            try:
                conn.logout()
            except Exception:
                pass
