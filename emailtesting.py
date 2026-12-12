"""Test the email and App Password below without sending an email."""
import os
import smtplib
import ssl
from pathlib import Path

from dotenv import dotenv_values

# Change your Gmail address here.
EMAIL_ADDRESS = "rajakaliraj25082000@gmail.com"
# Enter a Google App Password locally. Do not commit this file with a real password.
APP_PASSWORD = "rukk tkbv mria kgcw"


def main():
    env_path = Path(__file__).resolve().parent / "backend" / ".env"
    settings = dotenv_values(env_path) if env_path.is_file() else {}

    def setting(name, default=""):
        return os.environ.get(name, settings.get(name) or default)

    host = setting("SMTP_HOST", "smtp.gmail.com")
    username = EMAIL_ADDRESS.strip()
    password = APP_PASSWORD
    if host.lower() == "smtp.gmail.com":
        password = password.replace(" ", "")
    if not username or not password:
        print("MISSING SETTINGS: Set EMAIL_ADDRESS and APP_PASSWORD near the top of this script.")
        print("For Gmail, use a Google App Password, not your normal account password.")
        return 1
    try:
        port = int(setting("SMTP_PORT", "587"))
        if not 1 <= port <= 65535:
            raise ValueError()
    except ValueError:
        print("INVALID SETTINGS: SMTP_PORT must be a valid port number.")
        return 1

    authenticated = False
    stage = "connecting to SMTP"
    try:
        context = ssl.create_default_context()
        if port == 465:
            connection = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
        else:
            connection = smtplib.SMTP(host, port, timeout=30)
        with connection as server:
            stage = "SMTP greeting"
            server.ehlo()
            if port != 465:
                stage = "TLS negotiation"
                server.starttls(context=context)
                server.ehlo()
            stage = "authentication"
            # Gmail supports LOGIN. Use a challenge/response exchange so the
            # connection does not depend on an inline AUTH PLAIN response.
            mechanisms = server.esmtp_features.get("auth", "").upper().split()
            if "LOGIN" in mechanisms:
                server.user, server.password = username, password
                server.auth("LOGIN", server.auth_login, initial_response_ok=False)
            else:
                server.login(username, password, initial_response_ok=False)
            authenticated = True
    except smtplib.SMTPAuthenticationError:
        print("LOGIN REJECTED: Check your email, App Password, and account settings.")
        print("This can also mean the App Password was revoked or account policy blocks SMTP login.")
        return 1
    except smtplib.SMTPServerDisconnected:
        if not authenticated:
            print(f"CONNECTION CLOSED during {stage}: Cannot confirm whether your password is correct.")
            print("Check your network, VPN, firewall, and SMTP settings.")
            if port == 587:
                print("Try SMTP_PORT=465 in backend/.env to test SSL instead of STARTTLS.")
            return 1
    except (OSError, smtplib.SMTPException):
        if not authenticated:
            print(f"CONNECTION FAILED during {stage}: Cannot confirm whether your password is correct.")
            print("Check your internet connection, TLS support, and SMTP host/port settings.")
            return 1
    print("SUCCESS: The SMTP server accepted your email and App Password.")
    print("No email was sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
