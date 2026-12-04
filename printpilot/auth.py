import secrets
from datetime import timedelta

from argon2.exceptions import VerificationError

from .config import now
from .db import PASSWORDS, Problem, audit, connect, digest, get, stamp
from .orders import setting

COOKIE = "printpilot_session"
LOGIN_COOKIE = "printpilot_signin"
DUMMY = PASSWORDS.hash(secrets.token_urlsafe(32))


def login(settings, username, password, host):
    key = digest(host)
    cutoff = (now()-timedelta(minutes=10)).isoformat(timespec="microseconds")
    with connect(settings,True) as db:
        db.execute("DELETE FROM login_attempts WHERE start<?",(cutoff,))
        row = db.execute("SELECT count FROM login_attempts WHERE key=?", (key,)).fetchone()
        if row and row["count"] >= 8:
            raise Problem("Too many sign-in attempts. Try again in 10 minutes.",429)
        db.execute("""INSERT INTO login_attempts VALUES (?,1,?)
                      ON CONFLICT(key) DO UPDATE SET count=count+1""",(key,stamp()))
        admin = db.execute("SELECT * FROM admins WHERE username=? AND active=1", (username,)).fetchone()
    stored = admin["password_hash"] if admin else DUMMY
    try:
        verified = PASSWORDS.verify(stored,password)
    except VerificationError:
        verified = False
    if not verified or admin is None:
        raise Problem("Incorrect username or password.",401)
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with connect(settings,True) as db:
        current = get(db,"SELECT active,password_hash FROM admins WHERE id=?", (admin["id"],))
        if not current["active"] or current["password_hash"] != stored:
            raise Problem("Account changed. Sign in again.",401)
        hours = setting(db,"business")["session_hours"]
        expiry = (now()+timedelta(hours=hours)).isoformat(timespec="microseconds")
        db.execute("DELETE FROM sessions WHERE expires<=?", (stamp(),))
        db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (digest(token),admin["id"],csrf,expiry))
        db.execute("DELETE FROM login_attempts WHERE key=?", (key,))
        if PASSWORDS.check_needs_rehash(stored):
            db.execute("UPDATE admins SET password_hash=? WHERE id=?", (PASSWORDS.hash(password),admin["id"]))
        audit(db,admin["username"],"Signed in","authentication")
    return token,hours*3600


def session(settings, token):
    if not token or len(token)>120:
        return None
    with connect(settings) as db:
        row = db.execute("""SELECT a.id,a.username,s.csrf FROM sessions s JOIN admins a ON a.id=s.admin_id
                            WHERE s.token=? AND s.expires>? AND a.active=1""",(digest(token),stamp())).fetchone()
        return dict(row) if row else None


def secure(request):
    return request.app.state.settings.cookie_secure or request.url.scheme == "https"


def cookie(response, request, key, value, lifetime):
    response.set_cookie(key,value,max_age=lifetime,httponly=True,samesite="strict",secure=secure(request),path="/")
