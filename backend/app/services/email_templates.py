from html import escape


def verification_email_template(
    recipient_name: str,
    verification_url: str,
) -> str:
    safe_name = escape(recipient_name)
    safe_url = escape(verification_url, quote=True)

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Verify your email</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 30px;">
            <h2>Welcome to FlexTech CareerOS, {safe_name}!</h2>

            <p>
                Thank you for creating your account.
                Please verify your email address to activate
                your account.
            </p>

            <a
                href="{safe_url}"
                style="
                    display: inline-block;
                    padding: 12px 24px;
                    background-color: #2563eb;
                    color: white;
                    text-decoration: none;
                    border-radius: 6px;
                "
            >
                Verify Email Address
            </a>

            <p>
                This verification link expires after 24 hours.
            </p>

            <p>
                If you did not create this account, you can
                safely ignore this email.
            </p>

            <p>FlexTech CareerOS Team</p>
        </div>
    </body>
    </html>
    """


def password_reset_email_template(
    recipient_name: str,
    reset_url: str,
) -> str:
    safe_name = escape(recipient_name)
    safe_url = escape(reset_url, quote=True)

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Reset your password</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 30px;">
            <h2>Password Reset Request</h2>

            <p>Hello {safe_name},</p>

            <p>
                We received a request to reset your
                FlexTech CareerOS password.
            </p>

            <a
                href="{safe_url}"
                style="
                    display: inline-block;
                    padding: 12px 24px;
                    background-color: #2563eb;
                    color: white;
                    text-decoration: none;
                    border-radius: 6px;
                "
            >
                Reset Password
            </a>

            <p>
                This link expires after 30 minutes.
            </p>

            <p>
                If you did not request a password reset,
                you can safely ignore this email.
                Your password will remain unchanged.
            </p>

            <p>FlexTech CareerOS Team</p>
        </div>
    </body>
    </html>
    """


def registration_notice_email_template(
    recipient_name: str,
    kind: str,
    sign_in_url: str,
    reset_url: str,
    attempted_admin_email: str | None = None,
) -> str:
    safe_name = escape(recipient_name)
    safe_sign_in = escape(sign_in_url, quote=True)
    safe_reset = escape(reset_url, quote=True)

    if kind == "organization":
        safe_admin = escape(attempted_admin_email or "an unknown address")
        body = f"""
            <p>
                Someone tried to register <strong>{safe_name}</strong> on
                FlexTech CareerOS again using this organisation email
                address, with <strong>{safe_admin}</strong> as the
                administrator. Nothing was created or changed.
            </p>
            <p>
                If that person should join your organisation, an existing
                administrator can invite them. If you do not recognise
                this request, you can ignore this email.
            </p>
        """
    else:
        body = f"""
            <p>
                Someone tried to create a new FlexTech CareerOS account
                with this email address. You already have an account, so
                nothing was created or changed.
            </p>
            <p>
                If this was you, <a href="{safe_sign_in}">sign in</a>
                instead. If you have forgotten your password, you can
                <a href="{safe_reset}">reset it</a>. If you have not yet
                verified your email, sign in and choose to resend the
                verification email.
            </p>
            <p>
                If this was not you, you can ignore this email: your
                account is unchanged.
            </p>
        """

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Registration attempt</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 30px;">
            <h2>Hello {safe_name},</h2>
            {body}
            <p>FlexTech CareerOS Team</p>
        </div>
    </body>
    </html>
    """


def invitation_email_template(
    organization_name: str,
    inviter_name: str,
    accept_url: str,
    expires_text: str,
) -> str:
    safe_org = escape(organization_name)
    safe_inviter = escape(inviter_name)
    safe_url = escape(accept_url, quote=True)
    safe_expires = escape(expires_text)

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Invitation to join {safe_org}</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 30px;">
            <h2>Join {safe_org} on FlexTech CareerOS</h2>

            <p>
                {safe_inviter} has invited you to join
                <strong>{safe_org}</strong> as a recruiter.
            </p>

            <a
                href="{safe_url}"
                style="
                    display: inline-block;
                    padding: 12px 24px;
                    background-color: #2563eb;
                    color: white;
                    text-decoration: none;
                    border-radius: 6px;
                "
            >
                Accept invitation
            </a>

            <p>
                This invitation can be used once and expires on
                {safe_expires}. If you already have a CareerOS account
                with this email address, sign in to accept it.
            </p>

            <p>
                If you were not expecting this invitation, you can
                safely ignore this email.
            </p>

            <p>FlexTech CareerOS Team</p>
        </div>
    </body>
    </html>
    """


def organization_status_email_template(
    organization_name: str,
    heading: str,
    paragraphs: list[str],
    action_label: str | None = None,
    action_url: str | None = None,
) -> str:
    """A plain organisation-status notice. Every value is escaped."""
    safe_org = escape(organization_name)
    body = "\n".join(f"<p>{escape(p)}</p>" for p in paragraphs)
    button = ""
    if action_label and action_url:
        button = f"""
            <a
                href="{escape(action_url, quote=True)}"
                style="
                    display: inline-block;
                    padding: 12px 24px;
                    background-color: #2563eb;
                    color: white;
                    text-decoration: none;
                    border-radius: 6px;
                "
            >
                {escape(action_label)}
            </a>"""

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>{escape(heading)}</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 30px;">
            <h2>{escape(heading)}</h2>
            <p><strong>{safe_org}</strong></p>
            {body}
            {button}
            <p>FlexTech CareerOS Team</p>
        </div>
    </body>
    </html>
    """


def registration_invitation_email_template(kind: str, register_url: str, expires_text: str) -> str:
    safe_url = escape(register_url, quote=True)
    what = "register your organisation" if kind == "organisation" else "create a candidate account"

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Your invitation to FlexTech CareerOS</title>
    </head>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 30px;">
            <h2>You are invited to FlexTech CareerOS</h2>
            <p>You have been invited to {what}.</p>
            <a
                href="{safe_url}"
                style="
                    display: inline-block;
                    padding: 12px 24px;
                    background-color: #2563eb;
                    color: white;
                    text-decoration: none;
                    border-radius: 6px;
                "
            >
                Accept invitation
            </a>
            <p>
                The link works once, only for this email address, and
                expires on {escape(expires_text)}.
            </p>
            <p>If you did not expect this email, you can ignore it. No account has been created.</p>
            <p>FlexTech CareerOS Team</p>
        </div>
    </body>
    </html>
    """
